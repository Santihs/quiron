"""004: import `<!-- srs -->` SM-2 history into FSRS, then strip the comments.

Writes `srs_import` snapshot events to 00-Meta/reviews.jsonl and the
matching `Concept.srs` cache. Files holding unmapped history keep their comments so nothing is lost;
re-seed card_refs and re-run `quiron srs import` to finish them. Idempotent: concepts
already scheduled are left alone and re-runs find no comments.
"""

from __future__ import annotations

import json

from ..schema import load_knowledge_json
from ..srs_import import import_events, plan_import, strip_comments
from . import Workspace

KNOWLEDGE = "00-Meta/knowledge.json"
REVIEWS = "00-Meta/reviews.jsonl"


def run(ws: Workspace) -> list[str]:
    raw = ws.read(KNOWLEDGE)
    if raw is None:
        return ["no knowledge.json; nothing to import"]
    knowledge = load_knowledge_json(raw)
    plan = plan_import(ws.vault, knowledge, read=ws.read)
    if not plan.files_with_comments:
        return ["no <!-- srs --> comments"]
    notes = [
        f"{plan.entries} srs comments, {plan.seen} with history, "
        f"{len(plan.mapped)} concepts scheduled, {len(plan.unmapped)} unmapped"
    ]
    by_slug = {c.slug: c for c in knowledge.concepts}
    fresh = {s: st for s, st in plan.mapped.items() if by_slug[s].srs is None}
    for slug, state in fresh.items():
        by_slug[slug].srs = state
    plan.mapped = fresh
    events = import_events(plan)
    if events:
        existing = ws.read(REVIEWS) or ""
        known = {json.loads(l)["event_id"] for l in existing.splitlines() if l.strip()}
        new = [e for e in events if e["event_id"] not in known]
        if new:
            body = "\n".join(json.dumps(e, ensure_ascii=False, sort_keys=True) for e in new) + "\n"
            if existing and not existing.endswith("\n"):
                existing += "\n"
            ws.write(REVIEWS, existing + body)
        ws.write(KNOWLEDGE, knowledge.model_dump_json(indent=2) + "\n")
    keep = {u.split(": ", 1)[0] for u in plan.unmapped}
    for rel in plan.files_with_comments:
        if rel in keep:
            notes.append(f"kept comments (unmapped history) in {rel}")
            continue
        ws.write(rel, strip_comments(ws.read(rel) or ""))
    notes += [f"unmapped: {u}" for u in plan.unmapped]
    return notes
