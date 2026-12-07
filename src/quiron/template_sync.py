"""Safe sync of quiron's packaged templates into a vault.

Copier renders the templates into a temporary directory; this module decides
file by file what to do, with a three-way rule so user edits are never lost:

    base  = hash of what quiron rendered for that file at the last sync
            (00-Meta/quiron-managed.json)
    disk  = the vault's file now
    new   = this release's render

    disk missing                      -> create
    disk == new                       -> unchanged (record base = new)
    new == base                       -> kept      (template didn't change;
                                                    any user edit stays)
    disk == base                      -> update    (user didn't edit)
    otherwise (or no base yet)        -> conflict  (write <file>.quiron-new)

Vault-owned files (copier `_skip_if_exists`) are only created when missing.
`quiz-me.md` keeps its vault-specific body; only its managed block syncs.
Comparisons ignore CRLF vs LF. Answers (voice_lang, paths, …) live in the
vault's `quiron.toml [templates]` so every sync renders the same way.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import copier
import yaml

from . import __version__
from .errors import QuironError
from .store import vault_lock
from .vault import Vault

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
LEDGER = ("00-Meta", "quiron-managed.json")
NEW_SUFFIX = ".quiron-new"
QUIZ_ME_PATHS = (".claude/commands/quiz-me.md", ".opencode/commands/quiz-me.md")
QUIZ_ME_START = "<!-- quiron:shared-quiz-me-evidence:start -->"
QUIZ_ME_END = "<!-- quiron:shared-quiz-me-evidence:end -->"
ANSWER_KEYS = (
    "subject_expertise", "deck_path", "topic_notes_path", "resync_command",
    "domain_framing", "voice_lang", "vault_kind",
)


# ---------- helpers ----------

def _norm(text: str) -> str:
    return text.replace("\r\n", "\n")


def _sha(text: str) -> str:
    return hashlib.sha256(_norm(text).encode("utf-8")).hexdigest()


def _copier_conf() -> dict[str, Any]:
    return yaml.safe_load((TEMPLATES_DIR / "copier.yml").read_text(encoding="utf-8")) or {}


def skip_if_exists_patterns() -> list[str]:
    return list(_copier_conf().get("_skip_if_exists") or [])


def default_answers() -> dict[str, str]:
    conf = _copier_conf()
    return {k: str(conf[k].get("default", "")) for k in ANSWER_KEYS if isinstance(conf.get(k), dict)}


def _toml_str(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


_TEMPLATES_BLOCK_RE = re.compile(r"(?ms)^\[templates\][ \t]*\n.*?(?=^\[|\Z)")


def set_answers_block(toml_text: str, answers: dict[str, str]) -> str:
    block = "[templates]\n" + "".join(
        f"{k} = {_toml_str(str(answers[k]))}\n" for k in ANSWER_KEYS if k in answers
    ) + "\n"
    if _TEMPLATES_BLOCK_RE.search(toml_text):
        return _TEMPLATES_BLOCK_RE.sub(lambda _: block, toml_text, count=1)
    sep = "" if toml_text.endswith("\n\n") or not toml_text else ("\n" if toml_text.endswith("\n") else "\n\n")
    return toml_text + sep + block


def saved_answers(vault: Vault) -> dict[str, str]:
    from .config import load_config

    cfg = load_config(vault)
    return {k: v for k, v in cfg.templates.model_dump().items() if v is not None}


def resolve_answers(vault: Vault, overrides: dict[str, Any] | None = None) -> dict[str, str]:
    """defaults < saved in quiron.toml < explicit overrides (non-None)."""
    answers = default_answers()
    answers.update(saved_answers(vault))
    answers.update({k: str(v) for k, v in (overrides or {}).items() if v is not None and k in ANSWER_KEYS})
    return answers


def load_ledger(vault: Vault) -> dict[str, Any]:
    p = vault.path(*LEDGER)
    if not p.is_file():
        return {"files": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise QuironError("INVALID_LEDGER", f"invalid {'/'.join(LEDGER)}") from exc
    data.setdefault("files", {})
    return data


def _write_ledger(vault: Vault, ledger: dict[str, Any]) -> None:
    ledger["quiron_version"] = __version__
    vault.write_text(vault.path(*LEDGER), json.dumps(ledger, indent=2, sort_keys=True) + "\n")


def _replace_managed_block(text: str, block: str) -> str:
    start = text.find(QUIZ_ME_START)
    if start < 0:
        if "quiron review next" in text or "quiron review`" in text:
            return text
        return text.rstrip() + "\n\n" + block + "\n"
    end = text.find(QUIZ_ME_END, start)
    if end < 0:
        return text.rstrip() + "\n\n" + block + "\n"
    return text[:start] + block + text[end + len(QUIZ_ME_END):]


def managed_block() -> str:
    return (TEMPLATES_DIR / "_shared" / "commands" / "quiz-me-evidence.md").read_text(encoding="utf-8").strip()


# ---------- render + plan ----------

def render(answers: dict[str, str], dest: Path) -> dict[str, str]:
    copier.run_copy(
        src_path=str(TEMPLATES_DIR), dst_path=str(dest), data=answers,
        defaults=True, unsafe=True, overwrite=True, quiet=True,
    )
    out: dict[str, str] = {}
    for p in sorted(dest.rglob("*")):
        if p.is_file():
            out[p.relative_to(dest).as_posix()] = p.read_text(encoding="utf-8")
    return out


@dataclass
class FileAction:
    path: str
    action: str  # create | update | unchanged | kept | conflict | pinned | skip | block
    new_text: str | None = None
    base: str | None = None


@dataclass
class SyncPlan:
    vault: str
    answers: dict[str, str]
    actions: list[FileAction] = field(default_factory=list)

    def changes(self) -> list[FileAction]:
        return [a for a in self.actions if a.action in ("create", "update", "conflict", "block")]

    def conflicts(self) -> list[str]:
        return [a.path for a in self.actions if a.action == "conflict"]

    def summary(self) -> list[str]:
        return [f"{a.action} {a.path}" for a in self.actions if a.action not in ("unchanged", "skip", "kept", "pinned")]

    def to_dict(self) -> dict:
        return {
            "vault": self.vault, "answers": self.answers,
            "actions": [{"path": a.path, "action": a.action} for a in self.actions],
            "conflicts": self.conflicts(),
        }


def plan(vault: Vault, overrides: dict[str, Any] | None = None) -> SyncPlan:
    answers = resolve_answers(vault, overrides)
    ledger = load_ledger(vault)["files"]
    skip = skip_if_exists_patterns()
    result = SyncPlan(vault=str(vault.root), answers=answers)
    with tempfile.TemporaryDirectory() as tmp:
        rendered = render(answers, Path(tmp) / "r")
    for rel, new in rendered.items():
        disk_path = vault.path(*rel.split("/"))
        disk = disk_path.read_text(encoding="utf-8") if disk_path.is_file() else None
        entry = ledger.get(rel) or {}
        if rel in QUIZ_ME_PATHS and disk is not None:
            updated = _replace_managed_block(disk, managed_block())
            result.actions.append(FileAction(rel, "block" if _norm(updated) != _norm(disk) else "unchanged", updated))
            continue
        if any(fnmatch.fnmatch(rel, pat) for pat in skip):
            result.actions.append(FileAction(rel, "create" if disk is None else "skip", new if disk is None else None))
            continue
        if entry.get("pinned"):
            result.actions.append(FileAction(rel, "pinned"))
            continue
        new_sha, base = _sha(new), entry.get("base")
        if disk is None:
            action = "create"
        elif _norm(disk) == _norm(new):
            action = "unchanged"
        elif base is not None and new_sha == base:
            action = "kept"
        elif base is not None and _sha(disk) == base:
            action = "update"
        else:
            action = "conflict"
        result.actions.append(FileAction(rel, action, new, base=new_sha))
    return result


def apply(vault: Vault, sync_plan: SyncPlan, save_answers: bool = True) -> list[str]:
    """Write the plan. Returns paths written (including .quiron-new files)."""
    written: list[str] = []
    with vault_lock(vault):
        ledger = load_ledger(vault)
        files = ledger["files"]
        for a in sync_plan.actions:
            target = vault.path(*a.path.split("/"))
            if a.action in ("create", "update", "block") and a.new_text is not None:
                vault.write_text(target, a.new_text)
                written.append(a.path)
            elif a.action == "conflict" and a.new_text is not None:
                vault.write_text(vault.path(*(a.path + NEW_SUFFIX).split("/")), a.new_text)
                written.append(a.path + NEW_SUFFIX)
            if a.base and a.action in ("create", "update", "unchanged"):
                files[a.path] = {"base": a.base}
        if save_answers:
            toml = vault.path("quiron.toml")
            if toml.is_file():
                text = toml.read_text(encoding="utf-8")
                updated = set_answers_block(text, sync_plan.answers)
                if updated != text:
                    vault.write_text(toml, updated)
                    written.append("quiron.toml")
        _write_ledger(vault, ledger)
    return written


# ---------- conflict resolution ----------

def resolve(vault: Vault, paths: list[str], how: str) -> list[str]:
    """how: accept (take .quiron-new) | resolved (I merged it) | pin (never sync)."""
    if how not in ("accept", "resolved", "pin"):
        raise QuironError("USAGE", "how must be accept, resolved or pin", exit_code=2)
    done: list[str] = []
    current = {a.path: a for a in plan(vault).actions}
    with vault_lock(vault):
        ledger = load_ledger(vault)
        files = ledger["files"]
        for rel in paths:
            rel = rel.replace("\\", "/").removesuffix(NEW_SUFFIX)
            a = current.get(rel)
            if a is None:
                raise QuironError("NOT_MANAGED", f"not a managed template file: {rel}", exit_code=4)
            new_file = vault.path(*(rel + NEW_SUFFIX).split("/"))
            if how == "pin":
                files[rel] = {"pinned": True}
            else:
                if how == "accept":
                    if a.new_text is None:
                        raise QuironError("NOTHING_TO_ACCEPT", f"no template content for {rel}", exit_code=4)
                    vault.write_text(vault.path(*rel.split("/")), a.new_text)
                files[rel] = {"base": a.base} if a.base else {}
            if new_file.is_file():
                new_file.unlink()
            done.append(rel)
        _write_ledger(vault, ledger)
    return done


def pending_new_files(vault: Vault) -> list[str]:
    return sorted(vault.relative(p) for p in vault.root.rglob(f"*{NEW_SUFFIX}") if ".git" not in p.parts)

