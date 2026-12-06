"""Read-only check of a vault against the Quiron standard.

Reports what Phase B `migrate` will need to change: note statuses, the
knowledge.json schema version, the progress.json shape, open `- [ ]` todos,
and command drift. Never writes.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict
from dataclasses import dataclass
from dataclasses import field

from .config import VaultConfig
from .config import load_config
from .progress import read_progress
from .schema import CURRENT_SCHEMA_VERSION
from .status import normalize
from .vault import Vault
from .vault import split_frontmatter

KNOWLEDGE_PATH = "00-Meta/knowledge.json"
COMMAND_DIRS = (".claude/commands", ".opencode/commands")
TODO_RE = re.compile(r"^\s*[-*] \[ \] ", re.MULTILINE)


@dataclass
class StatusFinding:
    path: str
    raw: str
    canonical: str | None
    issue: str


@dataclass
class StandardReport:
    vault: str
    kind: str
    config_present: bool
    quiron_version: str | None = None
    notes_scanned: int = 0
    status_counts: dict[str, int] = field(default_factory=dict)
    status_findings: list[StatusFinding] = field(default_factory=list)
    knowledge_schema: int | None = None
    knowledge_needs_upgrade: bool = False
    progress_shape: str = "missing"
    progress_core: dict | None = None
    todos: dict[str, int] = field(default_factory=dict)
    commands_missing: dict[str, list[str]] = field(default_factory=dict)
    commands_extra: dict[str, list[str]] = field(default_factory=dict)

    @property
    def todo_total(self) -> int:
        return sum(self.todos.values())

    @property
    def clean(self) -> bool:
        return (
            not self.status_findings
            and not self.knowledge_needs_upgrade
            and self.progress_shape == "core"
            and not any(self.commands_missing.values())
        )

    def to_dict(self) -> dict:
        data = asdict(self)
        data["todo_total"] = self.todo_total
        data["clean"] = self.clean
        return data


def check(vault: Vault, config: VaultConfig | None = None) -> StandardReport:
    cfg = config or load_config(vault)
    report = StandardReport(
        vault=cfg.vault.name or vault.root.name,
        kind=cfg.vault.kind,
        config_present=cfg.present,
        quiron_version=cfg.vault.quiron_version,
    )
    _scan_notes(vault, cfg, report)
    _check_knowledge(vault, report)
    core, shape = read_progress(vault)
    report.progress_shape = shape
    report.progress_core = core.model_dump(exclude={"extra"}) if core else None
    _check_commands(vault, cfg, report)
    return report


def _scan_notes(vault: Vault, cfg: VaultConfig, report: StandardReport) -> None:
    for path in vault.walk_markdown("."):
        try:
            raw = vault.read_text(path)
        except (OSError, UnicodeDecodeError):
            continue
        report.notes_scanned += 1
        rel = vault.relative(path)
        todo_count = len(TODO_RE.findall(raw))
        if todo_count:
            report.todos[rel] = todo_count
        fm, _ = split_frontmatter(raw)
        if not fm or "status" not in fm:
            continue
        canonical, issue = normalize(fm["status"], cfg.status.aliases)
        key = canonical or f"<{issue.lower() if issue else 'none'}>"
        report.status_counts[key] = report.status_counts.get(key, 0) + 1
        if issue:
            report.status_findings.append(
                StatusFinding(path=rel, raw=str(fm["status"]), canonical=canonical, issue=issue)
            )


def _check_knowledge(vault: Vault, report: StandardReport) -> None:
    path = vault.path(KNOWLEDGE_PATH)
    if not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    version = data.get("schema_version", 1) if isinstance(data, dict) else None
    report.knowledge_schema = version
    report.knowledge_needs_upgrade = version != CURRENT_SCHEMA_VERSION


def _check_commands(vault: Vault, cfg: VaultConfig, report: StandardReport) -> None:
    enabled = set(cfg.commands.enabled)
    for rel_dir in COMMAND_DIRS:
        base = vault.path(rel_dir)
        if not base.is_dir():
            continue
        present = {p.stem for p in base.glob("*.md")}
        report.commands_missing[rel_dir] = sorted(enabled - present)
        report.commands_extra[rel_dir] = sorted(present - enabled)
