from __future__ import annotations

from .models import Product, ValidationIssue


def validate_products(products: list[Product]) -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    seen: dict[str, int] = {}

    for product in products:
        key = product.item_number

        if not key:
            issues.append(
                ValidationIssue(
                    item_number=f"linha {product.source_row}",
                    field="ID",
                    message="código do produto (Item Number) ausente",
                )
            )
            continue

        if key in seen:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="ID",
                    message=(
                        f"código duplicado (linhas {seen[key]} e "
                        f"{product.source_row})"
                    ),
                )
            )
        else:
            seen[key] = product.source_row

        if not product.name:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Nome",
                    message="nome do produto ausente",
                )
            )

        if product.price is None:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Preço",
                    message="preço de venda ausente",
                )
            )
        elif product.price < 0:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Preço",
                    message=f"preço negativo: {product.price}",
                )
            )

        if product.cost is not None and product.cost < 0:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Custo",
                    message=f"custo negativo: {product.cost}",
                )
            )

        if product.stock is None:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Estoque",
                    message="estoque ausente",
                )
            )
        elif product.stock < 0:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Estoque",
                    message=f"estoque negativo: {product.stock}",
                )
            )

        if product.image_filename is None:
            issues.append(
                ValidationIssue(
                    item_number=key,
                    field="Imagem",
                    message="arquivo de imagem não informado",
                    fatal=False,
                )
            )

    return issues


def group_issues_by_product(
    issues: list[ValidationIssue],
) -> dict[str, list[ValidationIssue]]:
    grouped: dict[str, list[ValidationIssue]] = {}
    for issue in issues:
        grouped.setdefault(issue.item_number, []).append(issue)
    return grouped
