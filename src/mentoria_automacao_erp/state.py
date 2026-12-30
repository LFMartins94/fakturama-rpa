from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .config import STATE_DIR, STATE_FILE
from .models import Status

logger = logging.getLogger(__name__)

STATE_VERSION = 1


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class StateStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or STATE_FILE
        self._data: dict = {"version": STATE_VERSION, "products": {}}
        if self.path.exists():
            self._load()

    def _load(self) -> None:
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict) and isinstance(
                loaded.get("products"), dict
            ):
                self._data = loaded
            else:
                logger.warning("arquivo de estado inválido; iniciando vazio")
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(
                f"falha ao ler estado em {self.path}: {exc}"
            ) from exc

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=str(self.path.parent), suffix=".tmp"
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, ensure_ascii=False, indent=2)
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def get_status(self, item_number: str) -> Status | None:
        entry = self._data["products"].get(item_number)
        if not entry:
            return None
        try:
            return Status(entry.get("status"))
        except ValueError:
            return None

    def get_entry(self, item_number: str) -> dict | None:
        return self._data["products"].get(item_number)

    def mark(
        self,
        item_number: str,
        status: Status,
        *,
        stage: str | None = None,
        error: str | None = None,
        increment_attempt: bool = False,
    ) -> None:
        entry = self._data["products"].setdefault(
            item_number,
            {"attempts": 0},
        )
        entry["status"] = status.value
        entry["stage"] = stage
        entry["error"] = error
        entry["updated_at"] = _now_iso()
        if increment_attempt:
            entry["attempts"] = int(entry.get("attempts", 0)) + 1
        if "first_seen_at" not in entry:
            entry["first_seen_at"] = entry["updated_at"]
        self._save()

    def statuses(self) -> dict[str, Status]:
        result: dict[str, Status] = {}
        for key, entry in self._data["products"].items():
            try:
                result[key] = Status(entry.get("status"))
            except ValueError:
                continue
        return result

    def as_dict(self) -> dict:
        return dict(self._data)
