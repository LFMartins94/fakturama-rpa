"""Auditoria campo a campo: Produtos.xlsx vs banco do Fakturama.

Compara cada produto da planilha com a linha correspondente no banco
(leitura somente-leitura via fakturama_db.product_records).

Uso:
    uv run python tools/audit_products.py [--only ID]
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mentoria_automacao_erp import fakturama_db  # noqa: E402
from mentoria_automacao_erp.config import (  # noqa: E402
    PRODUCT_IMAGES_DIR,
    setup_logging,
)
from mentoria_automacao_erp.excel_reader import read_products  # noqa: E402
from mentoria_automacao_erp.image_matcher import match_images  # noqa: E402
from mentoria_automacao_erp.models import Product  # noqa: E402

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


def _description_issues(expected, row: fakturama_db.ProductRow) -> list[str]:
    if expected is None or not str(expected).strip():
        return []
    exp = str(expected).strip()
    if row.description is not None:
        act = str(row.description).strip()
        if act != exp:
            return [f"description: planilha={exp!r} banco={act!r}"]
        return []
    if row.description_chars is None:
        return ["description: banco sem valor"]
    issues: list[str] = []
    if row.description_chars != len(exp):
        issues.append(
            f"description: planilha={len(exp)} chars "
            f"banco=LOB({row.description_chars} chars)"
        )
    found = fakturama_db.lobs_contain_text(exp)
    if found is False:
        issues.append("description: texto não encontrado em Database.lobs")
    return issues


def compare_product(
    product: Product,
    row: fakturama_db.ProductRow,
    expected_image: Path | None,
) -> list[str]:
    issues: list[str] = []
    issues += _text_issues("name", product.name, row.name)
    issues += _category_issues(product.category, row.category)
    issues += _text_issues("gtin", product.gtin, row.gtin)
    issues += _text_issues("supplier", product.supplier, row.supplier)
    issues += _description_issues(product.description, row)
    issues += _number_issues("price", product.price, row.price)
    issues += _number_issues("cost", product.cost, row.cost_price)
    issues += _number_issues("stock", product.stock, row.stock)
    if expected_image is not None:
        if row.picture_bytes is None:
            issues.append("picture: banco sem BLOB parseável")
        elif row.picture_bytes <= 0:
            issues.append("picture: BLOB vazio no banco")
        elif expected_image.exists():
            expected_size = expected_image.stat().st_size
            if row.picture_bytes != expected_size:
                issues.append(
                    f"picture: arquivo={expected_size} bytes "
                    f"banco={row.picture_bytes} bytes"
                )
    return issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audita produtos da planilha contra o banco do Fakturama."
    )
    parser.add_argument(
        "--only",
        metavar="ID",
        help="audita somente o produto com o ID informado",
    )
    args = parser.parse_args(argv)
    setup_logging(logging.WARNING)

    products = read_products()
    if args.only:
        products = [p for p in products if p.item_number == args.only]
        if not products:
            print(f"ERRO: produto {args.only} não encontrado na planilha")
            return 2

    records = fakturama_db.product_records()
    if records is None:
        print("ERRO: banco do Fakturama indeterminado (leitura falhou)")
        return 2

    image_map, _orphans, _missing = match_images(products, PRODUCT_IMAGES_DIR)

    failures = 0
    for product in products:
        item = product.item_number
        row = records.get(item)
        if row is None:
            issues = ["produto não encontrado no banco"]
        else:
            issues = compare_product(product, row, image_map.get(item))
        if issues:
            failures += 1
            print(f"[FAIL] {item} ({product.name})")
            for issue in issues:
                print(f"       - {issue}")
        else:
            print(f"[OK ] {item} ({product.name})")

    total = len(products)
    print(f"\nauditoria: {total - failures}/{total} produtos conferem")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
