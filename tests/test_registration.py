from __future__ import annotations

from pathlib import Path

import pytest

from mentoria_automacao_erp.errors import FakturamaError
from mentoria_automacao_erp.models import (
    Product,
    ProductRecord,
    RunMode,
    Status,
)
from mentoria_automacao_erp.registration import (
    prepare_records,
    process_record,
    run,
    select_for_mode,
)
from mentoria_automacao_erp.state import StateStore


class FakeController:
    def __init__(
        self,
        exists_sequences: dict[str, list[bool | None]] | None = None,
        fail_register: dict[str, str] | None = None,
    ) -> None:
        self.exists_sequences = exists_sequences or {}
        self.fail_register = fail_register or {}
        self.registered: list[str] = []
        self.ensured = False

    def ensure_running(self) -> None:
        self.ensured = True

    def product_exists(self, item_number: str) -> bool | None:
        seq = self.exists_sequences.get(item_number)
        if seq:
            return seq.pop(0)
        return False

    def register_product(self, record: ProductRecord) -> None:
        item = record.product.item_number
        if item in self.fail_register:
            raise FakturamaError("save", self.fail_register[item])
        self.registered.append(item)


def _products() -> list[Product]:
    return [
        Product(
            item_number="1",
            name="A",
            category="Cat",
            gtin="1",
            supplier="127",
            description="d",
            image_filename="a.jpg",
            price=10.0,
            cost=1.0,
            stock=1.0,
            source_row=2,
        ),
        Product(
            item_number="2",
            name="B",
            category="Cat",
            gtin="2",
            supplier="127",
            description="d",
            image_filename="b.jpg",
            price=20.0,
            cost=2.0,
            stock=2.0,
            source_row=3,
        ),
    ]


def _run(
    mode: RunMode,
    controller: FakeController | None,
    state: StateStore,
    tmp_path: Path,
    single_id: str | None = None,
    products: list[Product] | None = None,
    ensure_images: bool = True,
):
    if ensure_images:
        for filename in ("a.jpg", "b.jpg"):
            path = tmp_path / filename
            if not path.exists():
                path.write_bytes(b"\xff\xd8\xff")
    return run(
        mode,
        single_id=single_id,
        state=state,
        controller=controller,
        products=products if products is not None else _products(),
        image_directory=tmp_path,
        report_directory=tmp_path,
    )


def test_dry_run_marks_missing_images(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    summary, records = _run(
        RunMode.DRY_RUN, None, state, tmp_path, ensure_images=False
    )
    assert summary.total_found == 2
    assert all(r.status is Status.IMAGE_NOT_FOUND for r in records)
    assert state.statuses() == {}


def test_full_success(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    controller = FakeController(
        exists_sequences={"1": [False, True], "2": [False, True]}
    )
    summary, _ = _run(RunMode.FULL, controller, state, tmp_path)
    assert controller.ensured
    assert controller.registered == ["1", "2"]
    assert summary.total_success == 2
    assert state.get_status("1") is Status.SUCCESS


def test_already_exists_not_registered(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    controller = FakeController(exists_sequences={"1": [True], "2": [True]})
    summary, _ = _run(RunMode.FULL, controller, state, tmp_path)
    assert controller.registered == []
    assert summary.total_already_exists == 2


def test_unknown_existence_goes_to_review(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    controller = FakeController(
        exists_sequences={"1": [None], "2": [False, True]}
    )
    summary, _ = _run(RunMode.FULL, controller, state, tmp_path)
    assert summary.total_needs_review == 1
    assert summary.total_success == 1
    assert state.get_status("1") is Status.NEEDS_REVIEW


def test_register_failure_records_stage(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    controller = FakeController(
        exists_sequences={"1": [False], "2": [False, True]},
        fail_register={"1": "campo obrigatório"},
    )
    summary, records = _run(RunMode.FULL, controller, state, tmp_path)
    r1 = next(r for r in records if r.product.item_number == "1")
    assert r1.status is Status.FAILED
    assert r1.stage == "save"
    assert "campo obrigatório" in (r1.error or "")
    assert state.get_status("1") is Status.FAILED
    r2 = next(r for r in records if r.product.item_number == "2")
    assert r2.status is Status.SUCCESS


def test_save_without_verification_goes_to_review(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    controller = FakeController(exists_sequences={"1": [False, False]})
    summary, _ = _run(
        RunMode.SINGLE, controller, state, tmp_path, single_id="1"
    )
    assert summary.total_needs_review == 1
    assert state.get_status("1") is Status.NEEDS_REVIEW


def test_resume_skips_success(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    state.mark("1", Status.SUCCESS)
    state.mark("2", Status.PROCESSING)
    controller = FakeController(exists_sequences={"2": [False, True]})
    summary, records = _run(RunMode.RESUME, controller, state, tmp_path)
    r1 = next(r for r in records if r.product.item_number == "1")
    assert r1.status is Status.SUCCESS
    assert controller.registered == ["2"]
    assert summary.total_success == 2


def test_interrupted_processing_needs_review(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    state.mark("1", Status.PROCESSING)
    controller = FakeController(exists_sequences={"1": [False]})
    summary, records = _run(RunMode.FULL, controller, state, tmp_path)
    r1 = next(r for r in records if r.product.item_number == "1")
    assert r1.status is Status.NEEDS_REVIEW
    assert controller.registered == ["2"]


def test_resume_reconciles_interrupted_via_system(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    state.mark("1", Status.PROCESSING)
    controller = FakeController(exists_sequences={"1": [True]})
    summary, _ = _run(RunMode.RESUME, controller, state, tmp_path)
    assert summary.total_already_exists == 1
    assert controller.registered == ["2"]


def test_reprocess_only_failed(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    state.mark("1", Status.FAILED)
    state.mark("2", Status.SUCCESS)
    controller = FakeController(exists_sequences={"1": [False, True]})
    summary, _ = _run(RunMode.REPROCESS, controller, state, tmp_path)
    assert controller.registered == ["1"]
    assert summary.total_success == 2


def test_single_unknown_id_raises(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    with pytest.raises(ValueError, match="não encontrado"):
        _run(RunMode.SINGLE, FakeController(), state, tmp_path, single_id="999")


def test_full_requires_controller(tmp_path: Path) -> None:
    state = StateStore(tmp_path / "state.json")
    with pytest.raises(ValueError, match="controller"):
        _run(RunMode.FULL, None, state, tmp_path)


def test_select_modes() -> None:
    products = _products()
    p1 = ProductRecord(product=products[0], status=Status.PENDING)
    p2 = ProductRecord(product=products[1], status=Status.FAILED)
    p3_product = Product(
        item_number="3",
        name="C",
        category=None,
        gtin=None,
        supplier=None,
        description=None,
        image_filename=None,
        price=1.0,
        cost=None,
        stock=1.0,
        source_row=4,
    )
    p3 = ProductRecord(product=p3_product, status=Status.SUCCESS)
    records = [p1, p2, p3]
    assert select_for_mode(records, RunMode.FULL, None) == [p1]
    assert select_for_mode(records, RunMode.REPROCESS, None) == [p2]
    assert select_for_mode(records, RunMode.SINGLE, "1") == [p1]
    assert select_for_mode(records, RunMode.DRY_RUN, None) == []
