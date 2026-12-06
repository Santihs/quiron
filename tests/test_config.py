import pytest

from quiron.config import DEFAULT_COMMANDS
from quiron.config import load_config
from quiron.errors import QuironError
from quiron.status import normalize
from quiron.vault import Vault


def _vault(tmp_path, toml: str | None = None) -> Vault:
    root = tmp_path / "my-vault"
    root.mkdir()
    if toml is not None:
        (root / "quiron.toml").write_text(toml, encoding="utf-8")
    return Vault(root=root)


def test_missing_file_gives_defaults(tmp_path):
    cfg = load_config(_vault(tmp_path))
    assert cfg.present is False
    assert cfg.vault.name == "my-vault"
    assert cfg.vault.kind == "curriculum"
    assert cfg.status.aliases == {}
    assert cfg.commands.enabled == DEFAULT_COMMANDS


def test_full_file(tmp_path):
    cfg = load_config(
        _vault(
            tmp_path,
            '[vault]\nname = "achilles"\nkind = "interview"\n'
            '[status]\naliases = { Parked = "on-hold" }\n'
            '[commands]\nenabled = ["quiz-me", "talk"]\n',
        )
    )
    assert cfg.present is True
    assert cfg.vault.name == "achilles"
    assert cfg.vault.kind == "interview"
    assert cfg.status.aliases == {"parked": "on-hold"}
    assert cfg.commands.enabled == ["quiz-me", "talk"]
    assert normalize("parked", cfg.status.aliases) == ("on-hold", "ALIASED")


def test_partial_file_name_falls_back(tmp_path):
    cfg = load_config(_vault(tmp_path, '[vault]\nkind = "course"\n'))
    assert cfg.vault.name == "my-vault"
    assert cfg.vault.kind == "course"


@pytest.mark.parametrize(
    "toml",
    [
        "not = [valid",
        '[vault]\nkind = "blog"\n',
        '[status]\naliases = { x = "bogus" }\n',
        "[unknown]\na = 1\n",
    ],
)
def test_invalid_config_raises(tmp_path, toml):
    with pytest.raises(QuironError) as exc:
        load_config(_vault(tmp_path, toml))
    assert exc.value.code == "INVALID_CONFIG"
