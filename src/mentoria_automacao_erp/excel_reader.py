from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from openpyxl import load_workbook

from .config import EXPECTED_HEADERS, SHEET_NAME, SPREADSHEET_PATH
from .models import Product

logger = logging.getLogger(__name__)


class SpreadsheetError(Exception):
    pass


def _to_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value).strip()
    return text or None


def _to_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"valor booleano inesperado: {value!r}")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(".", "").replace(",", ".")
    if not text:
        return None
    return float(text)


def read_products(path: Path | None = None) -> list[Product]:
    spreadsheet = path or SPREADSHEET_PATH
    if not spreadsheet.exists():
        raise SpreadsheetError(f"planilha não encontrada: {spreadsheet}")

    workbook = load_workbook(spreadsheet, read_only=True, data_only=True)
    try:
        if SHEET_NAME in workbook.sheetnames:
            worksheet = workbook[SHEET_NAME]
        else:
            worksheet = workbook.worksheets[0]
            logger.warning(
                "aba '%s' não encontrada; usando '%s'",
                SHEET_NAME,
                worksheet.title,
            )

        rows = worksheet.iter_rows(values_only=True)
        try:
            header_row = next(rows)
        except StopIteration:
            raise SpreadsheetError("planilha vazia") from None

        headers = [str(h).strip() if h is not None else "" for h in header_row]
        missing = [h for h in EXPECTED_HEADERS if h not in headers]
        if missing:
            raise SpreadsheetError(
                f"colunas obrigatórias ausentes: {', '.join(missing)}"
            )

        index = {name: headers.index(name) for name in EXPECTED_HEADERS}
        products: list[Product] = []

        for row_number, row in enumerate(rows, start=2):
            if row is None or all(cell is None for cell in row):
                continue

            def cell(name: str) -> Any:
                pos = index[name]
                return row[pos] if pos < len(row) else None

            item_number = _to_str(cell("ID"))
            name = _to_str(cell("Nome"))
            if item_number is None and name is None:
                continue

            try:
                price = _to_number(cell("Preço"))
                cost = _to_number(cell("Custo"))
                stock = _to_number(cell("Estoque"))
            except ValueError as exc:
                raise SpreadsheetError(
                    f"linha {row_number}: valor numérico inválido ({exc})"
                ) from exc

            products.append(
                Product(
                    item_number=item_number or "",
                    name=name or "",
                    category=_to_str(cell("Categoria")),
                    gtin=_to_str(cell("GTIN")),
                    supplier=_to_str(cell("Supplier")),
                    description=_to_str(cell("Descrição")),
                    image_filename=_to_str(cell("Imagem")),
                    price=price,
                    cost=cost,
                    stock=stock,
                    source_row=row_number,
                )
            )

        logger.info("%d produto(s) lido(s) de %s", len(products), spreadsheet.name)
        return products
    finally:
        workbook.close()
