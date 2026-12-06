"""The 'understand vs recall' contradiction (v7 question #2).

You can recall a concept reliably (FSRS stability >= 21 days in Quiron's own
recall log) and still sit at understanding:encountered (never explained or
applied it). Only the cross-check between scheduling and evidence can see it.

Informational, always yellow, never a verdict on the card. Previously read
Anki's factor/interval over AnkiConnect; now reads `Concept.srs`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .schema import Concept, Knowledge

STABILITY_THRESHOLD = 21.0  # days


@dataclass(frozen=True)
class Contradiction:
    concept: Concept
    stability_days: float


def cross_check(knowledge: Knowledge) -> list[Contradiction]:
    out: list[Contradiction] = []
    for c in knowledge.concepts:
        if c.srs is None or c.understanding not in ("unseen", "encountered"):
            continue
        stability = c.srs.stability or 0.0
        if stability >= STABILITY_THRESHOLD:
            out.append(Contradiction(concept=c, stability_days=round(stability, 1)))
    return out
