"""Auditoria campo a campo: Produtos.xlsx vs banco do Fakturama.

Compara cada produto da planilha com a linha correspondente no banco
(leitura somente-leitura via fakturama_db.product_rows), incluindo
conteúdo da descrição (CLOB) e hash SHA-256 da imagem (BLOB).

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
from mentoria_automacao_erp.reconciliation import (  # noqa: E402
    NUMBER_TOLERANCE,
    compare_product,
)

__all__ = ["NUMBER_TOLERANCE", "compare_product", "main"]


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

    rows_by_item = fakturama_db.product_rows()
    if rows_by_item is None:
        print("ERRO: banco do Fakturama indeterminado (leitura falhou)")
        return 2

    image_map, _orphans, _missing = match_images(products, PRODUCT_IMAGES_DIR)

    failures = 0
    for product in products:
        item = product.item_number
        rows = rows_by_item.get(item)
        if rows is None:
            issues = ["produto não encontrado no banco"]
        else:
            issues = compare_product(product, rows, image_map.get(item))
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
