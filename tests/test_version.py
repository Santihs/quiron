import json
import subprocess

import pytest

from quiron import __version__
from quiron.cli import main
from quiron.config import load_config
from quiron.migrations import set_quiron_version, set_standard_version, upgrade
from quiron.vault import Vault


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"quiron {__version__}"
    assert __version__ != "0+unknown"


def test_set_quiron_version_adds_and_replaces():
    text = '[vault]\nkind = "course"\n'
    once = set_quiron_version(text, "0.2.0")
    assert once == '[vault]\nquiron_version = "0.2.0"\nkind = "course"\n'
    assert set_quiron_version(once, "0.3.1").count("quiron_version") == 1
    assert 'quiron_version = "0.3.1"' in set_quiron_version(once, "0.3.1")
    both = set_standard_version(once, 4)
    assert "standard_version = 4" in both and 'quiron_version = "0.2.0"' in both


def test_upgrade_stamps_version_only_when_it_changes_files(tmp_path):
    root = tmp_path / "v"
    (root / "00-Meta").mkdir(parents=True)
    (root / "00-Meta/progress.json").write_text(json.dumps({"goal": "g", "next_up": "n"}), encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "init"], check=True)
    assert upgrade(root, apply=True).applied
    cfg = load_config(Vault(root=root))
    assert cfg.vault.quiron_version == __version__
    # already current -> nothing written, version untouched
    assert upgrade(root, apply=True).files == []


def test_migrate_stamps_version(tmp_path):
    from quiron.migrate import run_migrate

    vault = tmp_path / "new"
    run_migrate(vault, {"vault_kind": "course"}, dry_run=False, templates_only=True)
    assert load_config(Vault(root=vault)).vault.quiron_version == __version__
