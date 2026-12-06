"""Numbered, idempotent vault upgrade steps (like DB migrations).

Each step is a function `(ws: Workspace) -> list[str]` that edits files in
an in-memory overlay and returns human-readable notes. The runner records
the highest applied step in the vault's `quiron.toml [vault].standard_version`
and only runs steps above it. Steps must be safe to re-run (no-op when
already applied) because a vault can be upgraded from any version.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .. import __version__
from ..config import CONFIG_FILE, load_config
from ..errors import QuironError
from ..store import vault_lock
from ..vault import Vault


class Workspace:
    """Read-through overlay: reads see pending edits, nothing hits disk."""

    def __init__(self, vault: Vault, kind: str = "curriculum") -> None:
        self.vault = vault
        self.kind = kind
        self._overlay: dict[str, str] = {}
        self._original: dict[str, str | None] = {}

    def exists(self, rel: str) -> bool:
        return rel in self._overlay or self.vault.path(rel).is_file()

    def read(self, rel: str) -> str | None:
        if rel in self._overlay:
            return self._overlay[rel]
        p = self.vault.path(rel)
        if not p.is_file():
            return None
        return p.read_text(encoding="utf-8")

    def write(self, rel: str, text: str) -> None:
        if rel not in self._original:
            self._original[rel] = self.read(rel)
        if self._original[rel] == text:
            self._overlay.pop(rel, None)
            return
        self._overlay[rel] = text

    def changed(self) -> dict[str, str]:
        return dict(self._overlay)

    def created(self) -> set[str]:
        return {rel for rel in self._overlay if self._original.get(rel) is None}


Step = Callable[[Workspace], list[str]]


@dataclass(frozen=True)
class Migration:
    number: int
    name: str
    run: Step


def all_migrations() -> list[Migration]:
    from . import m001_statuses, m002_progress, m003_knowledge, m004_srs

    return [
        Migration(1, "statuses", m001_statuses.run),
        Migration(2, "progress", m002_progress.run),
        Migration(3, "knowledge-schema", m003_knowledge.run),
        Migration(4, "srs-import", m004_srs.run),
    ]


def latest_version() -> int:
    return max(m.number for m in all_migrations())


@dataclass
class StepResult:
    number: int
    name: str
    notes: list[str]


@dataclass
class UpgradeReport:
    vault: str
    path: str
    from_version: int
    to_version: int
    steps: list[StepResult] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    blocked_dirty: list[str] = field(default_factory=list)
    applied: bool = False
    skipped_reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "vault": self.vault,
            "path": self.path,
            "from_version": self.from_version,
            "to_version": self.to_version,
            "steps": [s.__dict__ for s in self.steps],
            "files": self.files,
            "blocked_dirty": self.blocked_dirty,
            "applied": self.applied,
            "skipped_reason": self.skipped_reason,
        }


_VAULT_HDR_RE = re.compile(r"(?m)^\[vault\][ \t]*$")


def set_vault_key(toml_text: str, key: str, rendered: str) -> str:
    """Set `key = rendered` inside [vault], adding the key or section if missing."""
    line = f"{key} = {rendered}"
    key_re = re.compile(rf"(?m)^{re.escape(key)}[ \t]*=[^\n]*$")
    if key_re.search(toml_text):
        return key_re.sub(lambda _: line, toml_text, count=1)
    m = _VAULT_HDR_RE.search(toml_text)
    if m:
        return toml_text[: m.end()] + "\n" + line + toml_text[m.end() :]
    return f"[vault]\n{line}\n\n" + toml_text


def set_standard_version(toml_text: str, version: int) -> str:
    return set_vault_key(toml_text, "standard_version", str(version))


def set_quiron_version(toml_text: str, version: str) -> str:
    return set_vault_key(toml_text, "quiron_version", f'"{version}"')


def default_config_text(name: str, kind: str) -> str:
    return (
        "# Quiron vault config. Managed keys: [vault].standard_version.\n"
        "[vault]\n"
        f'name = "{name}"\n'
        f'kind = "{kind}"   # curriculum | course | interview | project\n'
        "standard_version = 0\n\n"
        "[status]\n"
        "aliases = {}\n\n"
        "[commands]\n"
        'enabled = ["quiz-me", "talk", "drill", "explain"]\n'
    )


def dirty_paths(root: Path) -> set[str] | None:
    """Vault-relative paths with uncommitted changes; None if not a git repo."""
    def git(*args: str) -> list[str]:
        out = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        if out.returncode != 0:
            raise RuntimeError(out.stderr)
        return [line for line in out.stdout.splitlines() if line.strip()]

    try:
        modified = git("ls-files", "-m", "-o", "--exclude-standard")
        staged = git("diff", "--name-only", "--cached", "--relative")
    except (RuntimeError, FileNotFoundError):
        return None
    return {p.replace("\\", "/") for p in modified + staged}


def upgrade(
    root: Path,
    name: str | None = None,
    kind: str | None = None,
    apply: bool = False,
    allow_dirty: bool = False,
    target: int | None = None,
) -> UpgradeReport:
    vault = Vault(root=root.resolve())
    if not vault.root.is_dir():
        raise QuironError("MISSING_PATH", f"vault does not exist: {vault.root}")
    cfg = load_config(vault)
    effective_kind = kind or cfg.vault.kind
    current = cfg.vault.standard_version
    goal = latest_version() if target is None else target
    report = UpgradeReport(
        vault=name or cfg.vault.name or vault.root.name,
        path=str(vault.root),
        from_version=current,
        to_version=max(current, goal),
    )
    ws = Workspace(vault, kind=effective_kind)
    if not ws.exists(CONFIG_FILE):
        ws.write(CONFIG_FILE, default_config_text(report.vault, effective_kind))
    for m in all_migrations():
        if m.number <= current or m.number > goal:
            continue
        report.steps.append(StepResult(m.number, m.name, m.run(ws)))
    if report.to_version != current:
        ws.write(CONFIG_FILE, set_standard_version(ws.read(CONFIG_FILE) or "", report.to_version))
    if ws.changed():  # record which quiron release made these changes
        ws.write(CONFIG_FILE, set_quiron_version(ws.read(CONFIG_FILE) or "", __version__))
    changes = ws.changed()
    report.files = sorted(changes)
    if not changes:
        report.skipped_reason = "up to date"
        return report
    if not apply:
        return report

    dirty = dirty_paths(vault.root)
    if dirty is None and not allow_dirty:
        report.skipped_reason = "not a git repository (no undo); pass --allow-dirty"
        return report
    blocked = sorted(set(changes) & (dirty or set()))
    if blocked and not allow_dirty:
        report.blocked_dirty = blocked
        report.skipped_reason = "uncommitted changes in files this upgrade touches"
        return report
    with vault_lock(vault):
        for rel, text in changes.items():
            vault.write_text(vault.path(rel), text)
    report.applied = True
    return report
