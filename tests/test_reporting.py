from __future__ import annotations

from pathlib import Path

from mentoria_automacao_erp.models import (
    Product,
    ProductRecord,
    RunMode,
    Status,
)
from mentoria_automacao_erp.reporting import (
    build_summary,
    summary_as_text,
    write_report,
)


def _record(item: str, status: Status) -> ProductRecord:
    product = Product(
        item_number=item,
        name=f"P {item}",
        category=None,
        gtin=None,
        supplier=None,
        description=None,
        image_filename="a.jpg",
        price=1.0,
        cost=None,
        stock=1.0,
        source_row=2,
    )
    return ProductRecord(product=product, status=status)


def test_write_report(tmp_path: Path) -> None:
    records = [
        _record("1", Status.SUCCESS),
        _record("2", Status.FAILED),
    ]
    path = write_report(records, tmp_path)
    assert path.exists()
    content = path.read_text(encoding="utf-8-sig")
    assert "item_number" in content
    assert "1,P 1,a.jpg,SUCCESS" in content.replace('"', "")
    assert "FAILED" in content


def test_summary_counts() -> None:
    records = [
        _record("1", Status.SUCCESS),
        _record("2", Status.SUCCESS),
        _record("3", Status.ALREADY_EXISTS),
        _record("4", Status.FAILED),
        _record("5", Status.NEEDS_REVIEW),
        _record("6", Status.PENDING),
        _record("7", Status.VALIDATION_ERROR),
        _record("8", Status.IMAGE_NOT_FOUND),
    ]
    summary = build_summary(RunMode.FULL, records, 12.5, None)
    assert summary.total_found == 8
    assert summary.total_success == 2
    assert summary.total_already_exists == 1
    assert summary.total_failed == 1
    assert summary.total_needs_review == 1
    assert summary.total_pending == 1
    assert summary.total_validation_error == 1
    assert summary.total_image_not_found == 1
    text = summary_as_text(summary)
    assert "Produtos encontrados:     8" in text
    assert "12.5s" in text
