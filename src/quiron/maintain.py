"""Nightly maintenance loop (autoresearch-style: measure → safe fix → re-measure).

Per vault it only runs operations that are safe without a human:
  - capture-scan (daily-log callouts → inbox)
  - recall cache rebuild from reviews.jsonl (log is the source of truth)
and *measures* everything else (pending upgrades, standard drift, lint
candidates, due reviews, council candidates). The report goes to
`00-Meta/maintenance/YYYY-MM-DD.md`; anything needing judgment is listed
for the next interactive session, never applied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from . import council, lint, review
from .capture import scan_and_merge
from .migrations import upgrade
from .notes import index_notes
from .standard import check
from .store import vault_lock
from .vault import Vault


@dataclass
class MaintainReport:
    vault: str
    metrics_before: dict = field(default_factory=dict)
    metrics_after: dict = field(default_factory=dict)
    actions: list[str] = field(default_factory=list)
    todo_for_human: list[str] = field(default_factory=list)
    report_path: str | None = None

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _metrics(v: Vault) -> dict:
    k = review.load_knowledge(v) if v.path("00-Meta", "knowledge.json").is_file() else None
    st = review.stats(v, knowledge=k) if k else None
    std = check(v)
    return {
        "due": st.due_now if st else 0,
        "avg_retrievability": st.avg_retrievability if st else None,
        "open_doubts": sum(1 for c in (k.concepts if k else []) for d in c.doubts if d.status == "open"),
        "status_issues": len(std.status_findings),
        "todos": std.todo_total,
    }


def run(name: str, v: Vault, apply: bool = False, today: date | None = None) -> MaintainReport:
    today = today or date.today()
    rep = MaintainReport(vault=name, metrics_before=_metrics(v))
    has_knowledge = v.path("00-Meta", "knowledge.json").is_file()

    if apply:
        with vault_lock(v):
            _, added = scan_and_merge(v)
        if added:
            rep.actions.append(f"capture-scan: {added} new inbox entries")
        if has_knowledge:
            res = review.rebuild_all(v, apply=True)
            if res["changed"]:
                rep.actions.append(f"recall cache rebuilt for {res['changed']} concepts")

    up = upgrade(v.root)
    if up.files:
        rep.todo_for_human.append(
            f"standard upgrade v{up.from_version}→v{up.to_version} pending ({len(up.files)} files): "
            "`quiron upgrade --vault ... --apply`"
        )
    if has_knowledge:
        k = review.load_knowledge(v)
        findings = lint.run(index_notes(v, k), k)
        if findings:
            rep.todo_for_human.append(f"{len(findings)} lint candidates: /quiron-lint")
        cands = council.candidates(v)
        if cands:
            rep.todo_for_human.append(f"{len(cands)} notes ready for council promotion: /quiron-council")
        due = review.stats(v, knowledge=k).due_now
        if due:
            rep.todo_for_human.append(f"{due} concepts due: /quiz-me")

    rep.metrics_after = _metrics(v)
    if apply:
        rel = f"00-Meta/maintenance/{today.isoformat()}.md"
        lines = [f"# Maintenance {today.isoformat()} — {name}", "",
                 "| metric | before | after |", "|---|---|---|"]
        for key in rep.metrics_before:
            lines.append(f"| {key} | {rep.metrics_before[key]} | {rep.metrics_after.get(key)} |")
        lines += ["", "## Done automatically", *([f"- {a}" for a in rep.actions] or ["- nothing"]),
                  "", "## Needs you", *([f"- {t}" for t in rep.todo_for_human] or ["- nothing"]), ""]
        with vault_lock(v):
            v.write_text(v.path(rel), "\n".join(lines))
        rep.report_path = rel
    return rep
