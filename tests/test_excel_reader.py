from __future__ import annotations

from pathlib import Path

import pytest

from mentoria_automacao_erp.config import EXPECTED_HEADERS, SPREADSHEET_PATH
from mentoria_automacao_erp.excel_reader import SpreadsheetError, read_products


def test_spreadsheet_exists() -> None:
    assert SPREADSHEET_PATH.exists()


def test_read_real_products() -> None:
    products = read_products()
    assert len(products) == 9
    first = products[0]
    assert first.item_number == "2"
    assert first.name == "Câmera"
    assert first.category == "Acessorios"
    assert first.gtin == "6620916"
    assert first.supplier == "127"
    assert first.image_filename == "camera.jpg"
    assert first.price == 500
    assert first.cost == 55.6
    assert first.stock == 800
    assert all(p.item_number for p in products)
    assert len({p.item_number for p in products}) == len(products)


def test_headers_cover_expected() -> None:
    from openpyxl import load_workbook

    wb = load_workbook(SPREADSHEET_PATH, read_only=True)
    try:
        ws = wb["Planilha1"]
        header = next(ws.iter_rows(values_only=True))
    finally:
        wb.close()
    headers = [str(h).strip() for h in header if h is not None]
    for expected in EXPECTED_HEADERS:
        assert expected in headers


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(SpreadsheetError):
        read_products(tmp_path / "nao_existe.xlsx")


def test_missing_column_raises(tmp_path: Path) -> None:
    from openpyxl import Workbook

    path = tmp_path / "ruim.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.append(["ID", "Nome"])
    ws.append([1, "X"])
    wb.save(path)

    with pytest.raises(SpreadsheetError) as exc:
        read_products(path)
    assert "colunas obrigatórias ausentes" in str(exc.value)
