"""002: rewrite 00-Meta/progress.json into the common core (+extra)."""

from __future__ import annotations

import json

from ..progress import PROGRESS_PATH, detect_shape, to_core
from . import Workspace


def run(ws: Workspace) -> list[str]:
    raw = ws.read(PROGRESS_PATH)
    if raw is None:
        core_text = json.dumps(
            {"goal": None, "next_up": None, "streak": 0, "hours": 0,
             "last_session": None, "extra": {}},
            indent=2,
        )
        ws.write(PROGRESS_PATH, core_text + "\n")
        return ["created empty core progress.json"]
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return ["progress.json is not valid JSON (left)"]
    shape = detect_shape(data)
    if shape == "core":
        return ["already core"]
    if shape == "unknown":
        data = {"extra": data if isinstance(data, dict) else {"raw": data}}
        shape = "core"
    core = to_core(data, shape)
    ws.write(
        PROGRESS_PATH,
        json.dumps(core.model_dump(), ensure_ascii=False, indent=2) + "\n",
    )
    notes = [f"{shape} -> core (legacy fields kept under extra)"]
    for rel in _prompts_reading_progress(ws):
        notes.append(f"review prompt that reads/writes progress.json: {rel}")
    return notes


def _prompts_reading_progress(ws: Workspace) -> list[str]:
    out: list[str] = []
    candidates = [ws.vault.path("CLAUDE.md"), ws.vault.path("AGENTS.md")]
    for sub in (".claude", ".opencode"):
        base = ws.vault.path(sub)
        if base.is_dir():
            candidates += sorted(base.rglob("*.md"))
    for p in candidates:
        if p.is_file() and "progress.json" in p.read_text(encoding="utf-8", errors="ignore"):
            out.append(ws.vault.relative(p))
    return out
