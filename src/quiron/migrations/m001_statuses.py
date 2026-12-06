"""001: rewrite note `status:` frontmatter to the canonical vocabulary.

Aliased values become canonical. A template placeholder like
`seed | learning | solid` becomes its first canonical option, with the
options kept as a YAML comment. Unknown values are reported, not touched.
"""

from __future__ import annotations

import re

from ..config import load_config
from ..status import normalize
from . import Workspace

FM_RE = re.compile(r"\A(﻿?---\r?\n)([\s\S]*?)(\r?\n---\r?\n)")
STATUS_RE = re.compile(r"(?m)^status:[ \t]*(.*?)[ \t]*(\r?)$")


def _unquote(value: str) -> str:
    v = value.split(" #", 1)[0].strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
        v = v[1:-1]
    return v


def run(ws: Workspace) -> list[str]:
    aliases = load_config(ws.vault).status.aliases
    notes: list[str] = []
    renamed = placeholders = 0
    for path in ws.vault.walk_markdown("."):
        rel = ws.vault.relative(path)
        text = ws.read(rel)
        if text is None:
            continue
        fm = FM_RE.match(text)
        if not fm:
            continue
        m = STATUS_RE.search(fm.group(2))
        if not m:
            continue
        raw = _unquote(m.group(1))
        canonical, issue = normalize(raw, aliases)
        if issue == "ALIASED" and canonical:
            new_line = f"status: {canonical}{m.group(2)}"
            renamed += 1
            notes.append(f"{rel}: {raw} -> {canonical}")
        elif issue == "TEMPLATE_PLACEHOLDER":
            first = None
            for option in raw.split("|"):
                first, _ = normalize(option.strip(), aliases)
                if first:
                    break
            if not first:
                notes.append(f"{rel}: placeholder {raw!r} has no canonical option (left)")
                continue
            new_line = f"status: {first}  # {raw}{m.group(2)}"
            placeholders += 1
            notes.append(f"{rel}: placeholder -> {first}")
        elif issue == "UNKNOWN":
            notes.append(f"{rel}: unknown status {raw!r} (left; add a quiron.toml alias)")
            continue
        else:
            continue
        body = fm.group(2)[: m.start()] + new_line + fm.group(2)[m.end():]
        ws.write(rel, fm.group(1) + body + fm.group(3) + text[fm.end():])
    notes.insert(0, f"{renamed} renamed, {placeholders} placeholders fixed")
    return notes
