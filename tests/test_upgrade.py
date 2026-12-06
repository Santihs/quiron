import json
import subprocess

import pytest

from quiron.cli import main
from quiron.config import load_config
from quiron.migrations import latest_version, set_standard_version, upgrade
from quiron.registry import add_vault, load_registry, remove_vault
from quiron.vault import Vault


@pytest.fixture(autouse=True)
def quiron_home(tmp_path, monkeypatch):
    monkeypatch.setenv("QUIRON_HOME", str(tmp_path / "home"))


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _legacy_vault(tmp_path, name="v"):
    root = tmp_path / name
    _write(root, "01-Phases/p.md", "---\ntitle: P\nstatus: in_progress\n---\nbody\n")
    _write(root, "02-Topics/t.md", "---\nstatus: \"draft\"\ntags: [a]\n---\n")
    _write(root, "02-Topics/u.md", "---\nstatus: banana\n---\n")
    _write(root, "00-Meta/tpl.md", "---\nstatus: seed | learning | solid\n---\n")
    _write(root, "02-Topics/nofm.md", "status: draft\n")
    _write(root, "00-Meta/progress.json", json.dumps({"meta": {"next_up": "x", "study_streak": 2}, "phases": [1]}))
    _write(root, "00-Meta/knowledge.json", json.dumps({"schema_version": 1, "concepts": []}))
    return root


def _git_init(root):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(
        ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init"],
        check=True,
    )


def test_dry_run_writes_nothing(tmp_path):
    root = _legacy_vault(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    r = upgrade(root)
    assert r.from_version == 0 and r.to_version == latest_version()
    assert "01-Phases/p.md" in r.files and "quiron.toml" in r.files
    assert not r.applied
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_apply_then_noop(tmp_path):
    root = _legacy_vault(tmp_path)
    _git_init(root)
    r = upgrade(root, kind="course", apply=True)
    assert r.applied, r.skipped_reason
    assert "status: active" in (root / "01-Phases/p.md").read_text()
    assert "status: learning\ntags: [a]" in (root / "02-Topics/t.md").read_text()
    assert "status: banana" in (root / "02-Topics/u.md").read_text()
    assert (root / "00-Meta/tpl.md").read_text().startswith("---\nstatus: seed  # seed | learning | solid")
    assert (root / "02-Topics/nofm.md").read_text() == "status: draft\n"
    prog = json.loads((root / "00-Meta/progress.json").read_text())
    assert prog["next_up"] == "x" and prog["streak"] == 2 and prog["extra"]["phases"] == [1]
    assert json.loads((root / "00-Meta/knowledge.json").read_text())["schema_version"] == 3
    cfg = load_config(Vault(root=root))
    assert cfg.vault.kind == "course" and cfg.vault.standard_version == latest_version()

    again = upgrade(root, apply=True)
    assert again.files == [] and again.skipped_reason == "up to date"


def test_dirty_files_block_apply(tmp_path):
    root = _legacy_vault(tmp_path)
    _git_init(root)
    _write(root, "01-Phases/p.md", "---\nstatus: in_progress\n---\nedited\n")
    r = upgrade(root, apply=True)
    assert not r.applied
    assert r.blocked_dirty == ["01-Phases/p.md"]
    assert "in_progress" in (root / "01-Phases/p.md").read_text()
    assert upgrade(root, apply=True, allow_dirty=True).applied


def test_non_git_needs_allow_dirty(tmp_path):
    root = _legacy_vault(tmp_path)
    r = upgrade(root, apply=True)
    assert not r.applied and "git" in (r.skipped_reason or "")


def test_target_version(tmp_path):
    root = _legacy_vault(tmp_path)
    r = upgrade(root, target=1)
    assert [s.number for s in r.steps] == [1]
    assert "00-Meta/progress.json" not in r.files


def test_set_standard_version():
    assert set_standard_version("[vault]\nkind = \"x\"\n", 3) == "[vault]\nstandard_version = 3\nkind = \"x\"\n"
    assert set_standard_version("[vault]\nstandard_version = 1\n", 3) == "[vault]\nstandard_version = 3\n"
    assert set_standard_version("", 2).startswith("[vault]\nstandard_version = 2")


def test_registry_roundtrip(tmp_path):
    a = tmp_path / "a"
    a.mkdir()
    add_vault(a, kind="interview")
    add_vault(a, name="a", kind="course")  # re-add replaces
    entries = load_registry()
    assert [(e.name, e.kind) for e in entries] == [("a", "course")]
    assert remove_vault("a") and load_registry() == []


def test_cli_upgrade_all(tmp_path, capsys):
    root = _legacy_vault(tmp_path, "legacy")
    _git_init(root)
    assert main(["vaults", "add", str(root), "--kind", "interview"]) == 0
    capsys.readouterr()
    assert main(["upgrade", "--all", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["vault"] == "legacy" and not data[0]["applied"]
    assert main(["upgrade", "--all", "--apply"]) == 0
    assert 'kind = "interview"' in (root / "quiron.toml").read_text()
