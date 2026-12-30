from __future__ import annotations

import csv
import logging
from datetime import datetime
from pathlib import Path

from .config import REPORTS_DIR
from .models import ProductRecord, RunMode, RunSummary, Status

logger = logging.getLogger(__name__)

CSV_COLUMNS = [
    "item_number",
    "name",
    "image",
    "status",
    "attempts",
    "stage",
    "error",
    "processed_at",
]


def build_summary(
    mode: RunMode,
    records: list[ProductRecord],
    duration_seconds: float,
    report_path: Path | None,
) -> RunSummary:
    def count(status: Status) -> int:
        return sum(1 for r in records if r.status == status)

    return RunSummary(
        mode=mode,
        total_found=len(records),
        total_success=count(Status.SUCCESS),
        total_already_exists=count(Status.ALREADY_EXISTS),
        total_validation_error=count(Status.VALIDATION_ERROR),
        total_image_not_found=count(Status.IMAGE_NOT_FOUND),
        total_failed=count(Status.FAILED),
        total_needs_review=count(Status.NEEDS_REVIEW),
        total_pending=count(Status.PENDING),
        duration_seconds=duration_seconds,
        report_path=report_path,
    )


def write_report(records: list[ProductRecord], directory: Path | None = None) -> Path:
    base = directory or REPORTS_DIR
    base.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = base / f"produtos_{timestamp}.csv"

    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for record in records:
            writer.writerow(
                {
                    "item_number": record.product.item_number,
                    "name": record.product.name,
                    "image": record.product.image_filename or "",
                    "status": record.status.value,
                    "attempts": record.attempts,
                    "stage": record.stage or "",
                    "error": record.error or "",
                    "processed_at": record.processed_at or "",
                }
            )

    logger.info("relatório de produtos gravado em %s", path)
    return path


def summary_as_text(summary: RunSummary) -> str:
    lines = [
        "Resumo da execução",
        f"  Modo:                     {summary.mode}",
        f"  Produtos encontrados:     {summary.total_found}",
        f"  Cadastrados (SUCCESS):    {summary.total_success}",
        f"  Já existentes:            {summary.total_already_exists}",
        f"  Erros de validação:       {summary.total_validation_error}",
        f"  Imagem não encontrada:    {summary.total_image_not_found}",
        f"  Falhas:                   {summary.total_failed}",
        f"  Revisão humana:           {summary.total_needs_review}",
        f"  Pendentes:                {summary.total_pending}",
        f"  Duração:                  {summary.duration_seconds:.1f}s",
    ]
    if summary.report_path:
        lines.append(f"  Relatório:                {summary.report_path}")
    return "\n".join(lines)
