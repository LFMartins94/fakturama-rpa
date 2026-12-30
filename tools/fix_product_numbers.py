"""Regrava preço/custo/estoque de produtos já cadastrados no Fakturama.

Abre o produto existente pela lista (Search + clique no grid), corrige os
três campos numéricos com digitação real + Tab (o app rejeita texto
programático nesses campos) e salva pela toolbar Save.

Uso:
    uv run python tools/fix_product_numbers.py 2 3
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import win32gui  # noqa: E402
from pywinauto import Desktop  # noqa: E402

from mentoria_automacao_erp.errors import FakturamaError  # noqa: E402
from mentoria_automacao_erp.excel_reader import read_products  # noqa: E402
from mentoria_automacao_erp.fakturama_controller import (  # noqa: E402
    FakturamaDesktopController,
)

GRID_X = 1000
ROW_YS = (740, 765, 790)
NUMBER_FIELDS = (
    ("Price (gross)", "price"),
    ("cost price (net)", "cost"),
    ("Stock", "stock"),
)


def find_search_edit(window: object) -> object | None:
    for element in window.descendants():  # type: ignore[attr-defined]
        try:
            if (
                element.element_info.control_type == "Edit"
                and abs(element.rectangle().top - 674) < 12
            ):
                return element
        except Exception:  # noqa: BLE001
            continue
    return None


def open_product(
    controller: FakturamaDesktopController,
    hwnd: int,
    desktop: Desktop,
    item: str,
) -> bool:
    window = desktop.window(handle=hwnd)
    search = find_search_edit(window)
    if search is None:
        raise FakturamaError("open", "campo Search não encontrado")
    search.click_input()
    search.set_edit_text(item)
    time.sleep(1.0)
    win_left, win_top, _, _ = win32gui.GetWindowRect(hwnd)
    attempts = [(y, double) for y in ROW_YS for double in (False, True)]
    for y, double in attempts:
        window.click_input(
            button="left",
            coords=(GRID_X - win_left, y - win_top),
            double=double,
        )
        time.sleep(0.8)
        got = controller._read_field_text("Item Number", "fix")
        if got.strip() == item:
            return True
    return False


def fix_item(
    controller: FakturamaDesktopController,
    product: object,
) -> None:
    for label, attr in NUMBER_FIELDS:
        value = getattr(product, attr)
        if value is None:
            print(f"    {label}: sem valor na planilha; mantido o atual")
            continue
        controller._set_number_field(label, float(value), stage="fix")
        print(f"    {label}: {value} confirmado no widget")
    controller.save()
    print("    salvo pela toolbar Save")


def main(argv: list[str]) -> int:
    ids = [arg for arg in argv[1:] if not arg.startswith("-")]
    if not ids:
        print("uso: fix_product_numbers.py <item_number> [<item_number> ...]")
        return 2
    products = {p.item_number: p for p in read_products()}
    controller = FakturamaDesktopController()
    controller.ensure_running()
    hwnd = controller._find_main_hwnd()
    if hwnd is None:
        print("janela principal do Fakturama não encontrada")
        return 2
    desktop = Desktop(backend="uia")
    failed: list[str] = []
    for item in ids:
        product = products.get(item)
        if product is None:
            print(f"{item}: não encontrado na planilha")
            failed.append(item)
            continue
        print(f"{item} ({product.name}): abrindo...")
        try:
            if not open_product(controller, hwnd, desktop, item):
                print(f"{item}: detalhe não carregou o produto")
                failed.append(item)
                continue
            print(f"{item}: produto aberto; corrigindo números...")
            fix_item(controller, product)
        except FakturamaError as exc:
            print(f"{item}: falha na etapa {exc.stage}: {exc}")
            failed.append(item)
    if failed:
        print(f"falhas: {', '.join(failed)}")
        return 1
    print("remediação concluída")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
