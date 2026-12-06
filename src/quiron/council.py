"""Council gate (Karpathy llm-council pattern, batched).

Deterministic half: which decisions deserve a council (promote a note to
`solid`), and recording the verdict. The judging itself (several models
answer, review each other anonymously, a chairman decides) runs in the
`quiron-council` skill, because it needs LLM calls. It is expensive (~5-8x
a single answer), so it only runs on these candidates, once per batch.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Literal

from .errors import QuironError
from .history import append_events, make_event
from .notes import index_notes
from .review import load_knowledge, load_reviews
from .store import vault_lock
from .vault import Vault

MIN_STABILITY = 21.0
MIN_GOOD_REVIEWS = 3
FM_STATUS_RE = re.compile(r"(?m)^status:[ \t]*.*$")
FM_RE = re.compile(r"\A(﻿?---\r?\n)([\s\S]*?)(\r?\n---\r?\n)")


@dataclass
class Candidate:
    note: str
    status: str | None
    concepts: list[str]
    min_stability: float
    good_reviews: int

    def to_dict(self) -> dict:
        return asdict(self)


def candidates(vault: Vault) -> list[Candidate]:
    """Notes not yet `solid` whose every concept is well remembered, explained
    or applied, has >= 3 good reviews and no open doubts."""
    knowledge = load_knowledge(vault)
    good: dict[str, int] = {}
    for e in load_reviews(vault):
        if e.get("type") == "review" and int(e.get("rating", 0)) >= 3:
            good[e["subject"]] = good.get(e["subject"], 0) + 1
    by_slug = {c.slug: c for c in knowledge.concepts}
    out: list[Candidate] = []
    for n in index_notes(vault, knowledge):
        if not n.concepts or n.status in ("solid", "dropped") or n.is_work:
            continue
        cs = [by_slug[s] for s in n.concepts]
        if any(c.srs is None or (c.srs.stability or 0) < MIN_STABILITY for c in cs):
            continue
        if any(c.understanding not in ("explained", "applied") for c in cs):
            continue
        if any(d.status == "open" for c in cs for d in c.doubts):
            continue
        if any(good.get(c.slug, 0) < MIN_GOOD_REVIEWS for c in cs):
            continue
        out.append(Candidate(
            note=n.path, status=n.status, concepts=n.concepts,
            min_stability=round(min(c.srs.stability or 0 for c in cs if c.srs), 1),
            good_reviews=min(good.get(c.slug, 0) for c in cs),
        ))
    return out


def record(
    vault: Vault,
    note: str,
    verdict: Literal["promote", "hold"],
    reasons: str,
    members: list[str],
    operation_id: str | None = None,
) -> dict:
    """Log the council verdict; `promote` sets the note's status to `solid`."""
    if verdict not in ("promote", "hold"):
        raise QuironError("INVALID_VERDICT", "verdict must be promote or hold", exit_code=2)
    if not reasons.strip():
        raise QuironError("MISSING_REASONS", "reasons are required", exit_code=2)
    path = vault.resolve_relative(note, must_exist=True, expected="file")
    op = operation_id or f"council:{note}:{verdict}"
    event = make_event("council_verdict", op, note, verdict=verdict,
                       reasons=reasons.strip(), members=members)
    changed = False
    with vault_lock(vault):
        if verdict == "promote":
            text = vault.read_text(path)
            m = FM_RE.match(text)
            if m:
                body = m.group(2)
                if FM_STATUS_RE.search(body):
                    body = FM_STATUS_RE.sub("status: solid", body, count=1)
                else:
                    body = body + "\nstatus: solid"
                new = m.group(1) + body + m.group(3) + text[m.end():]
            else:
                new = "---\nstatus: solid\n---\n" + text
            if new != text:
                vault.write_text(path, new)
                changed = True
        written = append_events(vault, [event])
    return {"note": vault.relative(path), "verdict": verdict, "status_changed": changed,
            "logged": bool(written)}
