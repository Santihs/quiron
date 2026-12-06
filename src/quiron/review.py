"""Native recall: the review queue and grading over concepts (replaces Anki).

The unit is a concept. Existing quiz-bank cards are *seed material* the
LLM uses to write a fresh question; the user answers before seeing any of
it (guardrail), the LLM grades 1-4, and `grade` records the result.

Source of truth: `00-Meta/reviews.jsonl` (append-only). `Concept.srs` in
knowledge.json is a cache that `rebuild_all` recomputes from the log.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from . import srs
from .cardtext import split_qa
from .config import VaultConfig, load_config
from .errors import QuironError
from .history import append_events, load_history, make_event
from .schema import Concept, Doubt, Evidence, Knowledge, load_knowledge_json
from .store import vault_lock
from .vault import Vault, split_frontmatter

REVIEWS_PATH = ("00-Meta", "reviews.jsonl")
KNOWLEDGE_PATH = ("00-Meta", "knowledge.json")
MODES = ("recall", "why", "apply", "explain")
Mode = Literal["recall", "why", "apply", "explain", "voice"]
Grader = Literal["self", "llm", "council", "import"]
REF_LINE_RE = re.compile(r"(?m)^Ref:.*$")


# ---------- IO ----------

def load_knowledge(vault: Vault) -> Knowledge:
    p = vault.path(*KNOWLEDGE_PATH)
    if not p.is_file():
        raise QuironError("MISSING_KNOWLEDGE", "no 00-Meta/knowledge.json; run `quiron seed`")
    return load_knowledge_json(vault.read_text(p))


def save_knowledge(vault: Vault, knowledge: Knowledge) -> None:
    vault.write_text(vault.path(*KNOWLEDGE_PATH), knowledge.model_dump_json(indent=2) + "\n")


def load_reviews(vault: Vault) -> list[dict]:
    return load_history(vault, REVIEWS_PATH)


def params_of(cfg: VaultConfig) -> srs.SrsParams:
    return srs.SrsParams(
        desired_retention=cfg.srs.desired_retention,
        maximum_interval=cfg.srs.maximum_interval,
        parameters=tuple(cfg.srs.parameters) if cfg.srs.parameters else None,
    )


def _now(now: datetime | None) -> datetime:
    return now.astimezone(timezone.utc) if now else datetime.now(timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ---------- queue ----------

def eligible(concept: Concept) -> bool:
    if concept.card_policy == "declined":
        return False
    return (
        concept.card_policy == "needed"
        or bool(concept.card_refs)
        or concept.understanding != "unseen"
        or concept.srs is not None
    )


@dataclass
class QueueItem:
    slug: str
    title: str
    unit: str
    notes_ref: str | None
    kind: Literal["due", "new"]
    mode: str
    due: str | None
    retrievability: float | None
    understanding: str
    open_doubts: list[str] = field(default_factory=list)
    seed_cards: list[dict] = field(default_factory=list)


def _seed_cards(vault: Vault, concept: Concept, limit: int = 3) -> list[dict]:
    out: list[dict] = []
    for ref in concept.card_refs:
        if ref.quality == "retired":
            continue
        try:
            p = vault.path(*ref.path.split("/"))
            if not p.is_file():
                continue
            _, body = split_frontmatter(vault.read_text(p))
        except (OSError, QuironError):
            continue
        q, a = split_qa(body)
        out.append({"path": ref.path, "question": q, "answer": REF_LINE_RE.sub("", a).strip()})
        if len(out) >= limit:
            break
    return out


def _counts_today(reviews: list[dict], now: datetime) -> tuple[int, set[str]]:
    """(reviews done today, slugs first seen today)."""
    today = now.date().isoformat()
    first_seen: dict[str, str] = {}
    done = 0
    for e in sorted(reviews, key=lambda e: e["at"]):
        if e.get("type") != "review":
            continue
        first_seen.setdefault(e["subject"], e["at"][:10])
        if e["at"][:10] == today:
            done += 1
    return done, {s for s, d in first_seen.items() if d == today}


def _interleave(items: list[QueueItem]) -> list[QueueItem]:
    """Round-robin across topic notes so consecutive items differ in topic."""
    buckets: OrderedDict[str, list[QueueItem]] = OrderedDict()
    for it in items:
        buckets.setdefault(it.notes_ref or it.unit, []).append(it)
    out: list[QueueItem] = []
    while buckets:
        for key in list(buckets):
            out.append(buckets[key].pop(0))
            if not buckets[key]:
                del buckets[key]
    return out


def next_items(
    vault: Vault,
    n: int = 5,
    voice: bool = False,
    now: datetime | None = None,
    knowledge: Knowledge | None = None,
    reviews: list[dict] | None = None,
    config: VaultConfig | None = None,
) -> list[QueueItem]:
    cfg = config or load_config(vault)
    params = params_of(cfg)
    knowledge = knowledge or load_knowledge(vault)
    reviews = load_reviews(vault) if reviews is None else reviews
    at = _now(now)
    done_today, new_today = _counts_today(reviews, at)
    budget = max(0, cfg.srs.max_reviews_per_day - done_today)
    new_budget = max(0, cfg.srs.new_per_day - len(new_today))
    count_by_slug: dict[str, int] = {}
    for e in reviews:
        if e.get("type") == "review":
            count_by_slug[e["subject"]] = count_by_slug.get(e["subject"], 0) + 1

    due: list[tuple[float, QueueItem]] = []
    new: list[QueueItem] = []
    for c in knowledge.concepts:
        if not eligible(c):
            continue
        mode = "explain" if voice else MODES[count_by_slug.get(c.slug, 0) % len(MODES)]
        base: dict[str, Any] = dict(
            slug=c.slug, title=c.title, unit=c.unit, notes_ref=c.notes_ref, mode=mode,
            understanding=c.understanding,
            open_doubts=[d.question for d in c.doubts if d.status == "open"],
        )
        if c.srs is None:
            new.append(QueueItem(kind="new", due=None, retrievability=None, **base))
        elif _as_utc(c.srs.due) <= at:
            r = srs.retrievability(c.srs, at, params)
            due.append((r, QueueItem(kind="due", due=c.srs.due.isoformat(), retrievability=round(r, 3), **base)))
    due.sort(key=lambda t: t[0])  # most forgotten first
    picked = [it for _, it in due][: min(n, budget)]
    room = min(n - len(picked), new_budget, budget - len(picked))
    by_slug = {c.slug: c for c in knowledge.concepts}
    new.sort(key=lambda it: (not by_slug[it.slug].card_refs, it.unit))
    picked += _interleave(new)[: max(0, room)]
    picked = _interleave(picked)
    for it in picked:
        it.seed_cards = _seed_cards(vault, by_slug[it.slug])
    return picked


# ---------- grading ----------

@dataclass
class GradeResult:
    slug: str
    rating: int
    changed: bool
    due: str | None
    doubt_opened: bool = False
    evidence_added: str | None = None


def grade(
    vault: Vault,
    slug: str,
    rating: int,
    mode: str,
    question: str,
    answer: str = "",
    grader: str = "llm",
    operation_id: str | None = None,
    duration_ms: int | None = None,
    seed_card: str | None = None,
    note: str | None = None,
    now: datetime | None = None,
) -> GradeResult:
    if rating not in srs.RATINGS:
        raise QuironError("INVALID_RATING", "rating must be 1-4", exit_code=2)
    if mode not in (*MODES, "voice"):
        raise QuironError("INVALID_MODE", f"mode must be one of {MODES + ('voice',)}", exit_code=2)
    if not question.strip():
        raise QuironError("MISSING_QUESTION", "question is required (it is the evidence ref)", exit_code=2)
    at = _now(now)
    cfg = load_config(vault)
    with vault_lock(vault):
        knowledge = load_knowledge(vault)
        concept = next((c for c in knowledge.concepts if c.slug == slug), None)
        if concept is None:
            raise QuironError("UNKNOWN_CONCEPT", f"no concept {slug!r}", exit_code=4)
        reviews = load_reviews(vault)
        op = operation_id or f"review:{slug}:{at.isoformat()}"
        if any(e.get("operation_id") == op for e in reviews):
            return GradeResult(slug, rating, False, concept.srs.due.isoformat() if concept.srs else None)

        event = make_event(
            "review", op, slug,
            rating=rating, mode=mode, grader=grader, question=question.strip(),
            answer_excerpt=answer.strip()[:500], duration_ms=duration_ms,
            seed_card=seed_card, note=note,
        )
        event["at"] = at.isoformat()
        concept.srs = srs.review(concept.srs, rating, at, params_of(cfg))
        result = GradeResult(slug, rating, True, concept.srs.due.isoformat())

        ref = f"00-Meta/reviews.jsonl#{event['event_id']}"
        if rating == 1:
            q = f"[recall fail] {question.strip()}"
            if not any(d.question == q and d.status == "open" for d in concept.doubts):
                concept.doubts.append(
                    Doubt(question=q, raised_at=at.date(), status="open", operation_id=op)
                )
                result.doubt_opened = True
        kind = {"explain": "explained", "voice": "explained", "apply": "applied"}.get(mode)
        if rating >= 3 and kind:
            concept.evidence.append(
                Evidence(kind=kind, at=at.date(), ref=ref, scope=f"review ({mode})", operation_id=op)  # type: ignore[arg-type]
            )
            result.evidence_added = kind

        append_events(vault, [event], REVIEWS_PATH)
        save_knowledge(vault, knowledge)
    return result


# ---------- maintenance / stats ----------

def rebuild_all(vault: Vault, apply: bool = False) -> dict[str, int]:
    cfg = load_config(vault)
    params = params_of(cfg)
    with vault_lock(vault):
        knowledge = load_knowledge(vault)
        by_slug: dict[str, list[dict]] = {}
        for e in load_reviews(vault):
            by_slug.setdefault(e["subject"], []).append(e)
        changed = unknown = 0
        slugs = {c.slug for c in knowledge.concepts}
        unknown = len(set(by_slug) - slugs)
        for c in knowledge.concepts:
            state = srs.rebuild(by_slug.get(c.slug, []), params)
            if state != c.srs:
                changed += 1
                c.srs = state
        if apply and changed:
            save_knowledge(vault, knowledge)
    return {"changed": changed, "unknown_slugs": unknown}


@dataclass
class Stats:
    eligible: int
    scheduled: int
    due_now: int
    new: int
    reviews_total: int
    reviews_today: int
    avg_retrievability: float | None
    lapses_by_slug: dict[str, int]

    def to_dict(self) -> dict:
        return asdict(self)


def lapses_by_slug(reviews: list[dict]) -> dict[str, int]:
    out: dict[str, int] = {}
    for e in reviews:
        if e.get("type") == "review" and int(e.get("rating", 0)) == 1:
            out[e["subject"]] = out.get(e["subject"], 0) + 1
    return out


def stats(vault: Vault, now: datetime | None = None, knowledge: Knowledge | None = None) -> Stats:
    cfg = load_config(vault)
    params = params_of(cfg)
    knowledge = knowledge or load_knowledge(vault)
    reviews = load_reviews(vault)
    at = _now(now)
    elig = [c for c in knowledge.concepts if eligible(c)]
    sched = [c for c in elig if c.srs is not None]
    rs = [srs.retrievability(c.srs, at, params) for c in sched]
    done_today, _ = _counts_today(reviews, at)
    return Stats(
        eligible=len(elig),
        scheduled=len(sched),
        due_now=sum(1 for c in sched if c.srs and _as_utc(c.srs.due) <= at),
        new=len(elig) - len(sched),
        reviews_total=sum(1 for e in reviews if e.get("type") == "review"),
        reviews_today=done_today,
        avg_retrievability=round(sum(rs) / len(rs), 3) if rs else None,
        lapses_by_slug=lapses_by_slug(reviews),
    )

