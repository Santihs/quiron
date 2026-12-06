"""Plain-dict API over Quiron, shared by the MCP server (and usable by voice
or other clients). Every function takes a vault *name or path*; functions
that make sense across vaults accept `vault=None` for every registered one.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any

from . import lint as lint_mod
from . import review as review_mod
from .capture import scan_and_merge
from .errors import QuironError
from .find import find as find_notes
from .notes import index_notes
from .progress import read_progress
from .registry import load_registry, resolve_targets
from .schema import Doubt, Knowledge, load_knowledge_json
from .store import vault_lock
from .vault import Vault

CAPTURE_KINDS = ("duda", "concepto", "aplicado")


def _load(v: Vault) -> Knowledge | None:
    p = v.path("00-Meta", "knowledge.json")
    return load_knowledge_json(v.read_text(p)) if p.is_file() else None


def _targets(vault: str | None) -> list[tuple[str, Vault]]:
    entries = resolve_targets(vault, all_vaults=vault is None)
    return [(e.name, Vault(root=e.path.resolve())) for e in entries]


def _one(vault: str) -> tuple[str, Vault]:
    if not vault:
        raise QuironError("USAGE", "vault is required", exit_code=2)
    return _targets(vault)[0]


def list_vaults() -> list[dict]:
    return [{"name": e.name, "path": str(e.path), "kind": e.kind} for e in load_registry()]


def overview(vault: str | None = None) -> list[dict]:
    rows = []
    for name, v in _targets(vault):
        k = _load(v)
        core, _ = read_progress(v)
        st = review_mod.stats(v, knowledge=k) if k and k.concepts else None
        notes = index_notes(v, k)
        rows.append({
            "vault": name,
            "next_up": core.next_up if core else None,
            "due": st.due_now if st else 0,
            "new": st.new if st else 0,
            "open_doubts": sum(1 for c in (k.concepts if k else []) for d in c.doubts if d.status == "open"),
            "todos": sum(len(n.todos) for n in notes),
        })
    return rows


def find(query: str, vault: str | None = None, limit: int = 50) -> list[dict]:
    rows = []
    for name, v in _targets(vault):
        for n in find_notes(index_notes(v, _load(v)), query):
            rows.append({"vault": name, "path": n.path, "title": n.title, "status": n.status,
                         "tags": n.tags, "todos": len(n.todos), "doubts": n.open_doubts, "due": n.due})
    return rows[:limit]


def todos(vault: str | None = None, query: str | None = None) -> list[dict]:
    rows = []
    for name, v in _targets(vault):
        for n in index_notes(v, _load(v)):
            for t in n.todos:
                rows.append({"vault": name, "path": t.path, "line": t.line, "text": t.text})
    if query:
        q = query.lower()
        rows = [r for r in rows if q in r["text"].lower() or q in r["path"].lower()]
    return rows


def read_note(vault: str, path: str, max_chars: int = 20000) -> dict:
    _, v = _one(vault)
    p = v.resolve_relative(path, must_exist=True, expected="file")
    if p.suffix.lower() != ".md":
        raise QuironError("INVALID_PATH", "only markdown notes can be read", exit_code=4)
    text = v.read_text(p)
    return {"path": v.relative(p), "text": text[:max_chars], "truncated": len(text) > max_chars}


def get_concept(vault: str, slug: str) -> dict:
    _, v = _one(vault)
    k = _load(v)
    c = next((c for c in (k.concepts if k else []) if c.slug == slug), None)
    if c is None:
        raise QuironError("UNKNOWN_CONCEPT", f"no concept {slug!r}", exit_code=4)
    data = c.model_dump(mode="json")
    data["understanding"] = c.understanding
    return data


def search_concepts(vault: str, text: str, limit: int = 20) -> list[dict]:
    _, v = _one(vault)
    k = _load(v)
    t = text.lower()
    hits = [c for c in (k.concepts if k else []) if t in c.title.lower() or t in c.slug]
    return [{"slug": c.slug, "title": c.title, "understanding": c.understanding,
             "notes_ref": c.notes_ref, "due": c.srs.due.isoformat() if c.srs else None} for c in hits[:limit]]


def add_doubt(vault: str, slug: str, question: str) -> dict:
    _, v = _one(vault)
    if not question.strip():
        raise QuironError("MISSING_QUESTION", "question is required", exit_code=2)
    with vault_lock(v):
        k = _load(v)
        c = next((c for c in (k.concepts if k else []) if c.slug == slug), None)
        if k is None or c is None:
            raise QuironError("UNKNOWN_CONCEPT", f"no concept {slug!r}", exit_code=4)
        q = question.strip()
        if any(d.question == q and d.status == "open" for d in c.doubts):
            return {"slug": slug, "added": False}
        c.doubts.append(Doubt(question=q, raised_at=date.today(), status="open"))
        review_mod.save_knowledge(v, k)
    return {"slug": slug, "added": True}


def capture(vault: str, text: str, kind: str = "duda") -> dict:
    """Append an Obsidian callout to today's daily log and scan it into the inbox."""
    if kind not in CAPTURE_KINDS:
        raise QuironError("INVALID_KIND", f"kind must be one of {CAPTURE_KINDS}", exit_code=2)
    if not text.strip():
        raise QuironError("EMPTY_CAPTURE", "text is required", exit_code=2)
    _, v = _one(vault)
    rel = f"03-Daily-Logs/{date.today().isoformat()}.md"
    lines = [ln.strip() for ln in text.strip().splitlines()]
    block = f"> [!{kind}] {lines[0]}\n" + "".join(f"> {ln}\n" for ln in lines[1:])
    with vault_lock(v):
        p = v.path(rel)
        previous = v.read_text(p) if p.is_file() else f"# {date.today().isoformat()}\n"
        sep = "" if previous.endswith("\n\n") else ("\n" if previous.endswith("\n") else "\n\n")
        v.write_text(p, previous + sep + block)
        _, added = scan_and_merge(v)
    return {"daily_log": rel, "kind": kind, "inbox_added": added}


def review_next(vault: str | None = None, n: int = 5, voice: bool = False) -> list[dict]:
    buckets = []
    for name, v in _targets(vault):
        k = _load(v)
        if k is None:
            continue
        buckets.append([{"vault": name, **asdict(i)}
                        for i in review_mod.next_items(v, n=n, voice=voice, knowledge=k)])
    merged: list[dict] = []
    while any(buckets) and len(merged) < n:
        for b in buckets:
            if b and len(merged) < n:
                merged.append(b.pop(0))
    return merged


def grade(vault: str, slug: str, rating: int, mode: str, question: str,
          answer: str = "", grader: str = "llm", operation_id: str | None = None) -> dict:
    _, v = _one(vault)
    return asdict(review_mod.grade(v, slug, rating, mode, question, answer=answer,
                                   grader=grader, operation_id=operation_id))


def review_stats(vault: str) -> dict:
    _, v = _one(vault)
    return review_mod.stats(v).to_dict()


def lint(vault: str | None = None) -> list[dict]:
    rows = []
    for name, v in _targets(vault):
        k = _load(v)
        rows += [{"vault": name, **f.to_dict()} for f in lint_mod.run(index_notes(v, k), k)]
    return rows


def vault_path(vault: str) -> Path:
    return _one(vault)[1].root


def call(fn, *args: Any, **kwargs: Any) -> Any:
    """Run a service function, turning QuironError into a dict for tool clients."""
    try:
        return fn(*args, **kwargs)
    except QuironError as exc:
        return {"error": exc.as_dict()}
