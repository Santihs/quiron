import json

from quiron.cli import main
from quiron.standard import check
from quiron.vault import Vault


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _make_vault(tmp_path):
    root = tmp_path / "v"
    _write(root, "02-Topics/a.md", "---\nstatus: learning\n---\n- [ ] read ch 6\n- [x] done\n")
    _write(root, "02-Topics/b.md", "---\nstatus: draft\n---\nbody\n")
    _write(root, "02-Topics/c.md", "---\nstatus: seed | learning | solid\n---\n")
    _write(root, "05-Projects/p.md", "---\nstatus: banana\n---\n* [ ] one\n- [ ] two\n")
    _write(root, ".obsidian/x.md", "---\nstatus: draft\n---\n- [ ] hidden\n")
    _write(root, "00-Meta/knowledge.json", json.dumps({"schema_version": 1, "concepts": []}))
    _write(root, "00-Meta/progress.json", json.dumps({"goal": "g", "next_up": "n"}))
    _write(root, ".claude/commands/quiz-me.md", "x")
    _write(root, ".claude/commands/weather.md", "x")
    _write(root, "quiron.toml", '[commands]\nenabled = ["quiz-me", "talk"]\n')
    return root


def test_check_reports_drift(tmp_path):
    root = _make_vault(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    report = check(Vault(root=root))

    assert report.config_present is True
    assert report.status_counts == {
        "learning": 2,
        "<template_placeholder>": 1,
        "<unknown>": 1,
    }
    issues = {f.path: (f.issue, f.canonical) for f in report.status_findings}
    assert issues == {
        "02-Topics/b.md": ("ALIASED", "learning"),
        "02-Topics/c.md": ("TEMPLATE_PLACEHOLDER", None),
        "05-Projects/p.md": ("UNKNOWN", None),
    }
    assert report.todos == {"02-Topics/a.md": 1, "05-Projects/p.md": 2}
    assert report.knowledge_schema == 1 and report.knowledge_needs_upgrade
    assert report.progress_shape == "flat"
    assert report.progress_core is not None and report.progress_core["goal"] == "g"
    assert report.commands_missing == {".claude/commands": ["talk"]}
    assert report.commands_extra == {".claude/commands": ["weather"]}
    assert report.clean is False
    # read-only
    after = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert before == after


def test_clean_vault(tmp_path):
    root = tmp_path / "v"
    _write(root, "02-Topics/a.md", "---\nstatus: solid\n---\n")
    _write(root, "00-Meta/knowledge.json", json.dumps({"schema_version": 3, "concepts": []}))
    _write(root, "00-Meta/progress.json", json.dumps({"goal": "g", "extra": {}}))
    report = check(Vault(root=root))
    assert report.clean is True


def test_cli_json(tmp_path, capsys):
    root = _make_vault(tmp_path)
    assert main(["standard-check", "--vault", str(root), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["todo_total"] == 3
    assert data["clean"] is False
    assert data["progress_shape"] == "flat"


def test_cli_text(tmp_path, capsys):
    root = _make_vault(tmp_path)
    assert main(["standard-check", "--vault", str(root)]) == 0
    out = capsys.readouterr().out
    assert "[ALIASED] 02-Topics/b.md: 'draft' -> learning" in out
    assert "needs upgrade" in out
