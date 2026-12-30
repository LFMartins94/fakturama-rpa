"""Testes dos helpers puros e da pré-checagem do controlador desktop."""

from __future__ import annotations

from pathlib import Path

import pytest

from mentoria_automacao_erp import fakturama_controller, fakturama_db
from mentoria_automacao_erp.fakturama_controller import (
    FakturamaDesktopController,
    best_edit_for_label,
    choose_affirmative_button,
    escape_type_keys,
    format_number,
    is_draft_tab_title,
    is_save_button_name,
    parse_number,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (12.34, "12,34"),
        (0, "0,00"),
        (9.9, "9,90"),
        (1234.5, "1234,50"),
        (0.05, "0,05"),
    ],
)
def test_format_number(value: float, expected: str) -> None:
    assert format_number(value) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("R$ 12,34", 12.34),
        ("R$\xa00,00", 0.0),
        ("1.234,56", 1234.56),
        ("12.34", 12.34),
        ("0,00", 0.0),
        ("1234", 1234.0),
        ("-5,10", -5.10),
        ("abc", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_number(text: str | None, expected: float | None) -> None:
    assert parse_number(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("abc", "abc"),
        ("a+b", "a{+}b"),
        ("x(y)", "x{(}y{)}"),
        ("100%", "100{%}"),
        ("a[1]", "a{[}1{]}"),
        ("ola {mundo}", "ola {{}mundo{}}"),
        ("100%", "100{%}"),
        ("linha1\nlinha2", "linha1{ENTER}linha2"),
    ],
)
def test_escape_type_keys(text: str, expected: str) -> None:
    assert escape_type_keys(text) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("New product", True),
        ("*New product", True),
        ("*Mouse", True),
        ("  New product  ", True),
        ("Fakturama", False),
        ("Documents", False),
        ("Products", False),
        ("New products", False),
    ],
)
def test_is_draft_tab_title(title: str, expected: bool) -> None:
    assert is_draft_tab_title(title) is expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Save the current contents", True),
        ("  save the current contents ", True),
        ("Print/Export this document as an OpenOffice Writer document", False),
        ("Create a new product", False),
        ("", False),
        (None, False),
    ],
)
def test_is_save_button_name(name: str | None, expected: bool) -> None:
    assert is_save_button_name(name) is expected


@pytest.mark.parametrize(
    ("texts", "expected"),
    [
        (["Cancelar", "OK"], "ok"),
        (["Sim", "Não"], "sim"),
        (["&OK"], "ok"),
        (["Cancel"], None),
        ([], None),
        (["Fechar"], None),
        (["Yes", "No"], "yes"),
    ],
)
def test_choose_affirmative_button(
    texts: list[str], expected: str | None
) -> None:
    assert choose_affirmative_button(texts) == expected


def test_best_edit_for_label_prefers_closest_on_same_row() -> None:
    label = (100, 200, 160, 215)
    edits = [
        (300, 200, 500, 221),
        (170, 200, 400, 221),
        (170, 400, 400, 421),
        (50, 200, 95, 221),
    ]
    assert best_edit_for_label(label, edits) == 1


def test_best_edit_for_label_requires_vertical_overlap() -> None:
    label = (100, 200, 160, 215)
    edits = [(170, 171, 400, 192), (170, 400, 400, 421)]
    assert best_edit_for_label(label, edits) is None


def test_best_edit_for_label_empty() -> None:
    assert best_edit_for_label((100, 200, 160, 215), []) is None


def test_best_edit_for_label_real_fakturama_coords() -> None:
    label_item_number = (432, 174, 503, 189)
    label_name = (471, 200, 503, 215)
    label_cost = (424, 421, 503, 436)
    edits = [
        (508, 171, 1237, 192),
        (508, 197, 1237, 218),
        (510, 225, 1218, 242),
        (525, 392, 657, 413),
        (508, 418, 640, 439),
        (703, 418, 835, 439),
        (508, 472, 1237, 493),
    ]
    assert best_edit_for_label(label_item_number, edits) == 0
    assert best_edit_for_label(label_name, edits) == 1
    assert best_edit_for_label(label_cost, edits) == 4


def test_product_exists_true_false_and_strip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fakturama_db, "product_numbers", lambda _dir: {"2", "10"}
    )
    controller = FakturamaDesktopController(db_dir=tmp_path)
    assert controller.product_exists("2") is True
    assert controller.product_exists(" 2 ") is True
    assert controller.product_exists("3") is False


def test_product_exists_indeterminado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        fakturama_db, "product_numbers", lambda _dir: None
    )
    controller = FakturamaDesktopController(db_dir=tmp_path)
    assert controller.product_exists("2") is None


class _FakeEdit:
    def __init__(self) -> None:
        self.text = ""
        self.calls: list[str] = []
        self._selected = False

    def set_edit_text(self, value: str) -> None:
        self.text = value
        self.calls.append(f"set:{value}")

    def window_text(self) -> str:
        return self.text

    def click_input(self) -> None:
        self.calls.append("click")

    def type_keys(self, keys: str, **kwargs: object) -> None:
        self.calls.append(f"keys:{keys}")
        if keys == "^a":
            self._selected = True
        elif keys == "{TAB}":
            self._selected = False
        elif self._selected:
            self.text = keys
            self._selected = False


def test_set_number_field_digita_e_confirma_com_tab(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Número deve ser digitado (set_edit_text é rejeitado) e confirmado."""
    controller = FakturamaDesktopController(db_dir=tmp_path)
    fake = _FakeEdit()
    fake.text = "R$\xa00,00"
    monkeypatch.setattr(
        controller, "_find_field", lambda label, stage=None: fake
    )
    controller._set_number_field("Price (gross)", 300.0)
    assert not any(c.startswith("set:") for c in fake.calls)
    assert fake.text == "300,00"
    assert fake.calls.index("keys:^a") < fake.calls.index("keys:300,00")
    assert fake.calls.index("keys:300,00") < fake.calls.index("keys:{TAB}")


def test_set_number_field_erro_quando_modelo_nao_confirma(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se o app reverter o widget no focus-out, o campo é reportado como erro."""
    controller = FakturamaDesktopController(db_dir=tmp_path)

    class _RevertingEdit(_FakeEdit):
        def type_keys(self, keys: str, **kwargs: object) -> None:
            super().type_keys(keys, **kwargs)
            if keys == "{TAB}":
                self.text = "R$\xa00,00"

    fake = _RevertingEdit()
    monkeypatch.setattr(
        controller, "_find_field", lambda label, stage=None: fake
    )
    with pytest.raises(Exception, match="Price"):
        controller._set_number_field("Price (gross)", 300.0)


def test_find_main_hwnd_restaura_janela_minimizada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Janela minimizada (rect em -32000) deve ser restaurada antes do clique."""
    controller = FakturamaDesktopController(db_dir=tmp_path)
    monkeypatch.setattr(
        fakturama_controller,
        "find_windows",
        lambda **kwargs: [1234],
    )
    monkeypatch.setattr(
        fakturama_controller.win32gui, "IsIconic", lambda hwnd: True
    )
    restored: list[tuple[int, int]] = []
    monkeypatch.setattr(
        fakturama_controller.win32gui,
        "ShowWindow",
        lambda hwnd, cmd: restored.append((hwnd, cmd)) or True,
    )
    assert controller._find_main_hwnd() == 1234
    assert restored == [(1234, fakturama_controller.win32con.SW_RESTORE)]


def test_find_main_hwnd_sem_janela(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    controller = FakturamaDesktopController(db_dir=tmp_path)
    monkeypatch.setattr(
        fakturama_controller, "find_windows", lambda **kwargs: []
    )
    assert controller._find_main_hwnd() is None
