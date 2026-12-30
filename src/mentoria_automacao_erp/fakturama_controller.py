"""Controlador desktop do Fakturama2 via pywinauto (E3/E4).

Responsável por abrir o editor de produto, preencher campos, anexar
imagem, salvar e descartar rascunhos, além de expor a leitura de
existência/reconciliação via banco HSQLDB (somente-leitura).

Regras de segurança:
- apenas rascunhos abertos por esta execução (robot) são descartados
  sem confirmação; rascunhos de terceiros disparam
  ``UserDraftConflictError`` salvo autorização explícita
  (``allow_discard_drafts`` ou callback ``confirm_user_action``);
- diálogos conhecidos (``Save Parts``) são tratados conforme o contexto;
  qualquer outro diálogo só é confirmado com autorização explícita e,
  sem ela, dispara ``UnexpectedDialogError`` antes de qualquer clique.

Cada etapa levanta ``FakturamaError`` com o ``stage`` correspondente
(``window``, ``drafts``, ``dialog``, ``open_editor``, ``fill``, ``image``,
``save``, ``cleanup``) para que ``registration.process_record`` registre
o estado correto.
"""

from __future__ import annotations

import logging
import re
import subprocess
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import win32con
import win32gui
import win32process
from pywinauto import Application
from pywinauto.controls.hwndwrapper import HwndWrapper
from pywinauto.findwindows import find_windows

from . import fakturama_db
from .config import (
    FAKTURAMA_DB_DIR,
    FAKTURAMA_EXE,
    FAKTURAMA_WINDOW_CLASS,
    FAKTURAMA_WINDOW_TITLE,
    TIMEOUT_DIALOG_S,
    TIMEOUT_ELEMENT_S,
    TIMEOUT_SAVE_S,
    TIMEOUT_WINDOW_S,
)
from .errors import (
    FakturamaError,
    UnexpectedDialogError,
    UserDraftConflictError,
    WindowNotFoundError,
)
from .fakturama_db import ProductRow
from .models import Product, ProductRecord

ConfirmCallback = Callable[[str, Sequence[str]], bool]

logger = logging.getLogger(__name__)

_NON_DIALOG_CLASSES = frozenset(
    {
        "tooltips_class32",
        "SysShadow",
        "Static",
        "SWT_Window0",
        "Internet Explorer_Hidden",
    }
)
_AFFIRMATIVE_BUTTONS = (
    "ok",
    "sim",
    "yes",
    "continuar",
    "prosseguir",
    "aceitar",
    "salvar",
    "save",
    "sim a todos",
    "yes to all",
)
_TYPE_KEYS_SPECIAL = frozenset("[]{}()+^%~")
_NUMBER_CLEAN = re.compile(r"[^0-9,.\-]")
_QUICK_DIALOG_S = 0.6
_DIALOG_POLL_S = 0.2
SAVE_BUTTON_UIA_NAME = "Save the current contents"
_SAVE_BUTTON_MAX_TOP = 150


def format_number(value: float) -> str:
    """Formata número no padrão pt-BR com 2 casas (ex.: 12.34 -> '12,34')."""
    return f"{float(value):.2f}".replace(".", ",")


def parse_number(text: str | None) -> float | None:
    """Interpreta valor monetário/exibido ('R$ 12,34', '1.234,56')."""
    if text is None:
        return None
    cleaned = _NUMBER_CLEAN.sub("", str(text))
    if not cleaned:
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def escape_type_keys(text: str) -> str:
    """Escapeia caracteres especiais do type_keys do pywinauto."""
    parts: list[str] = []
    for char in text:
        if char == "\n":
            parts.append("{ENTER}")
        elif char in _TYPE_KEYS_SPECIAL:
            parts.append("{" + char + "}")
        else:
            parts.append(char)
    return "".join(parts)


def is_draft_tab_title(title: str) -> bool:
    """Aba é um editor de produto em rascunho ('New product' ou '*...')."""
    stripped = title.strip()
    if stripped.startswith("*"):
        return True
    return stripped.casefold() == "new product"


def is_save_button_name(name: str | None) -> bool:
    """Confere o nome UIA do botão Save da toolbar (Imagens Fakturama/14-save.png)."""
    if not name:
        return False
    return name.strip().casefold() == SAVE_BUTTON_UIA_NAME.casefold()


def choose_affirmative_button(texts: Sequence[str]) -> str | None:
    """Retorna o texto normalizado do botão afirmativo, se houver."""
    normalized = [text.replace("&", "").strip().casefold() for text in texts]
    for candidate in _AFFIRMATIVE_BUTTONS:
        if candidate in normalized:
            return candidate
    return None


def best_edit_for_label(
    label: tuple[int, int, int, int],
    edits: Sequence[tuple[int, int, int, int]],
) -> int | None:
    """Índice do Edit à direita do rótulo com melhor aderência de linha."""
    _left, label_top, label_right, label_bottom = label
    label_height = label_bottom - label_top
    if label_height <= 0:
        return None
    best_index: int | None = None
    best_gap: int | None = None
    for index, (edit_left, edit_top, edit_right, edit_bottom) in enumerate(edits):
        if edit_right - edit_left <= 0 or edit_bottom - edit_top <= 0:
            continue
        overlap = min(label_bottom, edit_bottom) - max(label_top, edit_top)
        if overlap < label_height * 0.5:
            continue
        if edit_left + 8 < label_right:
            continue
        gap = max(0, edit_left - label_right)
        if best_gap is None or gap < best_gap:
            best_gap = gap
            best_index = index
    return best_index


def _rect_tuple(rect) -> tuple[int, int, int, int]:
    return (rect.left, rect.top, rect.right, rect.bottom)


class FakturamaDesktopController:
    """Implementa o Protocol FakturamaController sobre a UI do Fakturama."""

    def __init__(
        self,
        exe_path: Path = FAKTURAMA_EXE,
        db_dir: Path = FAKTURAMA_DB_DIR,
        confirm_user_action: ConfirmCallback | None = None,
        allow_discard_drafts: bool = False,
    ) -> None:
        self.exe_path = Path(exe_path)
        self.db_dir = Path(db_dir)
        self._confirm_user_action = confirm_user_action
        self.allow_discard_drafts = allow_discard_drafts
        self._robot_draft_open = False
        self._authorized_user_discard = False
        self._main_wrapper: HwndWrapper | None = None
        self._uia_app: Application | None = None
        self._uia_pid: int | None = None

    # ------------------------------------------------------------- público

    def ensure_running(self) -> None:
        if self._find_main_hwnd() is not None:
            return
        if not self.exe_path.exists():
            raise WindowNotFoundError(
                "Fakturama não está em execução e o executável não foi "
                f"encontrado: {self.exe_path}"
            )
        logger.info("iniciando Fakturama: %s", self.exe_path)
        subprocess.Popen([str(self.exe_path)])
        deadline = time.monotonic() + TIMEOUT_WINDOW_S
        while time.monotonic() < deadline:
            if self._find_main_hwnd() is not None:
                return
            time.sleep(0.5)
        raise WindowNotFoundError(
            f"janela do Fakturama não apareceu em {TIMEOUT_WINDOW_S:.0f}s"
        )

    def preflight(self) -> None:
        """Garante que não há rascunhos de terceiros ou diálogos pendentes.

        Rascunho aberto pelo próprio robô é descartado; rascunho de
        terceiros exige autorização (``--allow-discard-drafts`` ou
        confirmação interativa) ou levanta ``UserDraftConflictError``.
        """
        if self._find_main_hwnd() is None:
            return
        self.discard_drafts(stage="drafts")

    def product_rows(self, item_number: str) -> list[ProductRow] | None:
        rows_by_item = fakturama_db.product_rows(self.db_dir)
        if rows_by_item is None:
            return None
        return rows_by_item.get(item_number.strip(), [])

    def probe_window(self) -> str | None:
        """Retorna o título da janela via UIA, ou None se não estiver aberta."""
        if self._find_main_hwnd() is None:
            return None
        return self._uia_window().window_text()

    def register_product(self, record: ProductRecord) -> None:
        product = record.product
        item = product.item_number
        logger.info("produto %s: abrindo editor", item)
        self.open_editor()
        logger.info("produto %s: preenchendo campos", item)
        self.fill_fields(product)
        logger.info("produto %s: anexando imagem", item)
        self.attach_image(record.image_path)
        logger.info("produto %s: salvando", item)
        self.save()
        deadline = time.monotonic() + TIMEOUT_SAVE_S
        while time.monotonic() < deadline:
            hwnd = self._find_owned_dialog()
            if hwnd is not None:
                self._handle_dialog(hwnd, stage="save", context="save")
                continue
            numbers = fakturama_db.product_numbers(self.db_dir)
            if numbers is not None and item.strip() in numbers:
                logger.info("produto %s: confirmado no banco", item)
                self._robot_draft_open = False
                return
            time.sleep(0.4)
        logger.warning(
            "produto %s: não confirmado no banco em %ss; "
            "a verificação decisiva seguirá em process_record",
            item,
            TIMEOUT_SAVE_S,
        )

    def open_editor(self) -> None:
        self.discard_drafts(stage="open_editor")
        main = self._main()
        self._trigger_menu(main, "New->New product", stage="open_editor")
        if not self._wait_field("Item Number", TIMEOUT_ELEMENT_S, "open_editor"):
            raise FakturamaError(
                "open_editor", "editor de produto não abriu (campo Item Number)"
            )
        self._robot_draft_open = True
        for _attempt in range(2):
            current = self._read_field_text("Item Number", "open_editor")
            if not current.strip():
                return
            logger.info(
                "editor aberto com Item Number preenchido (%r); reabrindo", current
            )
            self.discard_drafts(stage="open_editor")
            self._trigger_menu(main, "New->New product", stage="open_editor")
            if not self._wait_field(
                "Item Number", TIMEOUT_ELEMENT_S, "open_editor"
            ):
                raise FakturamaError(
                    "open_editor", "editor de produto não abriu (campo Item Number)"
                )
            self._robot_draft_open = True
        raise FakturamaError(
            "open_editor",
            "Item Number permanece preenchido após reabrir o editor",
        )

    def fill_fields(self, product: Product) -> None:
        text_fields = (
            ("Item Number", product.item_number),
            ("Name", product.name),
            ("Category", product.category),
            ("GTIN", product.gtin),
            ("supplier code", product.supplier),
            ("Description", product.description),
        )
        for label, value in text_fields:
            if value is None or not str(value).strip():
                continue
            self._set_text_field(label, str(value))
        number_fields = (
            ("Price (gross)", product.price),
            ("cost price (net)", product.cost),
            ("Stock", product.stock),
        )
        for label, value in number_fields:
            if value is None:
                continue
            self._set_number_field(label, float(value))

    def attach_image(self, image_path: Path | None) -> None:
        if image_path is None or not Path(image_path).exists():
            raise FakturamaError("image", f"imagem não encontrada: {image_path}")
        link = self._find_control_with_text(
            ("SysLink", "Button"), "select a picture", "image"
        )
        if link is None:
            raise FakturamaError(
                "image", "link 'Select a Picture' não encontrado no editor"
            )
        try:
            link.click_input()
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                "image", f"falha ao acionar 'Select a Picture': {exc}"
            ) from exc
        dialog_hwnd = self._wait_owned_dialog(TIMEOUT_DIALOG_S)
        if dialog_hwnd is None:
            raise FakturamaError("image", "diálogo de arquivo não abriu")
        dialog = HwndWrapper(dialog_hwnd)
        try:
            self._wait_dialog_ready(dialog)
            filename_edit = self._set_dialog_filename(dialog, Path(image_path))
            self._submit_file_dialog(dialog, filename_edit)
        except FakturamaError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                "image", f"falha no diálogo de arquivo: {exc}"
            ) from exc
        self._wait_window_closed(dialog_hwnd, TIMEOUT_DIALOG_S)
        deadline = time.monotonic() + TIMEOUT_ELEMENT_S
        while time.monotonic() < deadline:
            delete = self._find_control_with_text(
                ("SysLink", "Button"), "delete", "image", required=False
            )
            if delete is not None and delete.is_enabled():
                return
            time.sleep(0.25)
        raise FakturamaError(
            "image",
            "imagem não confirmada (link 'delete' permaneceu desabilitado)",
        )

    def _click_toolbar_save(self, stage: str) -> None:
        """Aciona o botão Save da toolbar (referência: Imagens Fakturama/14-save.png)."""
        main = self._main()
        if not main.is_enabled():
            raise FakturamaError(
                stage, "janela principal desabilitada: há diálogo modal pendente"
            )
        window = self._uia_window()
        try:
            buttons = window.descendants(control_type="Button")
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                stage, f"falha ao listar botões da janela: {exc}"
            ) from exc
        target = None
        names: list[str] = []
        for button in buttons:
            try:
                rect = button.rectangle()
                name = button.window_text().strip()
            except Exception:  # noqa: BLE001
                continue
            if rect.top > _SAVE_BUTTON_MAX_TOP or not name:
                continue
            names.append(name)
            if is_save_button_name(name):
                target = button
                break
        if target is None:
            raise FakturamaError(
                stage, f"botão Save não encontrado na toolbar (botões: {names})"
            )
        try:
            if not target.is_enabled():
                raise FakturamaError(stage, "botão Save desabilitado")
        except FakturamaError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                stage, f"falha ao consultar botão Save: {exc}"
            ) from exc
        try:
            main.set_focus()
        except Exception:  # noqa: BLE001 - melhor esforço: foco pré-clique
            pass
        try:
            target.click_input()
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                stage, f"falha ao acionar botão Save: {exc}"
            ) from exc

    def save(self) -> None:
        self._click_toolbar_save(stage="save")
        start = time.monotonic()
        last_dialog_at: float | None = None
        while time.monotonic() - start < TIMEOUT_DIALOG_S:
            hwnd = self._find_owned_dialog()
            if hwnd is not None:
                self._handle_dialog(hwnd, stage="save", context="save")
                last_dialog_at = time.monotonic()
                continue
            now = time.monotonic()
            if last_dialog_at is None:
                if now - start >= 1.5:
                    return
            elif now - last_dialog_at >= _QUICK_DIALOG_S:
                return
            time.sleep(_DIALOG_POLL_S)
        raise FakturamaError("save", "diálogo não tratado durante o save")

    def _confirm(self, action: str, details: Sequence[str]) -> bool:
        if action == "discard_drafts" and self.allow_discard_drafts:
            return True
        if self._confirm_user_action is None:
            return False
        try:
            return bool(self._confirm_user_action(action, tuple(details)))
        except Exception:  # noqa: BLE001 - confirmação que falha = negada
            logger.warning(
                "falha ao obter confirmação interativa; assumindo 'não'",
                exc_info=True,
            )
            return False

    def _tab_titles(self, tabs: Sequence, stage: str) -> list[str]:
        titles: list[str] = []
        for tab in tabs:
            try:
                titles.append(tab.window_text().strip())
            except Exception as exc:  # noqa: BLE001
                raise FakturamaError(
                    stage, f"aba de rascunho ilegível: {exc}"
                ) from exc
        return titles

    def discard_drafts(self, stage: str = "cleanup") -> int:
        closed = 0
        try:
            while True:
                tabs = self._draft_tabs()
                if not tabs:
                    self._drain_existing_dialogs(stage, "discard")
                    self._robot_draft_open = False
                    return closed
                titles = self._tab_titles(tabs, stage)
                owned = self._robot_draft_open and len(tabs) == 1
                if owned:
                    self._authorized_user_discard = False
                elif not self._authorized_user_discard:
                    if not self._confirm("discard_drafts", titles):
                        raise UserDraftConflictError(
                            "rascunho(s) aberto(s) no Fakturama não pertencem a "
                            f"esta execução: {', '.join(repr(t) for t in titles)}. "
                            "Feche-os manualmente, use --allow-discard-drafts ou "
                            "confirme o descarte no menu."
                        )
                    self._authorized_user_discard = True
                self._drain_existing_dialogs(stage, "discard")
                current = self._draft_tabs()
                if len(current) != len(tabs):
                    continue
                title = titles[0]
                try:
                    current[0].click_input()
                except Exception as exc:  # noqa: BLE001
                    raise FakturamaError(
                        stage, f"falha ao focar aba {title!r}: {exc}"
                    ) from exc
                time.sleep(0.3)
                self._trigger_menu(self._main(), "File->Close", stage=stage)
                if not self._wait_draft_tabs_reduced(len(current), stage):
                    raise FakturamaError(
                        stage, f"aba {title!r} não fechou (diálogo pendente?)"
                    )
                if owned:
                    self._robot_draft_open = False
                closed += 1
        finally:
            self._authorized_user_discard = False

    # -------------------------------------------------------------- privado

    def _find_main_hwnd(self) -> int | None:
        handles = find_windows(
            class_name_re=FAKTURAMA_WINDOW_CLASS,
            title_re="^" + re.escape(FAKTURAMA_WINDOW_TITLE),
            top_level_only=True,
            backend="win32",
        )
        if not handles:
            return None
        hwnd = handles[0]
        # Janela minimizada tem retângulo em -32000: cliques em coordenadas
        # fora da tela fazem SetCursorPos falhar ("no active desktop").
        if win32gui.IsIconic(hwnd):
            logger.info("janela do Fakturama minimizada; restaurando")
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        return hwnd

    def _main(self) -> HwndWrapper:
        hwnd = self._find_main_hwnd()
        if hwnd is None:
            raise WindowNotFoundError("janela do Fakturama não encontrada")
        if self._main_wrapper is None or self._main_wrapper.handle != hwnd:
            self._main_wrapper = HwndWrapper(hwnd)
        return self._main_wrapper

    def _pid(self) -> int:
        hwnd = self._find_main_hwnd()
        if hwnd is None:
            raise WindowNotFoundError("janela do Fakturama não encontrada")
        return win32process.GetWindowThreadProcessId(hwnd)[1]

    def _uia_window(self) -> HwndWrapper:
        hwnd = self._find_main_hwnd()
        if hwnd is None:
            raise WindowNotFoundError("janela do Fakturama não encontrada")
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        if self._uia_app is None or self._uia_pid != pid:
            self._uia_app = Application(backend="uia").connect(
                process=pid, timeout=TIMEOUT_WINDOW_S
            )
            self._uia_pid = pid
        return self._uia_app.window(handle=hwnd)

    def _draft_tabs(self) -> list:
        window = self._uia_window()
        tabs = []
        for tab in window.descendants(control_type="TabItem"):
            try:
                title = tab.window_text().strip()
            except Exception:  # noqa: BLE001
                continue
            if is_draft_tab_title(title):
                tabs.append(tab)
        return tabs

    def _wait_draft_tabs_reduced(self, before: int, stage: str) -> bool:
        deadline = time.monotonic() + TIMEOUT_DIALOG_S
        while time.monotonic() < deadline:
            hwnd = self._find_owned_dialog()
            if hwnd is not None:
                self._handle_dialog(hwnd, stage=stage, context="discard")
                continue
            if len(self._draft_tabs()) < before:
                return True
            time.sleep(_DIALOG_POLL_S)
        return False

    def _trigger_menu(self, main: HwndWrapper, path: str, stage: str) -> None:
        try:
            main.menu_select(path)
        except Exception as exc:  # noqa: BLE001
            if not main.is_enabled():
                raise FakturamaError(
                    stage,
                    "janela principal desabilitada: há diálogo modal pendente",
                ) from exc
            raise FakturamaError(
                stage, f"falha ao acionar menu {path!r}: {exc}"
            ) from exc

    def _visible_edits(self) -> list[HwndWrapper]:
        edits: list[HwndWrapper] = []
        for edit in self._main().descendants(class_name="Edit"):
            try:
                rect = edit.rectangle()
                if edit.is_visible() and rect.right > rect.left:
                    edits.append(edit)
            except Exception:  # noqa: BLE001
                continue
        return edits

    def _find_field(self, label: str, stage: str = "fill") -> HwndWrapper:
        main = self._main()
        label_wrappers = []
        for static in main.descendants(class_name="Static"):
            try:
                if (
                    static.is_visible()
                    and static.window_text().strip().casefold()
                    == label.casefold()
                ):
                    label_wrappers.append(static)
            except Exception:  # noqa: BLE001
                continue
        if not label_wrappers:
            raise FakturamaError(stage, f"rótulo {label!r} não encontrado")
        edits = self._visible_edits()
        edit_rects = [_rect_tuple(edit.rectangle()) for edit in edits]
        best_wrapper: HwndWrapper | None = None
        best_gap: int | None = None
        for wrapper in label_wrappers:
            index = best_edit_for_label(
                _rect_tuple(wrapper.rectangle()), edit_rects
            )
            if index is None:
                continue
            gap = (
                edits[index].rectangle().left - wrapper.rectangle().right
            )
            if best_gap is None or gap < best_gap:
                best_gap = gap
                best_wrapper = edits[index]
        if best_wrapper is None:
            raise FakturamaError(
                stage, f"campo de edição para o rótulo {label!r} não encontrado"
            )
        return best_wrapper

    def _wait_field(self, label: str, timeout: float, stage: str) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                self._find_field(label, stage=stage)
                return True
            except FakturamaError:
                time.sleep(0.3)
        return False

    def _read_field_text(self, label: str, stage: str = "fill") -> str:
        return self._find_field(label, stage=stage).window_text()

    def _set_text_field(
        self, label: str, value: str, stage: str = "fill"
    ) -> None:
        control = self._find_field(label, stage=stage)
        try:
            control.set_edit_text(value)
            if control.window_text() == value:
                return
        except Exception as exc:  # noqa: BLE001
            logger.debug("set_edit_text falhou em %r: %s", label, exc)
        try:
            control.click_input()
            control.type_keys("^a", pause=0.05)
            control.type_keys(
                escape_type_keys(value), with_spaces=True, pause=0.01
            )
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                stage, f"campo {label!r} não aceitou o valor: {exc}"
            ) from exc
        got = control.window_text()
        if got != value:
            raise FakturamaError(
                stage, f"campo {label!r}: esperado {value!r}, obtido {got!r}"
            )

    def _set_number_field(
        self, label: str, value: float, stage: str = "fill"
    ) -> None:
        expected = round(float(value), 2)
        text = format_number(expected)
        control = self._find_field(label, stage=stage)
        # O Fakturama rejeita texto programático (set_edit_text) em campos
        # numéricos: no focus-out o widget reverte para o valor do modelo.
        # Digitação real + Tab dispara o commit e o app reformata o widget
        # a partir do modelo ('R$ 300,00'), permitindo validar a gravação.
        try:
            control.click_input()
            control.type_keys("^a", pause=0.05)
            control.type_keys(
                escape_type_keys(text), with_spaces=True, pause=0.03
            )
            control.type_keys("{TAB}", pause=0.1)
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                stage, f"campo {label!r} não aceitou o valor {value}: {exc}"
            ) from exc
        deadline = time.monotonic() + 1.0
        got = ""
        parsed: float | None = None
        while time.monotonic() < deadline:
            got = control.window_text()
            parsed = parse_number(got)
            if parsed is not None and abs(parsed - expected) <= 0.005:
                break
            time.sleep(0.1)
        if parsed is None or abs(parsed - expected) > 0.005:
            raise FakturamaError(
                stage,
                f"campo {label!r}: esperado {expected}, obtido {got!r}",
            )
        logger.debug("campo %r confirmado: %r", label, got)

    def _find_control_with_text(
        self,
        class_names: Sequence[str],
        needle: str,
        stage: str,
        required: bool = True,
    ) -> HwndWrapper | None:
        main = self._main()
        for class_name in class_names:
            for control in main.descendants(class_name=class_name):
                try:
                    if not control.is_visible():
                        continue
                    if needle in control.window_text().casefold():
                        return control
                except Exception:  # noqa: BLE001
                    continue
        if required:
            raise FakturamaError(
                stage, f"controle com texto {needle!r} não encontrado"
            )
        return None

    def _wait_dialog_ready(self, dialog: HwndWrapper) -> None:
        deadline = time.monotonic() + TIMEOUT_DIALOG_S
        while time.monotonic() < deadline:
            has_combo = any(
                combo.is_visible()
                for combo in dialog.descendants(class_name="ComboBoxEx32")
            )
            has_button = False
            for button in dialog.descendants(class_name="Button"):
                try:
                    if not button.is_visible():
                        continue
                    text = (
                        button.window_text()
                        .replace("&", "")
                        .strip()
                        .casefold()
                    )
                    if text in {"abrir", "open"}:
                        has_button = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            if has_combo and has_button:
                return
            time.sleep(0.2)
        raise FakturamaError("image", "diálogo de arquivo não ficou pronto")

    def _set_dialog_filename(
        self, dialog: HwndWrapper, path: Path
    ) -> HwndWrapper:
        filename_edit: HwndWrapper | None = None
        combos = [
            combo
            for combo in dialog.descendants(class_name="ComboBoxEx32")
            if combo.is_visible()
        ]
        combos.sort(key=lambda combo: combo.rectangle().top, reverse=True)
        for combo in combos:
            edits = [
                edit
                for edit in combo.descendants(class_name="Edit")
                if edit.is_visible()
            ]
            if edits:
                filename_edit = edits[0]
                break
        if filename_edit is None:
            edits = [
                edit
                for edit in dialog.descendants(class_name="Edit")
                if edit.is_visible()
                and edit.rectangle().bottom > edit.rectangle().top
            ]
            if not edits:
                raise FakturamaError(
                    "image", "campo de arquivo não encontrado no diálogo"
                )
            edits.sort(key=lambda edit: edit.rectangle().bottom)
            filename_edit = edits[-1]
        filename_edit.set_edit_text(str(path))
        got = filename_edit.window_text()
        if got != str(path) and Path(got).name != path.name:
            filename_edit.set_edit_text(str(path))
            got = filename_edit.window_text()
            if got != str(path) and Path(got).name != path.name:
                raise FakturamaError(
                    "image",
                    f"nome de arquivo não aceito pelo diálogo (lido {got!r})",
                )
        return filename_edit

    def _submit_file_dialog(
        self, dialog: HwndWrapper, filename_edit: HwndWrapper
    ) -> None:
        hwnd = dialog.handle
        for attempt in range(3):
            submitted = False
            for button in dialog.descendants(class_name="Button"):
                try:
                    if not (button.is_visible() and button.is_enabled()):
                        continue
                    text = (
                        button.window_text()
                        .replace("&", "")
                        .strip()
                        .casefold()
                    )
                    if text in {"abrir", "open"}:
                        button.click()
                        submitted = True
                        break
                except Exception:  # noqa: BLE001
                    continue
            if not submitted:
                try:
                    filename_edit.set_focus()
                    filename_edit.type_keys("{ENTER}")
                except Exception as exc:  # noqa: BLE001
                    logger.debug("enter no diálogo falhou: %s", exc)
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(
                    hwnd
                ):
                    return
                time.sleep(0.2)
            logger.debug(
                "confirmação do arquivo falhou (tentativa %d)", attempt + 1
            )
        raise FakturamaError(
            "image", "diálogo de arquivo não confirmou a seleção do arquivo"
        )

    def _wait_window_closed(self, hwnd: int, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(
                hwnd
            ):
                return
            time.sleep(0.25)
        raise FakturamaError(
            "image", "diálogo de arquivo não fechou após selecionar a imagem"
        )

    def _wait_owned_dialog(self, timeout: float) -> int | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            hwnd = self._find_owned_dialog()
            if hwnd is not None:
                return hwnd
            time.sleep(_DIALOG_POLL_S)
        return None

    def _find_owned_dialog(self) -> int | None:
        main = self._find_main_hwnd()
        if main is None:
            return None
        try:
            pid = win32process.GetWindowThreadProcessId(main)[1]
        except Exception:  # noqa: BLE001
            return None
        for hwnd in find_windows(
            visible_only=True, top_level_only=True, backend="win32"
        ):
            if hwnd == main:
                continue
            try:
                if win32process.GetWindowThreadProcessId(hwnd)[1] != pid:
                    continue
                class_name = win32gui.GetClassName(hwnd)
            except Exception:  # noqa: BLE001
                continue
            if class_name in _NON_DIALOG_CLASSES:
                continue
            if class_name == "#32770":
                return hwnd
            try:
                left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            except Exception:  # noqa: BLE001
                continue
            if right - left >= 300 and bottom - top >= 200:
                return hwnd
        return None

    def _dialog_button_texts(self, dialog: HwndWrapper) -> list[str]:
        texts: list[str] = []
        try:
            buttons = dialog.descendants(class_name="Button")
        except Exception:  # noqa: BLE001
            return texts
        for button in buttons:
            try:
                if button.is_visible() and button.is_enabled():
                    texts.append(button.window_text())
            except Exception:  # noqa: BLE001
                continue
        return texts

    def _handle_dialog(self, hwnd: int, stage: str, context: str) -> str:
        dialog = HwndWrapper(hwnd)
        try:
            title = dialog.window_text()
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(stage, f"diálogo ilegível: {exc}") from exc
        if "save parts" in title.casefold():
            if context == "save":
                self._handle_save_parts(dialog, stage, keep=True)
            elif context == "discard" and (
                self._robot_draft_open or self._authorized_user_discard
            ):
                self._handle_save_parts(dialog, stage, keep=False)
            else:
                raise UnexpectedDialogError(
                    "diálogo 'Save Parts' fora do contexto autorizado "
                    f"({context}): {title!r}"
                )
        else:
            buttons = self._dialog_button_texts(dialog)
            if not self._confirm(
                "dialog", (title, ", ".join(buttons) or "(sem botões)")
            ):
                raise UnexpectedDialogError(
                    f"diálogo desconhecido durante {context!r}: {title!r} "
                    f"(botões: {buttons})"
                )
            choice = self._click_affirmative(dialog)
            if choice is None:
                raise UnexpectedDialogError(
                    f"diálogo sem botão afirmativo durante {context!r}: "
                    f"{title!r} (botões: {buttons})"
                )
            logger.info("diálogo confirmado: %r via %r", title, choice)
        time.sleep(_DIALOG_POLL_S)
        return title

    def _drain_existing_dialogs(self, stage: str, context: str) -> None:
        """Trata diálogos modais já abertos antes de operar a janela."""
        deadline = time.monotonic() + TIMEOUT_DIALOG_S
        while time.monotonic() < deadline:
            hwnd = self._find_owned_dialog()
            if hwnd is None:
                return
            self._handle_dialog(hwnd, stage=stage, context=context)
        raise FakturamaError(stage, "diálogo modal persistente não tratado")

    def _handle_save_parts(
        self, dialog: HwndWrapper, stage: str, *, keep: bool
    ) -> None:
        try:
            views = [
                view
                for view in dialog.descendants(class_name="SysListView32")
                if view.is_visible()
            ]
            if not views:
                raise FakturamaError(
                    stage, "lista do Save Parts não encontrada"
                )
            listview = views[0]
            items = listview.items()
        except FakturamaError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise FakturamaError(
                stage, f"lista do Save Parts não encontrada: {exc}"
            ) from exc
        desired = bool(keep)
        for index, item in enumerate(items):
            try:
                if item.is_checked() == desired:
                    continue
                listview.click_input(
                    coords=self._checkbox_point(listview, item, index)
                )
                time.sleep(0.15)
            except Exception as exc:  # noqa: BLE001
                raise FakturamaError(
                    stage, f"falha ao marcar item do Save Parts: {exc}"
                ) from exc
        states = [item.is_checked() for item in listview.items()]
        ok_needed = all(states) if keep else not any(states)
        if not ok_needed:
            self._click_button(dialog, ("cancelar", "cancel"))
            raise FakturamaError(
                stage,
                "falha ao ajustar itens do Save Parts "
                f"(estados: {states})",
            )
        if not self._click_button(dialog, ("ok",)):
            raise FakturamaError(stage, "botão OK do Save Parts não encontrado")

    @staticmethod
    def _checkbox_point(listview: HwndWrapper, item, index: int) -> tuple[int, int]:
        listview_rect = listview.rectangle()
        item_rect = item.rectangle()
        if item_rect.top > 0 and item_rect.bottom > item_rect.top:
            center_y = (item_rect.top + item_rect.bottom) // 2
            return (11, center_y - listview_rect.top)
        return (11, 16 + index * 17)

    @staticmethod
    def _click_button(dialog: HwndWrapper, titles: Sequence[str]) -> bool:
        wanted = {title.casefold() for title in titles}
        for button in dialog.descendants(class_name="Button"):
            try:
                if not (button.is_visible() and button.is_enabled()):
                    continue
                text = button.window_text().replace("&", "").strip().casefold()
                if text in wanted:
                    button.click()
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False

    def _click_affirmative(self, dialog: HwndWrapper) -> str | None:
        texts: list[str] = []
        for button in dialog.descendants(class_name="Button"):
            try:
                if button.is_visible() and button.is_enabled():
                    texts.append(button.window_text())
            except Exception:  # noqa: BLE001
                continue
        choice = choose_affirmative_button(texts)
        if choice is None:
            return None
        for button in dialog.descendants(class_name="Button"):
            try:
                if not (button.is_visible() and button.is_enabled()):
                    continue
                text = button.window_text().replace("&", "").strip().casefold()
                if text == choice:
                    button.click()
                    return choice
            except Exception:  # noqa: BLE001
                continue
        return None
