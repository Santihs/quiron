"""003: persist knowledge.json at the current schema version."""

from __future__ import annotations

import json

from ..schema import CURRENT_SCHEMA_VERSION, load_knowledge_json
from . import Workspace

KNOWLEDGE_PATH = "00-Meta/knowledge.json"


def run(ws: Workspace) -> list[str]:
    raw = ws.read(KNOWLEDGE_PATH)
    if raw is None:
        return ["no knowledge.json (run `quiron seed`)"]
    version = json.loads(raw).get("schema_version", 1)
    if version == CURRENT_SCHEMA_VERSION:
        return [f"already v{version}"]
    knowledge = load_knowledge_json(raw)
    ws.write(KNOWLEDGE_PATH, knowledge.model_dump_json(indent=2) + "\n")
    return [f"v{version} -> v{CURRENT_SCHEMA_VERSION}"]
