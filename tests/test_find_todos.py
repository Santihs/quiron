import json

import pytest

from quiron import lint
from quiron.cli import main
from quiron.errors import QuironError
from quiron.find import find
from quiron.notes import index_notes
from quiron.schema import Concept, Doubt, Knowledge
from quiron.vault import Vault


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setenv("QUIRON_HOME", str(tmp_path / "home"))
    root = tmp_path / "v"
    _write(root, "02-Topics/rl.md", "---\nstatus: solid\ntags: [rl, ml]\n---\n# Q-learning\nBellman #math\n- [ ] derive update\n")
    _write(root, "02-Topics/attn.md", "---\nstatus: draft\ntags: ml/transformers\n---\nSelf attention\n")
    _write(root, "05-Projects/p.md", "---\nstatus: done\n---\n- [ ] ship\n- [x] done\n")
    _write(root, "notes.md", "plain #todo\n* [ ] loose\n")
    k = Knowledge(concepts=[
        Concept(slug="q", title="Q learning update", unit="u", notes_ref="02-Topics/rl.md",
                doubts=[Doubt(question="why max?", raised_at="2026-01-01", status="open")]),  # type: ignore[arg-type]
        Concept(slug="q2", title="Q learning update rule", unit="u", notes_ref="02-Topics/attn.md"),
    ])
    _write(root, "00-Meta/knowledge.json", k.model_dump_json())
    return Vault(root=root)


def _paths(notes):
    return sorted(n.path for n in notes)


def test_index(vault):
    notes = {n.path: n for n in index_notes(vault)}
    rl = notes["02-Topics/rl.md"]
    assert rl.status == "solid" and rl.tags == ["math", "ml", "rl"]
    assert [(t.line, t.text) for t in rl.todos] == [(7, "derive update")]
    assert notes["02-Topics/attn.md"].status == "learning"  # alias
    assert [t.text for t in notes["notes.md"].todos] == ["loose"]


def test_find_filters(vault):
    from quiron.review import load_knowledge

    notes = index_notes(vault, load_knowledge(vault))
    assert _paths(find(notes, "status:solid")) == ["02-Topics/rl.md"]
    assert _paths(find(notes, "status:draft")) == ["02-Topics/attn.md"]
    assert _paths(find(notes, "tag:ml")) == ["02-Topics/attn.md", "02-Topics/rl.md"]
    assert _paths(find(notes, "tag:ml -tag:rl")) == ["02-Topics/attn.md"]
    assert _paths(find(notes, "doubts:>0")) == ["02-Topics/rl.md"]
    assert _paths(find(notes, "todos:>=1 path:05")) == ["05-Projects/p.md"]
    assert _paths(find(notes, "bellman")) == ["02-Topics/rl.md"]
    assert _paths(find(notes, '"self attention"')) == ["02-Topics/attn.md"]
    with pytest.raises(QuironError):
        find(notes, "color:red")
    with pytest.raises(QuironError):
        find(notes, "doubts:lots")


def test_lint_candidates(vault):
    from quiron.review import load_knowledge

    k = load_knowledge(vault)
    kinds = sorted(f.kind for f in lint.run(index_notes(vault, k), k))
    assert kinds == ["done_with_open_todos", "duplicate_concepts", "solid_with_open_doubts"]


def test_cli_todos_find_overview(vault, capsys):
    root = str(vault.root)
    assert main(["todos", "--vault", root, "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert sorted(r["text"] for r in rows) == ["derive update", "loose", "ship"]
    assert main(["todos", "--vault", root, "ship", "--json"]) == 0
    assert [r["text"] for r in json.loads(capsys.readouterr().out)] == ["ship"]
    assert main(["find", "--vault", root, "tag:rl", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["doubts"] == 1
    assert main(["vaults", "add", root]) == 0
    capsys.readouterr()
    assert main(["overview", "--all", "--json"]) == 0
    row = json.loads(capsys.readouterr().out)[0]
    assert row["vault"] == "v" and row["todos"] == 3 and row["open_doubts"] == 1
    assert main(["lint", "--all", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 3
