"""Deterministic pre-filter for the LLM-Wiki style semantic lint.

Finds *candidates* only; the `quiron-lint` skill has an LLM read them and
decide (contradiction? duplicate? stale claim?), then records findings as
doubts via the inbox. Cheap checks here keep the LLM pass small.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from .cardtext import jaccard, normalize_tokens
from .notes import Note
from .schema import Knowledge

DUP_THRESHOLD = 0.6


@dataclass
class LintFinding:
    kind: str  # duplicate_concepts | solid_with_open_doubts | done_with_open_todos | orphan_note | strong_unexplained
    subject: str
    detail: str
    paths: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def run(notes: list[Note], knowledge: Knowledge | None) -> list[LintFinding]:
    out: list[LintFinding] = []
    concepts = knowledge.concepts if knowledge else []
    toks = [(c, normalize_tokens(c.title)) for c in concepts]
    for i, (a, ta) in enumerate(toks):
        if len(ta) < 2:
            continue
        for b, tb in toks[i + 1:]:
            if a.notes_ref == b.notes_ref or len(tb) < 2:
                continue
            if jaccard(ta, tb) >= DUP_THRESHOLD:
                out.append(LintFinding(
                    "duplicate_concepts", f"{a.slug} ~ {b.slug}",
                    f"similar titles in different notes: {a.title!r} / {b.title!r}",
                    [p for p in (a.notes_ref, b.notes_ref) if p],
                ))
    for n in notes:
        if n.status == "solid" and n.open_doubts:
            out.append(LintFinding("solid_with_open_doubts", n.path,
                                   f"status solid but {n.open_doubts} open doubts", [n.path]))
        if n.status in ("done", "dropped") and n.todos:
            out.append(LintFinding("done_with_open_todos", n.path,
                                   f"status {n.status} but {len(n.todos)} open todos", [n.path]))
        if n.path.startswith("02-Topics/") and not n.concepts and knowledge and knowledge.concepts:
            out.append(LintFinding("orphan_note", n.path, "topic note with no concept in knowledge.json", [n.path]))
    from .recall import cross_check

    for c in cross_check(knowledge) if knowledge else []:
        out.append(LintFinding(
            "strong_unexplained", c.concept.slug,
            f"stability {c.stability_days}d but never explained/applied",
            [c.concept.notes_ref] if c.concept.notes_ref else [],
        ))
    return out
