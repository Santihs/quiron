"""Note index over a vault: frontmatter status/tags, open todos, linked
concepts. Feeds `quiron todos`, `quiron find`, and `quiron lint`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .config import load_config
from .schema import Knowledge
from .status import axis_of, normalize
from .vault import Vault, split_frontmatter

TODO_RE = re.compile(r"^\s*[-*] \[ \] (.+)$")
INLINE_TAG_RE = re.compile(r"(?<![\w/#])#([\w][\w/-]*)")


@dataclass
class Todo:
    path: str
    line: int
    text: str


@dataclass
class Note:
    path: str
    title: str
    status: str | None
    status_raw: str | None
    tags: list[str]
    body: str
    todos: list[Todo] = field(default_factory=list)
    concepts: list[str] = field(default_factory=list)
    open_doubts: int = 0
    understanding: set[str] = field(default_factory=set)
    due: int = 0

    @property
    def is_work(self) -> bool:
        return self.status is not None and axis_of(self.status) in ("work", "both")


def _tags(fm: dict | None, body: str) -> list[str]:
    raw = (fm or {}).get("tags") or []
    if isinstance(raw, str):
        raw = [t.strip() for t in re.split(r"[,\s]+", raw) if t.strip()]
    tags = {str(t).lstrip("#").lower() for t in raw if t}
    tags |= {t.lower() for t in INLINE_TAG_RE.findall(body)}
    return sorted(tags)


def index_notes(vault: Vault, knowledge: Knowledge | None = None) -> list[Note]:
    from datetime import datetime, timezone

    aliases = load_config(vault).status.aliases
    by_note: dict[str, list] = {}
    for c in (knowledge.concepts if knowledge else []):
        if c.notes_ref:
            by_note.setdefault(c.notes_ref, []).append(c)
    now = datetime.now(timezone.utc)
    out: list[Note] = []
    for p in vault.walk_markdown("."):
        rel = vault.relative(p)
        try:
            text = vault.read_text(p)
        except (OSError, UnicodeDecodeError):
            continue
        fm, body = split_frontmatter(text)
        raw = (fm or {}).get("status")
        canonical, _ = normalize(raw, aliases) if raw is not None else (None, None)
        title = str((fm or {}).get("title") or p.stem)
        note = Note(
            path=rel, title=title, status=canonical,
            status_raw=None if raw is None else str(raw),
            tags=_tags(fm, body), body=body,
        )
        offset = text.count("\n") - body.count("\n")
        for i, line in enumerate(body.splitlines(), start=1):
            m = TODO_RE.match(line)
            if m:
                note.todos.append(Todo(path=rel, line=i + offset, text=m.group(1).strip()))
        for c in by_note.get(rel, []):
            note.concepts.append(c.slug)
            note.open_doubts += sum(1 for d in c.doubts if d.status == "open")
            note.understanding.add(c.understanding)
            if c.srs is not None:
                due = c.srs.due if c.srs.due.tzinfo else c.srs.due.replace(tzinfo=timezone.utc)
                note.due += int(due <= now)
        out.append(note)
    return out
