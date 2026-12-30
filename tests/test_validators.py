from __future__ import annotations

from mentoria_automacao_erp.models import Product
from mentoria_automacao_erp.validators import validate_products


def _product(**overrides) -> Product:
    base = dict(
        item_number="1",
        name="Prod",
        category="Cat",
        gtin="111",
        supplier="127",
        description="desc",
        image_filename="a.jpg",
        price=10.0,
        cost=1.0,
        stock=5.0,
        source_row=2,
    )
    base.update(overrides)
    return Product(**base)


def test_valid_products_no_issues() -> None:
    issues = validate_products([_product()])
    assert issues == []


def test_duplicate_ids() -> None:
    issues = validate_products(
        [_product(), _product(source_row=3)]
    )
    assert any("duplicado" in i.message for i in issues)


def test_missing_name_and_price() -> None:
    issues = validate_products(
        [_product(name="", price=None, stock=None)]
    )
    fields = {i.field for i in issues}
    assert {"Nome", "Preço", "Estoque"} <= fields


def test_negative_values() -> None:
    issues = validate_products(
        [_product(price=-1, cost=-2, stock=-3)]
    )
    assert len([i for i in issues if i.fatal]) == 3


def test_missing_image_is_non_fatal() -> None:
    issues = validate_products([_product(image_filename=None)])
    assert len(issues) == 1
    assert issues[0].fatal is False
