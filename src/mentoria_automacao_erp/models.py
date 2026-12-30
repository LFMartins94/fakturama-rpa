from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path


class Status(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    SUCCESS = "SUCCESS"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    IMAGE_NOT_FOUND = "IMAGE_NOT_FOUND"
    FAILED = "FAILED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class RunMode(StrEnum):
    DRY_RUN = "dry-run"
    SINGLE = "single"
    FULL = "full"
    RESUME = "resume"
    REPROCESS = "reprocess"


@dataclass(frozen=True)
class Product:
    item_number: str
    name: str
    category: str | None
    gtin: str | None
    supplier: str | None
    description: str | None
    image_filename: str | None
    price: float | None
    cost: float | None
    stock: float | None
    source_row: int


@dataclass(frozen=True)
class ValidationIssue:
    item_number: str
    field: str
    message: str
    fatal: bool = True


@dataclass
class ProductRecord:
    product: Product
    status: Status = Status.PENDING
    image_path: Path | None = None
    attempts: int = 0
    stage: str | None = None
    error: str | None = None
    processed_at: str | None = None
    issues: list[ValidationIssue] = field(default_factory=list)


@dataclass(frozen=True)
class RunSummary:
    mode: RunMode
    total_found: int
    total_success: int
    total_already_exists: int
    total_validation_error: int
    total_image_not_found: int
    total_failed: int
    total_needs_review: int
    total_pending: int
    duration_seconds: float
    report_path: Path | None
