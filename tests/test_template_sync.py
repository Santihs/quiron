import json

import pytest

from quiron import template_sync as ts
from quiron.cli import main
from quiron.config import load_config
from quiron.migrate import run_migrate
from quiron.vault import Vault

SKILL = ".claude/skills/quiron-inbox/SKILL.md"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    run_migrate(root, {"voice_lang": "es", "vault_kind": "course"}, dry_run=False, templates_only=True)
    return Vault(root=root)


def _actions(v, **kw):
    return {a.path: a.action for a in ts.plan(v, **kw).actions}


def _bump_template(monkeypatch, path, extra):
    """Simulate a new quiron release changing one rendered file."""
    real = ts.render

    def fake(answers, dest):
        out = real(answers, dest)
        out[path] = out[path] + extra
        return out

    monkeypatch.setattr(ts, "render", fake)


def test_answers_saved_and_reused(vault):
    cfg = load_config(vault)
    assert cfg.templates.voice_lang == "es" and cfg.templates.vault_kind == "course"
    assert "--es" in (vault.root / ".claude/commands/talk.md").read_text(encoding="utf-8")
    # a later sync with no overrides renders the same -> nothing to do
    assert ts.plan(vault).changes() == []


def test_untouched_file_updates_when_template_changes(vault, monkeypatch):
    _bump_template(monkeypatch, SKILL, "\nnew line\n")
    assert _actions(vault)[SKILL] == "update"
    ts.apply(vault, ts.plan(vault))
    assert (vault.root / SKILL).read_text(encoding="utf-8").endswith("new line\n")


def test_edited_file_kept_while_template_unchanged(vault):
    (vault.root / SKILL).write_text("mine", encoding="utf-8")
    assert _actions(vault)[SKILL] == "kept"


def test_edited_file_and_new_template_is_a_conflict(vault, monkeypatch):
    (vault.root / SKILL).write_text("mine", encoding="utf-8")
    _bump_template(monkeypatch, SKILL, "\nnew\n")
    p = ts.plan(vault)
    assert p.conflicts() == [SKILL]
    ts.apply(vault, p)
    assert (vault.root / SKILL).read_text(encoding="utf-8") == "mine"
    assert (vault.root / (SKILL + ".quiron-new")).read_text(encoding="utf-8").endswith("new\n")
    assert ts.pending_new_files(vault) == [SKILL + ".quiron-new"]


def test_resolve_accept_resolved_pin(vault, monkeypatch):
    (vault.root / SKILL).write_text("mine", encoding="utf-8")
    _bump_template(monkeypatch, SKILL, "\nnew\n")
    ts.apply(vault, ts.plan(vault))
    # resolved: keep my merged file, template version becomes the base
    ts.resolve(vault, [SKILL + ".quiron-new"], "resolved")
    assert not (vault.root / (SKILL + ".quiron-new")).exists()
    assert _actions(vault)[SKILL] == "kept"
    # accept: take the template
    ts.resolve(vault, [SKILL], "accept")
    assert (vault.root / SKILL).read_text(encoding="utf-8").endswith("new\n")
    assert _actions(vault)[SKILL] == "unchanged"
    # pin: never touched again
    ts.resolve(vault, [SKILL], "pin")
    _bump_template(monkeypatch, SKILL, "\neven newer\n")
    assert _actions(vault)[SKILL] == "pinned"


def test_no_ledger_and_different_is_conflict(vault):
    (vault.root / "00-Meta/quiron-managed.json").unlink()
    (vault.root / SKILL).write_text("old version", encoding="utf-8")
    assert _actions(vault)[SKILL] == "conflict"


def test_crlf_only_difference_is_unchanged(vault):
    p = vault.root / SKILL
    p.write_bytes(p.read_bytes().replace(b"\n", b"\r\n"))
    assert _actions(vault)[SKILL] == "unchanged"


def test_vault_owned_files_never_touched(vault):
    for rel in ("00-Meta/progress.json", "quiron.toml", "AGENTS.md"):
        assert _actions(vault)[rel] == "skip"
    (vault.root / "00-Meta/progress.json").write_text('{"goal": "mine"}', encoding="utf-8")
    ts.apply(vault, ts.plan(vault))
    assert json.loads((vault.root / "00-Meta/progress.json").read_text())["goal"] == "mine"


def test_quiz_me_body_kept_block_synced(vault):
    qm = vault.root / ".claude/commands/quiz-me.md"
    qm.write_text("# /quiz-me\n\nmy vault rules\n", encoding="utf-8")
    assert _actions(vault)[".claude/commands/quiz-me.md"] == "block"
    ts.apply(vault, ts.plan(vault))
    text = qm.read_text(encoding="utf-8")
    assert text.startswith("# /quiz-me\n\nmy vault rules") and ts.QUIZ_ME_START in text


def test_override_answers_are_saved(vault):
    ts.apply(vault, ts.plan(vault, overrides={"voice_lang": "en"}))
    assert load_config(vault).templates.voice_lang == "en"
    assert "--es" not in (vault.root / ".claude/commands/talk.md").read_text(encoding="utf-8")


def test_cli_sync_and_upgrade(vault, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("QUIRON_HOME", str(tmp_path / "home"))
    (vault.root / SKILL).write_text("mine", encoding="utf-8")
    _bump_template(monkeypatch, SKILL, "\nnew\n")
    assert main(["sync", "--vault", str(vault.root)]) == 1  # conflict reported
    out = capsys.readouterr().out
    assert "conflict .claude/skills/quiron-inbox/SKILL.md" in out and "dry-run" in out
    assert main(["sync", "--vault", str(vault.root), "--apply"]) == 1
    assert (vault.root / (SKILL + ".quiron-new")).exists()
    assert main(["sync", "--vault", str(vault.root), "--accept", SKILL]) == 0
    capsys.readouterr()
    main(["upgrade", "--vault", str(vault.root), "--allow-dirty"])
    assert "templates [dry-run]" in capsys.readouterr().out
