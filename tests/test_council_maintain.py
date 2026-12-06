import json
from datetime import date, datetime, timedelta, timezone

from quiron import council, maintain, review
from quiron.cli import main
from quiron.history import load_history
from quiron.schema import Concept, Evidence, Knowledge
from quiron.vault import Vault

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _vault(tmp_path):
    root = tmp_path / "v"
    _write(root, "02-Topics/a.md", "---\nstatus: learning\n---\n# A\n")
    _write(root, "02-Topics/b.md", "---\nstatus: learning\n---\n# B\n")
    k = Knowledge(concepts=[
        Concept(slug="a", title="A", unit="u", notes_ref="02-Topics/a.md", card_policy="needed",
                evidence=[Evidence(kind="explained", at=date(2026, 1, 1), ref="x")]),
        Concept(slug="b", title="B", unit="u", notes_ref="02-Topics/b.md", card_policy="needed"),
    ])
    _write(root, "00-Meta/knowledge.json", k.model_dump_json())
    v = Vault(root=root)
    at = T0
    for i in range(5):  # strong recall history for both
        for slug in ("a", "b"):
            review.grade(v, slug, 4, "recall", f"q{i}", operation_id=f"{slug}{i}", now=at)
        at = at + timedelta(days=60)
    return v


def test_candidates_need_explained_strong_and_no_doubts(tmp_path):
    v = _vault(tmp_path)
    assert [c.note for c in council.candidates(v)] == ["02-Topics/a.md"]  # b never explained


def test_record_promote_sets_solid_and_logs(tmp_path):
    v = _vault(tmp_path)
    out = council.record(v, "02-Topics/a.md", "promote", "all correct", ["haiku", "sonnet", "opus"])
    assert out["status_changed"] and out["logged"]
    assert "status: solid" in (v.root / "02-Topics/a.md").read_text()
    assert load_history(v)[-1]["type"] == "council_verdict"
    assert council.candidates(v) == []
    hold = council.record(v, "02-Topics/b.md", "hold", "gap in proof", [])
    assert not hold["status_changed"]


def test_maintain_dry_run_and_apply(tmp_path, monkeypatch):
    monkeypatch.setenv("QUIRON_HOME", str(tmp_path / "home"))
    v = _vault(tmp_path)
    k = review.load_knowledge(v)
    for c in k.concepts:
        c.srs = None  # stale cache
    review.save_knowledge(v, k)
    dry = maintain.run("v", v)
    assert dry.actions == [] and dry.report_path is None
    assert any("upgrade" in t for t in dry.todo_for_human)
    done = maintain.run("v", v, apply=True, today=date(2026, 12, 6))
    assert any("rebuilt for 2" in a for a in done.actions)
    report = (v.root / "00-Meta/maintenance/2026-12-06.md").read_text(encoding="utf-8")
    assert "| due |" in report and "Needs you" in report


def test_cli_council_and_maintain(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("QUIRON_HOME", str(tmp_path / "home"))
    v = _vault(tmp_path)
    assert main(["council", "candidates", "--vault", str(v.root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["note"] == "02-Topics/a.md"
    assert main(["council", "record", "--vault", str(v.root), "--note", "02-Topics/a.md",
                 "--verdict", "promote", "--reasons", "ok", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["status_changed"]
    assert main(["maintain", "--vault", str(v.root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["vault"] == "v"
