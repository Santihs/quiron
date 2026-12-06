"""Import the homebrew SM-2 history (`<!-- srs: ease=.. interval=.. due=..
lapses=.. last_seen=.. -->` comments under Q/A blocks) into FSRS state.

Each commented question is matched to a concept through the quiz-bank card
with the most similar question (token Jaccard >= MATCH_THRESHOLD), then
card -> concept via `card_refs`. Concepts with several imported cards keep
the weakest memory (lowest stability). Unseen (`last_seen=none`) entries
carry no history and are skipped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import srs
from .cardmap import card_to_concept
from .cardtext import jaccard, normalize_tokens, split_qa
from .history import make_event
from .schema import Knowledge, SrsState
from .vault import Vault, split_frontmatter

SRS_RE = re.compile(r"<!--\s*srs:([^>]*)-->")
SRS_LINE_RE = re.compile(r"(?m)^[ \t]*<!--\s*srs:[^>]*-->[ \t]*\r?\n?")
Q_RE = re.compile(r"^\s*(?:##\s*)?(?:\*\*)?Q:(?:\*\*)?\s*(.+)$")
MATCH_THRESHOLD = 0.5


@dataclass
class SrsEntry:
    path: str
    question: str
    ease: float
    interval: float
    due: str | None
    lapses: int
    last_seen: str | None


@dataclass
class ImportPlan:
    entries: int = 0
    seen: int = 0
    mapped: dict[str, SrsState] = field(default_factory=dict)
    unmapped: list[str] = field(default_factory=list)
    files_with_comments: list[str] = field(default_factory=list)


def _fields(raw: str) -> dict[str, str]:
    return dict(kv.split("=", 1) for kv in raw.split() if "=" in kv)


def parse_entries(rel: str, text: str) -> list[SrsEntry]:
    lines = text.splitlines()
    out: list[SrsEntry] = []
    for i, line in enumerate(lines):
        m = SRS_RE.search(line)
        if not m:
            continue
        question = ""
        for j in range(i - 1, -1, -1):
            q = Q_RE.match(lines[j])
            if q:
                question = q.group(1).strip()
                break
            if lines[j].strip() == "---":
                break
        f = _fields(m.group(1))
        try:
            entry = SrsEntry(
                path=rel,
                question=question,
                ease=float(f.get("ease", 2.5)),
                interval=float(f.get("interval", 0)),
                due=None if f.get("due") in (None, "none") else f["due"],
                lapses=int(f.get("lapses", 0)),
                last_seen=None if f.get("last_seen") in (None, "none") else f["last_seen"],
            )
        except ValueError:
            continue
        out.append(entry)
    return out


def to_state(e: SrsEntry) -> SrsState | None:
    if not e.last_seen:
        return None
    difficulty = 5.0 + (2.5 - e.ease) * (4.0 / 1.2) + 0.5 * e.lapses
    last = datetime.fromisoformat(e.last_seen).replace(tzinfo=timezone.utc)
    due = datetime.fromisoformat(e.due).replace(tzinfo=timezone.utc) if e.due else None
    return srs.initial_state(max(1.0, e.interval), difficulty, last, due)


def _card_questions(vault: Vault, knowledge: Knowledge) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for path in card_to_concept(knowledge):
        p = vault.path(*path.split("/"))
        if not p.is_file():
            continue
        _, body = split_frontmatter(p.read_text(encoding="utf-8"))
        q, _ = split_qa(body)
        out[path] = normalize_tokens(q)
    return out


def plan_import(vault: Vault, knowledge: Knowledge, read=None) -> ImportPlan:
    """`read(rel) -> str | None` lets migrations read through their overlay."""
    read = read or (lambda rel: vault.path(rel).read_text(encoding="utf-8"))
    plan = ImportPlan()
    owner = card_to_concept(knowledge)
    cards = _card_questions(vault, knowledge)
    for p in vault.walk_markdown("04-Quiz-Bank"):
        rel = vault.relative(p)
        text = read(rel) or ""
        entries = parse_entries(rel, text)
        if not entries:
            continue
        plan.files_with_comments.append(rel)
        for e in entries:
            plan.entries += 1
            state = to_state(e)
            if state is None:
                continue
            plan.seen += 1
            tokens = normalize_tokens(e.question)
            best, score = None, 0.0
            for path, qt in cards.items():
                s = jaccard(tokens, qt)
                if s > score:
                    best, score = path, s
            if best is None or score < MATCH_THRESHOLD:
                plan.unmapped.append(f"{rel}: {e.question[:70]}")
                continue
            slug = owner[best]
            prev = plan.mapped.get(slug)
            if prev is None or (state.stability or 0) < (prev.stability or 0):
                plan.mapped[slug] = state
    return plan


def import_events(plan: ImportPlan) -> list[dict]:
    events = []
    for slug, state in sorted(plan.mapped.items()):
        ev = make_event(
            "srs_import", f"srs-import:{slug}", slug,
            grader="import", state=json.loads(state.model_dump_json()),
        )
        ev["at"] = (state.last_review or state.due).isoformat()
        events.append(ev)
    return events


def strip_comments(text: str) -> str:
    return SRS_LINE_RE.sub("", text)
