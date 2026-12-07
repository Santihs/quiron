"""Scaffold quiron's plumbing into a vault via copier, then seed + doctor it.

Wraps `copier.run_copy()` against the packaged `quiron/templates/` rather than reimplementing
skip-if-exists/Jinja substitution — see DECISIONS.md for why. Does not
touch vault pedagogy (CLAUDE.md content, AGENTS.md hand overrides,
01-*/ structure) — only the quiron-specific Claude Code/OpenCode
skill/agent/command files and the 00-Meta/ seed files.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .doctor import DoctorReport
from .doctor import run as doctor_run
from .errors import QuironError
from .schema import Knowledge, load_knowledge_json
from .seed import SeedReport
from .seed import seed as seed_run
from .store import vault_lock
from . import template_sync
from .vault import Vault

from .template_sync import TEMPLATES_DIR  # noqa: F401  (re-exported)


@dataclass
class MigrateReport:
    copier_output: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    seed_report: SeedReport | None = None
    doctor_report: DoctorReport | None = None


def run_migrate(
    vault_path: Path,
    answers: dict,
    dry_run: bool = False,
    deck: str = "karpathy",
    templates_only: bool = False,
) -> MigrateReport:
    """Run copier against `vault_path`, then seed + doctor the result.

    `dry_run=True` reports what copier would create/update/skip without
    writing anything — the default posture for a vault that already has a
    `00-Meta/knowledge.json` (something to lose); a brand-new vault has
    nothing to lose and can apply directly.
    """
    if dry_run:
        return _run_migrate(
            vault_path,
            answers,
            dry_run=True,
            deck=deck,
            templates_only=templates_only,
        )
    with vault_lock(Vault(root=vault_path)):
        return _run_migrate(
            vault_path,
            answers,
            dry_run=False,
            deck=deck,
            templates_only=templates_only,
        )


def _run_migrate(
    vault_path: Path,
    answers: dict,
    dry_run: bool,
    deck: str,
    templates_only: bool,
) -> MigrateReport:
    report = MigrateReport()
    knowledge_path = vault_path / "00-Meta" / "knowledge.json"
    if knowledge_path.exists():
        try:
            load_knowledge_json(knowledge_path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise QuironError(
                "INVALID_KNOWLEDGE",
                f"knowledge.json is invalid: {knowledge_path}",
                exit_code=4,
                details={"path": str(knowledge_path)},
            ) from exc

    vault = Vault(root=vault_path)
    sync = template_sync.plan(vault, answers)
    report.copier_output = sync.summary()
    report.conflicts = sync.conflicts()
    if dry_run:
        return report

    vault_path.mkdir(parents=True, exist_ok=True)
    template_sync.apply(vault, sync)
    _record_quiron_version(vault_path)
    if templates_only:
        return report

    existing = None
    knowledge_path = vault.path("00-Meta", "knowledge.json")
    if knowledge_path.exists():
        existing = load_knowledge_json(vault.read_text(knowledge_path))
    result, seed_report = seed_run(vault, existing=existing, deck=deck)
    vault.write_text(knowledge_path, result.model_dump_json(indent=2) + "\n")
    report.seed_report = seed_report
    report.doctor_report = doctor_run(vault, existing=result, deck=deck)
    return report


def _record_quiron_version(vault_path: Path) -> None:
    """Stamp the quiron release whose templates this vault now has."""
    from . import __version__
    from .migrations import set_quiron_version

    toml = vault_path / "quiron.toml"
    if toml.is_file():
        text = toml.read_text(encoding="utf-8")
        updated = set_quiron_version(text, __version__)
        if updated != text:
            Vault(root=vault_path).write_text(toml, updated)
