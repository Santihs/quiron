import asyncio
import json
from datetime import date

import pytest

from quiron import service
from quiron.registry import add_vault
from quiron.schema import CardRef, Concept, Knowledge


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("QUIRON_HOME", str(tmp_path / "home"))
    root = tmp_path / "lab"
    _write(root, "04-Quiz-Bank/k/a.md", "---\nnoteId: 1\n---\nQue es entropia?\n\n---\n\nMedida de incertidumbre.\n")
    _write(root, "02-Topics/info.md", "---\nstatus: learning\ntags: [info]\n---\n# Entropia\n- [ ] repasar\n")
    k = Knowledge(concepts=[Concept(slug="h", title="Entropia", unit="u", notes_ref="02-Topics/info.md",
                                    card_refs=[CardRef(path="04-Quiz-Bank/k/a.md")])])
    _write(root, "00-Meta/knowledge.json", k.model_dump_json())
    add_vault(root, kind="course")
    return root


def test_service_end_to_end(vault):
    assert service.list_vaults()[0]["name"] == "lab"
    assert service.overview()[0]["new"] == 1
    assert service.find("tag:info")[0]["path"] == "02-Topics/info.md"
    assert service.todos(query="repasar")[0]["line"] == 6
    assert service.read_note("lab", "02-Topics/info.md")["text"].startswith("---")
    assert service.search_concepts("lab", "entro")[0]["slug"] == "h"
    item = service.review_next()[0]
    assert item["vault"] == "lab" and item["seed_cards"][0]["answer"] == "Medida de incertidumbre."
    g = service.grade("lab", "h", 1, "recall", "Define entropia", operation_id="x")
    assert g["doubt_opened"]
    assert service.review_stats("lab")["reviews_total"] == 1
    assert service.add_doubt("lab", "h", "y en bits?") == {"slug": "h", "added": True}
    assert service.add_doubt("lab", "h", "y en bits?")["added"] is False
    c = service.get_concept("lab", "h")
    assert c["srs"] is not None and len(c["doubts"]) == 2


def test_capture_writes_daily_log_and_inbox(vault):
    r = service.capture("lab", "por que log2?\nen bits", kind="duda")
    log = (vault / r["daily_log"]).read_text(encoding="utf-8")
    assert f"# {date.today().isoformat()}" in log and "> [!duda] por que log2?\n> en bits\n" in log
    assert r["inbox_added"] == 1
    inbox = (vault / "00-Meta/inbox.jsonl").read_text(encoding="utf-8")
    assert "por que log2?" in inbox


def test_errors_become_dicts(vault):
    out = service.call(service.get_concept, "lab", "nope")
    assert out["error"]["code"] == "UNKNOWN_CONCEPT"
    assert service.call(service.read_note, "lab", "../x.md")["error"]["code"] == "UNSAFE_PATH"
    assert service.call(service.capture, "lab", "x", kind="bad")["error"]["code"] == "INVALID_KIND"


def test_mcp_tool_call(vault):
    from quiron.mcp_server import server

    async def run():
        tools = {t.name for t in await server.list_tools()}
        assert {"review_next", "grade", "capture", "find", "todos"} <= tools
        return await server.call_tool("overview", {"vault": "lab"})

    result = asyncio.run(run())
    text = json.dumps(result, default=str)
    assert "lab" in text
