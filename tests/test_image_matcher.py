from __future__ import annotations

from pathlib import Path

from mentoria_automacao_erp.image_matcher import (
    build_image_index,
    match_images,
)
from mentoria_automacao_erp.models import Product


def _product(item: str, image: str | None) -> Product:
    return Product(
        item_number=item,
        name=f"P {item}",
        category=None,
        gtin=None,
        supplier=None,
        description=None,
        image_filename=image,
        price=1.0,
        cost=None,
        stock=1.0,
        source_row=2,
    )


def test_build_index(images_dir: Path) -> None:
    index = build_image_index(images_dir)
    assert "teclado.jpg" in index
    assert "orfã.png" in index


def test_match_and_orphans(images_dir: Path) -> None:
    products = [_product("1", "teclado.jpg"), _product("2", "falta.jpg")]
    matched, orphans, missing = match_images(products, images_dir)
    assert set(matched) == {"1"}
    assert missing == ["2"]
    assert orphans == ["orfã.png"]


def test_case_insensitive_match(images_dir: Path) -> None:
    products = [_product("1", "TECLADO.JPG")]
    matched, _, missing = match_images(products, images_dir)
    assert set(matched) == {"1"}
    assert missing == []


def test_real_product_images() -> None:
    from mentoria_automacao_erp.excel_reader import read_products

    products = read_products()
    matched, orphans, missing = match_images(products)
    assert missing == []
    assert len(matched) == 9
    assert "mouse.jpg" in orphans
