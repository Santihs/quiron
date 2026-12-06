import json

import pytest

from quiron.errors import QuironError
from quiron.progress import read_progress
from quiron.vault import Vault


def _vault(tmp_path, data=None, raw: str | None = None) -> Vault:
    meta = tmp_path / "00-Meta"
    meta.mkdir()
    if raw is not None:
        (meta / "progress.json").write_text(raw, encoding="utf-8")
    elif data is not None:
        (meta / "progress.json").write_text(json.dumps(data), encoding="utf-8")
    return Vault(root=tmp_path)


def test_missing(tmp_path):
    assert read_progress(_vault(tmp_path)) == (None, "missing")


def test_meta_shape(tmp_path):
    core, shape = read_progress(
        _vault(
            tmp_path,
            {
                "meta": {
                    "next_up": "Gaussian",
                    "study_streak": 1,
                    "total_hours_logged": 42.25,
                    "last_session_date": "2026-12-01",
                    "current_phase": 0,
                },
                "phases": [],
            },
        )
    )
    assert shape == "meta"
    assert core is not None
    assert (core.next_up, core.streak, core.hours, core.last_session) == ("Gaussian", 1, 42.25, "2026-12-01")
    assert core.extra == {"phases": [], "meta": {"current_phase": 0}}


def test_flat_shape(tmp_path):
    core, shape = read_progress(
        _vault(tmp_path, {"goal": "Pass", "next_up": "Q3", "streak": 6, "hours": 20.0, "phase": "r4"})
    )
    assert shape == "flat"
    assert core is not None
    assert (core.goal, core.next_up, core.streak, core.hours) == ("Pass", "Q3", 6, 20.0)
    assert core.extra == {"phase": "r4"}


def test_sections_shape(tmp_path):
    core, shape = read_progress(
        _vault(
            tmp_path,
            {
                "course": "Claude Code",
                "last_updated": "2026-07-28",
                "sections": [
                    {"title": "Intro", "lessons": [{"title": "L1", "status": "done", "date": "2026-06-26"}]},
                    {"title": "Hooks", "lessons": [
                        {"title": "L2", "status": "done", "date": "2026-07-01"},
                        {"title": "L3", "status": "pending"},
                    ]},
                ],
            },
        )
    )
    assert shape == "sections"
    assert core is not None
    assert core.goal == "Claude Code"
    assert core.next_up == "Hooks — L3"
    assert core.last_session == "2026-07-01"
    assert "sections" in core.extra


def test_sections_next_up_falls_back_to_empty_section(tmp_path):
    core, _ = read_progress(
        _vault(
            tmp_path,
            {
                "course": "c",
                "sections": [
                    {"title": "A", "status": "done", "lessons": [{"title": "L1", "status": "done"}]},
                    {"title": "B", "status": "not_started", "lessons": []},
                ],
            },
        )
    )
    assert core is not None
    assert core.next_up == "B"


def test_core_shape_roundtrip(tmp_path):
    core, shape = read_progress(_vault(tmp_path, {"goal": "g", "streak": 2, "extra": {"a": 1}}))
    assert shape == "core"
    assert core is not None
    assert core.extra == {"a": 1}


def test_unknown_shape_keeps_everything(tmp_path):
    core, shape = read_progress(_vault(tmp_path, {"foo": 1}))
    assert shape == "unknown"
    assert core is not None
    assert core.extra == {"foo": 1}


def test_invalid_json(tmp_path):
    with pytest.raises(QuironError) as exc:
        read_progress(_vault(tmp_path, raw="{nope"))
    assert exc.value.code == "INVALID_PROGRESS"
