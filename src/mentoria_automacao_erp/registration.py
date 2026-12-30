from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Protocol

from .errors import (
    SAFETY_STOP_STAGES,
    FakturamaError,
    UnexpectedDialogError,
    UserDraftConflictError,
)
from .fakturama_db import ProductRow
from .image_matcher import match_images
from .models import (
    Product,
    ProductRecord,
    RunMode,
    RunSummary,
    Status,
)
from .reconciliation import compare_product
from .reporting import build_summary, write_report
from .state import StateStore
from .validators import group_issues_by_product, validate_products

logger = logging.getLogger(__name__)

PROCESSABLE = (Status.PENDING, Status.FAILED, Status.NEEDS_REVIEW)

SAFETY_ERRORS = (UserDraftConflictError, UnexpectedDialogError)


class FakturamaController(Protocol):
    def ensure_running(self) -> None: ...

    def preflight(self) -> None: ...

    def product_rows(self, item_number: str) -> list[ProductRow] | None: ...

    def register_product(self, record: ProductRecord) -> None: ...


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def prepare_records(
    products: list[Product],
    image_directory=None,
) -> list[ProductRecord]:
    issues = validate_products(products)
    grouped = group_issues_by_product(issues)
    image_map, _orphans, missing_images = match_images(
        products, image_directory
    )
    missing_image_set = set(missing_images)

    records: list[ProductRecord] = []
    for product in products:
        key = product.item_number or f"linha {product.source_row}"
        record = ProductRecord(product=product)
        record.issues = grouped.get(key, [])
        record.image_path = image_map.get(product.item_number)

        fatal_issues = [i for i in record.issues if i.fatal]
        if fatal_issues:
            record.status = Status.VALIDATION_ERROR
            record.error = "; ".join(
                f"{i.field}: {i.message}" for i in fatal_issues
            )
        elif product.item_number in missing_image_set:
            record.status = Status.IMAGE_NOT_FOUND
            record.error = "imagem não encontrada em 'Imagens Produtos'"
        else:
            record.status = Status.PENDING
        records.append(record)

    return records


def _apply_state(records: list[ProductRecord], state: StateStore) -> None:
    """Sobrepose estados históricos do sistema sobre os registros atuais.

    Apenas estados do lado do sistema são sobrepostos; validação e imagens
    são sempre reavaliadas a partir dos dados atuais da planilha/pasta.
    """
    stored = state.statuses()
    overlay = (
        Status.SUCCESS,
        Status.ALREADY_EXISTS,
        Status.FAILED,
        Status.PROCESSING,
        Status.NEEDS_REVIEW,
    )
    for record in records:
        prior = stored.get(record.product.item_number)
        if prior is None or record.status is not Status.PENDING:
            continue
        if prior is Status.PROCESSING:
            record.status = Status.NEEDS_REVIEW
            record.error = (
                "execução anterior interrompida em PROCESSING; "
                "reconciliar com o sistema"
            )
        elif prior in overlay:
            record.status = prior
            if prior is Status.NEEDS_REVIEW:
                record.error = record.error or "pendente de revisão humana"


def select_for_mode(
    records: list[ProductRecord], mode: RunMode, single_id: str | None
) -> list[ProductRecord]:
    if mode is RunMode.SINGLE:
        if not single_id:
            raise ValueError("--single exige um ID de produto")
        selected = [
            r for r in records if r.product.item_number == single_id
        ]
        if not selected:
            raise ValueError(
                f"produto '{single_id}' não encontrado na planilha"
            )
        return selected

    if mode is RunMode.FULL:
        return [r for r in records if r.status is Status.PENDING]

    if mode is RunMode.RESUME:
        return [
            r
            for r in records
            if r.status in (Status.PENDING, Status.NEEDS_REVIEW)
        ]

    if mode is RunMode.REPROCESS:
        return [r for r in records if r.status is Status.FAILED]

    return []


def process_record(
    record: ProductRecord,
    state: StateStore,
    controller: FakturamaController,
) -> ProductRecord:
    item = record.product.item_number

    def mark(stage: str, message: str | None, status: Status) -> None:
        record.status = status
        record.stage = stage
        record.error = message
        record.processed_at = _now_iso()
        state.mark(item, status, stage=stage, error=message)

    def fail(stage: str, message: str, status: Status) -> None:
        mark(stage, message, status)

    try:
        controller.preflight()
    except FakturamaError as exc:
        status = (
            Status.NEEDS_REVIEW
            if isinstance(exc, SAFETY_ERRORS)
            else Status.FAILED
        )
        fail(exc.stage, str(exc), status)
        return record

    record.status = Status.PROCESSING
    record.processed_at = _now_iso()
    record.attempts += 1
    state.mark(
        item, Status.PROCESSING, stage="start", increment_attempt=True
    )

    try:
        rows = controller.product_rows(item)
        if rows is None:
            fail(
                "check_exists",
                "não foi possível determinar se o produto já existe",
                Status.NEEDS_REVIEW,
            )
            return record
        if rows:
            issues = compare_product(record.product, rows, record.image_path)
            if issues:
                fail(
                    "check_exists",
                    "produto já existe no sistema com divergências: "
                    + "; ".join(issues),
                    Status.NEEDS_REVIEW,
                )
            else:
                mark("check_exists", None, Status.ALREADY_EXISTS)
            return record

        controller.register_product(record)

        rows = controller.product_rows(item)
        if rows is None:
            fail(
                "verify",
                "salvo, mas não foi possível confirmar no sistema",
                Status.NEEDS_REVIEW,
            )
        elif not rows:
            fail(
                "verify",
                "salvo, mas não foi encontrado no sistema",
                Status.NEEDS_REVIEW,
            )
        else:
            issues = compare_product(record.product, rows, record.image_path)
            if issues:
                fail(
                    "verify",
                    "salvo, mas com divergências: " + "; ".join(issues),
                    Status.NEEDS_REVIEW,
                )
            else:
                mark("verify", None, Status.SUCCESS)
    except FakturamaError as exc:
        status = (
            Status.NEEDS_REVIEW
            if isinstance(exc, SAFETY_ERRORS)
            else Status.FAILED
        )
        fail(exc.stage, str(exc), status)
    except Exception as exc:  # noqa: BLE001 - última linha de defesa
        logger.exception("erro inesperado no produto %s", item)
        fail("unknown", f"{type(exc).__name__}: {exc}", Status.FAILED)

    return record


def run(
    mode: RunMode,
    *,
    single_id: str | None = None,
    state: StateStore | None = None,
    controller: FakturamaController | None = None,
    products: list[Product] | None = None,
    image_directory=None,
    report_directory=None,
) -> tuple[RunSummary, list[ProductRecord]]:
    started = datetime.now()
    store = state or StateStore()

    if products is None:
        from .excel_reader import read_products

        products = read_products()

    records = prepare_records(products, image_directory)
    _apply_state(records, store)

    if mode is RunMode.DRY_RUN:
        for record in records:
            logger.info(
                "[dry-run] %s | %s | %s%s",
                record.product.item_number,
                record.status,
                record.product.name,
                f" | {record.error}" if record.error else "",
            )
        report_path = write_report(records, report_directory)
        summary = build_summary(
            mode,
            records,
            (datetime.now() - started).total_seconds(),
            report_path,
        )
        return summary, records

    if controller is None:
        raise ValueError("modo de execução real requer um controller")

    selected = select_for_mode(records, mode, single_id)
    if not selected:
        logger.info("nenhum produto elegível no modo %s", mode)

    controller.ensure_running()

    for record in selected:
        if record.status in (Status.VALIDATION_ERROR, Status.IMAGE_NOT_FOUND):
            logger.info(
                "produto %s ignorado (status %s)",
                record.product.item_number,
                record.status,
            )
            continue
        process_record(record, store, controller)
        if record.status is Status.NEEDS_REVIEW and record.stage in SAFETY_STOP_STAGES:
            logger.warning(
                "execução interrompida por segurança no produto %s (etapa %s): %s",
                record.product.item_number,
                record.stage,
                record.error,
            )
            break

    report_path = write_report(records, report_directory)
    summary = build_summary(
        mode,
        records,
        (datetime.now() - started).total_seconds(),
        report_path,
    )
    return summary, records
