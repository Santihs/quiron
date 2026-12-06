"""Read `00-Meta/progress.json` into a common core, whatever its legacy shape.

Read-only in Phase A: known shapes are mapped in memory; nothing is written.
Fields not in the core are kept verbatim under `extra`.

Shapes:
  core       {goal, next_up, streak, hours, last_session, extra}
  meta       {meta: {next_up, study_streak, total_hours_logged, last_session_date, ...}, ...}
  flat       {goal, next_up, streak, hours, ...}
  sections   {course, sections: [{title, lessons: [{title, status, date}]}], ...}
"""

from __future__ import annotations

import json
from typing import Any
from typing import Literal

from pydantic import BaseModel
from pydantic import Field

from .errors import QuironError
from .vault import Vault

PROGRESS_PATH = "00-Meta/progress.json"
Shape = Literal["core", "meta", "flat", "sections", "missing", "unknown"]
CORE_KEYS = {"goal", "next_up", "streak", "hours", "last_session", "extra"}


class ProgressCore(BaseModel):
    goal: str | None = None
    next_up: str | None = None
    streak: int | None = None
    hours: float | None = None
    last_session: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


def detect_shape(data: object) -> Shape:
    if not isinstance(data, dict):
        return "unknown"
    if "extra" in data and set(data) <= CORE_KEYS:
        return "core"
    if isinstance(data.get("meta"), dict):
        return "meta"
    if isinstance(data.get("sections"), list):
        return "sections"
    if {"goal", "next_up"} & set(data):
        return "flat"
    return "unknown"


def to_core(data: dict[str, Any], shape: Shape) -> ProgressCore:
    if shape == "core":
        return ProgressCore.model_validate(data)
    if shape == "meta":
        meta = dict(data["meta"])
        core = ProgressCore(
            next_up=meta.pop("next_up", None),
            streak=meta.pop("study_streak", None),
            hours=meta.pop("total_hours_logged", None),
            last_session=meta.pop("last_session_date", None),
        )
        core.extra = {**{k: v for k, v in data.items() if k != "meta"}, "meta": meta}
        return core
    if shape == "flat":
        rest = dict(data)
        core = ProgressCore(
            goal=rest.pop("goal", None),
            next_up=rest.pop("next_up", None),
            streak=rest.pop("streak", None),
            hours=rest.pop("hours", None),
            last_session=rest.pop("last_session", None),
        )
        core.extra = rest
        return core
    if shape == "sections":
        rest = dict(data)
        core = ProgressCore(
            goal=rest.pop("course", None),
            next_up=_first_open_lesson(data["sections"]),
            last_session=_last_lesson_date(data["sections"]) or data.get("last_updated"),
        )
        core.extra = rest
        return core
    return ProgressCore(extra=dict(data))


def _first_open_lesson(sections: list[dict[str, Any]]) -> str | None:
    for section in sections:
        for lesson in section.get("lessons", []):
            if lesson.get("status") != "done":
                return f"{section.get('title', '?')} — {lesson.get('title', '?')}"
        if section.get("status") != "done" and not section.get("lessons"):
            return str(section.get("title", "?"))
    return None


def _last_lesson_date(sections: list[dict[str, Any]]) -> str | None:
    dates = [
        lesson["date"]
        for section in sections
        for lesson in section.get("lessons", [])
        if lesson.get("date")
    ]
    return max(dates) if dates else None


def read_progress(vault: Vault) -> tuple[ProgressCore | None, Shape]:
    path = vault.path(PROGRESS_PATH)
    if not path.is_file():
        return None, "missing"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise QuironError(
            "INVALID_PROGRESS", f"invalid {PROGRESS_PATH}: {exc}", exit_code=4
        ) from exc
    shape = detect_shape(data)
    if shape == "unknown":
        return ProgressCore(extra=data if isinstance(data, dict) else {"raw": data}), shape
    return to_core(data, shape), shape
