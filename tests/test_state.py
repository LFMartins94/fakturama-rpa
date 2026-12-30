from __future__ import annotations

from pathlib import Path

import pytest

from mentoria_automacao_erp.models import Status
from mentoria_automacao_erp.state import StateStore


def test_initial_empty(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.json")
    assert store.statuses() == {}


def test_mark_and_reload(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.mark("2", Status.PROCESSING, stage="start", increment_attempt=True)
    store.mark("2", Status.SUCCESS, stage="verify")

    reloaded = StateStore(path)
    assert reloaded.get_status("2") is Status.SUCCESS
    entry = reloaded.get_entry("2")
    assert entry is not None
    assert entry["attempts"] == 1
    assert entry["stage"] == "verify"


def test_attempt_increment(tmp_path: Path) -> None:
    store = StateStore(tmp_path / "state.json")
    store.mark("9", Status.FAILED, stage="save", increment_attempt=True)
    store.mark("9", Status.FAILED, stage="save", increment_attempt=True)
    entry = store.get_entry("9")
    assert entry is not None
    assert entry["attempts"] == 2


def test_unknown_status_returns_none(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    store = StateStore(path)
    store.mark("1", Status.SUCCESS)
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    data["products"]["1"]["status"] = "XX"
    path.write_text(json.dumps(data), encoding="utf-8")

    assert StateStore(path).get_status("1") is None


def test_corrupt_state_raises(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text("{invalid", encoding="utf-8")
    with pytest.raises(RuntimeError):
        StateStore(path)
