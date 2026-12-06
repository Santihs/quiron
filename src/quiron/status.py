"""Canonical note status vocabulary (two axes) and legacy alias normalization.

knowledge axis: how well a concept is known  -> seed, learning, solid
work axis:      how far a work item has gone -> planned, active, on-hold, done
`dropped` belongs to both axes.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal

Axis = Literal["knowledge", "work", "both"]
Issue = Literal["ALIASED", "TEMPLATE_PLACEHOLDER", "UNKNOWN", "EMPTY"]

KNOWLEDGE: tuple[str, ...] = ("seed", "learning", "solid")
WORK: tuple[str, ...] = ("planned", "active", "on-hold", "done")
SHARED: tuple[str, ...] = ("dropped",)
CANONICAL: frozenset[str] = frozenset(KNOWLEDGE + WORK + SHARED)

ALIASES: dict[str, str] = {
    "not_started": "planned",
    "not-started": "planned",
    "todo": "planned",
    "in_progress": "active",
    "in-progress": "active",
    "wip": "active",
    "on_hold": "on-hold",
    "paused": "on-hold",
    "completed": "done",
    "draft": "learning",
    "ready": "solid",
}


def normalize(
    raw: object, extra_aliases: Mapping[str, str] | None = None
) -> tuple[str | None, Issue | None]:
    """Map a raw frontmatter `status:` value to (canonical, issue).

    canonical is None when the value cannot be used; issue is None when the
    value was already canonical.
    """
    if raw is None:
        return None, "EMPTY"
    value = str(raw).strip().lower()
    if not value:
        return None, "EMPTY"
    if "|" in value:
        return None, "TEMPLATE_PLACEHOLDER"
    if value in CANONICAL:
        return value, None
    aliases = {**ALIASES, **{k.lower(): v for k, v in (extra_aliases or {}).items()}}
    target = aliases.get(value)
    if target in CANONICAL:
        return target, "ALIASED"
    return None, "UNKNOWN"


def axis_of(canonical: str) -> Axis:
    if canonical in KNOWLEDGE:
        return "knowledge"
    if canonical in WORK:
        return "work"
    if canonical in SHARED:
        return "both"
    raise ValueError(f"not a canonical status: {canonical!r}")
