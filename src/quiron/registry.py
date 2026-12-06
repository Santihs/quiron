"""User-level registry of vaults Quiron manages: `~/.quiron/vaults.toml`.

`QUIRON_HOME` overrides the directory (tests, multiple profiles).
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import QuironError
from .store import atomic_write_text

REGISTRY_FILE = "vaults.toml"
KINDS = ("curriculum", "course", "interview", "project")


@dataclass(frozen=True)
class VaultEntry:
    name: str
    path: Path
    kind: str = "curriculum"


def registry_path() -> Path:
    home = os.environ.get("QUIRON_HOME")
    base = Path(home) if home else Path.home() / ".quiron"
    return base / REGISTRY_FILE


def load_registry() -> list[VaultEntry]:
    path = registry_path()
    if not path.is_file():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise QuironError("INVALID_REGISTRY", f"invalid {path}: {exc}") from exc
    out: list[VaultEntry] = []
    for name, raw in (data.get("vaults") or {}).items():
        if not isinstance(raw, dict) or "path" not in raw:
            raise QuironError("INVALID_REGISTRY", f"vault {name!r} has no path")
        kind = raw.get("kind", "curriculum")
        if kind not in KINDS:
            raise QuironError("INVALID_REGISTRY", f"vault {name!r}: unknown kind {kind!r}")
        out.append(VaultEntry(name=name, path=Path(raw["path"]), kind=kind))
    return sorted(out, key=lambda e: e.name)


def _toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def save_registry(entries: list[VaultEntry]) -> None:
    lines = ["# Vaults managed by quiron. Edit with `quiron vaults add/remove`.", ""]
    for e in sorted(entries, key=lambda e: e.name):
        lines += [
            f"[vaults.{_toml_str(e.name)}]",
            f"path = {_toml_str(e.path.as_posix())}",
            f"kind = {_toml_str(e.kind)}",
            "",
        ]
    atomic_write_text(registry_path(), "\n".join(lines))


def add_vault(path: Path, name: str | None = None, kind: str = "curriculum") -> VaultEntry:
    path = path.resolve()
    if not path.is_dir():
        raise QuironError("MISSING_PATH", f"vault does not exist: {path}")
    if kind not in KINDS:
        raise QuironError("INVALID_KIND", f"unknown kind {kind!r}")
    entry = VaultEntry(name=name or path.name, path=path, kind=kind)
    entries = [e for e in load_registry() if e.name != entry.name and e.path != path]
    save_registry(entries + [entry])
    return entry


def remove_vault(name: str) -> bool:
    entries = load_registry()
    kept = [e for e in entries if e.name != name]
    if len(kept) == len(entries):
        return False
    save_registry(kept)
    return True


def resolve_targets(vault: str | None, all_vaults: bool) -> list[VaultEntry]:
    """--vault PATH|NAME or --all → entries. A path not in the registry is used ad hoc."""
    if all_vaults:
        entries = load_registry()
        if not entries:
            raise QuironError("EMPTY_REGISTRY", "no vaults registered; run `quiron vaults add`")
        return entries
    if not vault:
        raise QuironError("USAGE", "pass --vault or --all", exit_code=2)
    for e in load_registry():
        if e.name == vault:
            return [e]
    path = Path(vault).resolve()
    for e in load_registry():
        if e.path.resolve() == path:
            return [e]
    return [VaultEntry(name=path.name, path=path)]
