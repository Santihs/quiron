"""FSRS adapter. The only module that imports `fsrs`; the rest of Quiron sees
`schema.SrsState` and plain ints.

Concept reviews happen in daily sessions (LLM / voice), so minute-level
learning steps are disabled: a new or failed concept is scheduled in days.
Fuzzing is off so replaying the log (`rebuild`) reproduces the cached state
exactly.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fsrs import Card, Rating, Scheduler, State

from .schema import SrsState

RATINGS = {1: "again", 2: "hard", 3: "good", 4: "easy"}


@dataclass(frozen=True)
class SrsParams:
    desired_retention: float = 0.9
    maximum_interval: int = 365
    parameters: tuple[float, ...] | None = None


def _utc(at: datetime | None) -> datetime:
    if at is None:
        return datetime.now(timezone.utc)
    if at.tzinfo is None:
        return at.replace(tzinfo=timezone.utc)
    return at.astimezone(timezone.utc)


def scheduler(params: SrsParams | None = None) -> Scheduler:
    p = params or SrsParams()
    kwargs: dict[str, Any] = dict(
        desired_retention=p.desired_retention,
        learning_steps=(),
        relearning_steps=(),
        maximum_interval=p.maximum_interval,
        enable_fuzzing=False,
    )
    if p.parameters:
        kwargs["parameters"] = p.parameters
    return Scheduler(**kwargs)


def _to_card(state: SrsState | None) -> Card:
    if state is None:
        return Card(card_id=0)
    return Card(
        card_id=0,
        state=State(state.state),
        step=state.step,
        stability=state.stability,
        difficulty=state.difficulty,
        due=_utc(state.due),
        last_review=_utc(state.last_review) if state.last_review else None,
    )


def _from_card(card: Card) -> SrsState:
    return SrsState(
        state=int(card.state),  # type: ignore[arg-type]
        step=card.step,
        stability=card.stability,
        difficulty=card.difficulty,
        due=card.due,
        last_review=card.last_review,
    )


def review(
    state: SrsState | None,
    rating: int,
    at: datetime | None = None,
    params: SrsParams | None = None,
) -> SrsState:
    if rating not in RATINGS:
        raise ValueError(f"rating must be 1-4, got {rating}")
    card, _ = scheduler(params).review_card(_to_card(state), Rating(rating), _utc(at))
    return _from_card(card)


def retrievability(
    state: SrsState | None, at: datetime | None = None, params: SrsParams | None = None
) -> float:
    if state is None:
        return 0.0
    return float(scheduler(params).get_card_retrievability(_to_card(state), _utc(at)))


def initial_state(
    stability_days: float,
    difficulty: float,
    last_review: datetime,
    due: datetime | None = None,
) -> SrsState:
    """A Review-state memory seeded from older history (import)."""
    return SrsState(
        state=int(State.Review),  # type: ignore[arg-type]
        step=None,
        stability=max(0.1, float(stability_days)),
        difficulty=min(10.0, max(1.0, float(difficulty))),
        due=_utc(due) if due else _utc(last_review),
        last_review=_utc(last_review),
    )


def rebuild(events: Iterable[Mapping[str, Any]], params: SrsParams | None = None) -> SrsState | None:
    """Replay one concept's review events (sorted by `at`).

    `type == "srs_import"` events carry a state snapshot and reset the
    replay; `type == "review"` events apply their rating.
    """
    state: SrsState | None = None
    for event in sorted(events, key=lambda e: e["at"]):
        if event.get("type") == "srs_import":
            state = SrsState.model_validate(event["state"])
        elif event.get("type") == "review":
            state = review(state, int(event["rating"]), datetime.fromisoformat(event["at"]), params)
    return state
