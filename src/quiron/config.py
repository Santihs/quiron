"""Optional per-vault `quiron.toml`: vault identity, status aliases, commands.

A missing file yields defaults; a malformed one raises QuironError.
"""

from __future__ import annotations

import tomllib
from typing import Literal

from pydantic import BaseModel
from pydantic import ConfigDict
from pydantic import Field
from pydantic import ValidationError
from pydantic import field_validator

from .errors import QuironError
from .status import CANONICAL
from .vault import Vault

CONFIG_FILE = "quiron.toml"
VaultKind = Literal["curriculum", "course", "interview", "project"]
DEFAULT_COMMANDS = ["quiz-me", "talk", "drill", "explain"]


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VaultSection(_Section):
    name: str | None = None
    kind: VaultKind = "curriculum"
    standard_version: int = 0
    quiron_version: str | None = None  # quiron release that last upgraded/scaffolded this vault


class StatusSection(_Section):
    aliases: dict[str, str] = Field(default_factory=dict)

    @field_validator("aliases")
    @classmethod
    def targets_are_canonical(cls, value: dict[str, str]) -> dict[str, str]:
        bad = {k: v for k, v in value.items() if v not in CANONICAL}
        if bad:
            raise ValueError(f"alias targets must be canonical statuses: {bad}")
        return {k.lower(): v for k, v in value.items()}


class CommandsSection(_Section):
    enabled: list[str] = Field(default_factory=lambda: list(DEFAULT_COMMANDS))


class SrsSection(_Section):
    desired_retention: float = Field(default=0.9, gt=0.5, lt=1.0)
    maximum_interval: int = Field(default=365, ge=1)
    new_per_day: int = Field(default=10, ge=0)
    max_reviews_per_day: int = Field(default=40, ge=1)
    parameters: list[float] | None = None  # from a future `quiron srs optimize`


class TemplatesSection(_Section):
    """Copier answers this vault's templates are rendered with (quiron sync)."""

    subject_expertise: str | None = None
    deck_path: str | None = None
    topic_notes_path: str | None = None
    resync_command: str | None = None
    domain_framing: str | None = None
    voice_lang: str | None = None
    vault_kind: str | None = None


class VaultConfig(_Section):
    vault: VaultSection = Field(default_factory=VaultSection)
    status: StatusSection = Field(default_factory=StatusSection)
    commands: CommandsSection = Field(default_factory=CommandsSection)
    srs: SrsSection = Field(default_factory=SrsSection)
    templates: TemplatesSection = Field(default_factory=TemplatesSection)
    present: bool = Field(default=False, exclude=True)


def load_config(vault: Vault) -> VaultConfig:
    path = vault.path(CONFIG_FILE)
    if not path.is_file():
        cfg = VaultConfig()
        cfg.vault.name = vault.root.name
        return cfg
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        cfg = VaultConfig.model_validate(data)
    except (tomllib.TOMLDecodeError, ValidationError) as exc:
        raise QuironError(
            "INVALID_CONFIG", f"invalid {CONFIG_FILE}: {exc}", exit_code=4
        ) from exc
    cfg.present = True
    if not cfg.vault.name:
        cfg.vault.name = vault.root.name
    return cfg
