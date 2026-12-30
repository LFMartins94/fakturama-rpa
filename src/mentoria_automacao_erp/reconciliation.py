"""Reconciliação campo a campo entre a planilha e o banco do Fakturama.

Usada pelo fluxo de cadastro (pré-checagem de existência e verificação
pós-salvamento) e pela auditoria (``tools/audit_products.py``).

Regras:
- linha ausente -> produto não encontrado;
- mais de uma linha com o mesmo ``ITEMNUMBER`` -> duplicidade explícita
  (nunca é colapsada em uma única linha);
- divergência de qualquer campo -> lista de problemas (chamador decide
  ``NEEDS_REVIEW``/``FAIL``);
- conteúdo indeterminado (ex.: LOB não extraído) -> problema explícito,
  nunca tratado como igual.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from .fakturama_db import ProductRow
from .models import Product

NUMBER_TOLERANCE = 0.005


def _text_issues(label: str, expected, actual) -> list[str]:
    if expected is None or not str(expected).strip():
        return []
    exp = str(expected).strip()
    act = "" if actual is None else str(actual).strip()
    if act != exp:
        return [f"{label}: planilha={exp!r} banco={act!r}"]
    return []


def _category_issues(expected, actual) -> list[str]:
    if expected is None or not str(expected).strip():
        return []
    exp = str(expected).strip().casefold()
    act = "" if actual is None else str(actual).strip().casefold()
    if act != exp:
        return [f"category: planilha={exp!r} banco={act!r}"]
    return []


def _number_issues(label: str, expected: float | None, actual: float | None) -> list[str]:
    if expected is None:
        return []
    if actual is None:
        return [f"{label}: planilha={expected} banco=<sem valor>"]
    if abs(float(expected) - float(actual)) > NUMBER_TOLERANCE:
        return [f"{label}: planilha={expected} banco={actual}"]
    return []


def _description_issues(expected, row: ProductRow) -> list[str]:
    if expected is None or not str(expected).strip():
        return []
    exp = str(expected).strip()
    if row.description_text is not None:
        act = row.description_text.strip()
        if act != exp:
            return [f"description: planilha={exp!r} banco={act!r}"]
        return []
    if row.description is not None:
        act = str(row.description).strip()
        if act != exp:
            return [f"description: planilha={exp!r} banco={act!r}"]
        return []
    if row.description_chars is not None:
        return [
            "description: conteúdo do LOB indisponível "
            f"(banco reporta {row.description_chars} chars)"
        ]
    return ["description: banco sem valor"]


def _picture_issues(expected_image: Path | None, row: ProductRow) -> list[str]:
    if expected_image is None:
        return []
    if not expected_image.exists():
        return [f"picture: arquivo de imagem não encontrado ({expected_image})"]
    expected_data = expected_image.read_bytes()
    if not expected_data:
        return ["picture: arquivo de imagem vazio"]
    if row.picture_sha256 is None:
        if row.picture_bytes is None:
            return ["picture: banco sem BLOB parseável"]
        if row.picture_bytes <= 0:
            return ["picture: BLOB vazio no banco"]
        return [
            "picture: conteúdo do BLOB indisponível "
            f"(banco reporta {row.picture_bytes} bytes)"
        ]
    if row.picture_bytes is not None and row.picture_bytes != len(expected_data):
        return [
            f"picture: arquivo={len(expected_data)} bytes "
            f"banco={row.picture_bytes} bytes"
        ]
    expected_hash = hashlib.sha256(expected_data).hexdigest()
    if row.picture_sha256 != expected_hash:
        return ["picture: conteúdo da imagem difere do arquivo"]
    return []


def compare_product(
    product: Product,
    rows: Sequence[ProductRow] | None,
    expected_image: Path | None,
) -> list[str]:
    """Compara o produto da planilha com as linhas do banco.

    ``rows is None`` -> leitura indeterminada; lista vazia -> produto
    ausente; mais de uma linha -> duplicidade (e compara a primeira).
    """
    if rows is None:
        return ["banco do Fakturama indeterminado (leitura falhou)"]
    rows = list(rows)
    if not rows:
        return ["produto não encontrado no banco"]
    issues: list[str] = []
    if len(rows) > 1:
        issues.append(f"item_number duplicado no banco ({len(rows)} registros)")
    row = rows[0]
    issues += _text_issues("name", product.name, row.name)
    issues += _category_issues(product.category, row.category)
    issues += _text_issues("gtin", product.gtin, row.gtin)
    issues += _text_issues("supplier", product.supplier, row.supplier)
    issues += _description_issues(product.description, row)
    issues += _number_issues("price", product.price, row.price)
    issues += _number_issues("cost", product.cost, row.cost_price)
    issues += _number_issues("stock", product.stock, row.stock)
    issues += _picture_issues(expected_image, row)
    return issues
