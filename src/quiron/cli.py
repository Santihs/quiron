"""quiron CLI — today / seed / capture-scan / inbox / doctor / cards / evidence / next / sources."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from functools import wraps
from pathlib import Path

from . import audit, coverage, nextup, recall, sources
from .capture import scan_and_merge
from .doctor import run as doctor_run
from .standard import check as standard_check
from .evidence import add_evidence
from .errors import QuironError
from .history import append_events, make_event, operation_id as derive_operation_id
from .inbox import Proposal, apply_proposals
from .inputs import (
    EvidenceInput,
    PolicyDecisionInput,
    ProposalInput,
    ReviewProposalInput,
    load_records,
    validate_record,
)
from .migrate import run_migrate
from .schema import Knowledge, load_knowledge_json
from .seed import seed as seed_run
from .store import vault_lock
from .today import build_report, render
from .vault import Vault


def _knowledge_path(vault: Vault) -> Path:
    return vault.path("00-Meta", "knowledge.json")


def _locked_command(func):
    @wraps(func)
    def wrapper(args):
        vault = Vault(root=Path(args.vault).resolve())
        with vault_lock(vault):
            return func(args)

    return wrapper


def load_knowledge(vault: Vault) -> Knowledge | None:
    p = _knowledge_path(vault)
    if not p.exists():
        return None
    try:
        return load_knowledge_json(vault.read_text(p))
    except ValueError as exc:
        raise QuironError(
            "INVALID_KNOWLEDGE",
            f"knowledge.json is invalid: {p}",
            exit_code=4,
            details={"path": str(p)},
        ) from exc


def save_knowledge(vault: Vault, knowledge: Knowledge) -> None:
    p = _knowledge_path(vault)
    with vault_lock(vault):
        vault.write_text(p, knowledge.model_dump_json(indent=2) + "\n")


@_locked_command
def cmd_seed(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    existing = load_knowledge(vault)
    result, report = seed_run(vault, existing=existing, deck=args.deck)
    save_knowledge(vault, result)

    print(
        f"concepts: {report.concepts_created} created, {report.concepts_refreshed} refreshed"
    )
    if report.concepts_orphaned:
        print(f"orphaned (kept, not deleted): {len(report.concepts_orphaned)}")
        for s in report.concepts_orphaned:
            print(f"  - {s}")
    print(f"cards resolved: {report.cards_resolved}")
    if report.cards_unresolved:
        print(f"cards with dangling Ref: {len(report.cards_unresolved)}")
        for path, ref in report.cards_unresolved:
            print(f"  - {path} -> {ref}")
    if report.doubts_unlinked:
        print(
            f"doubts not mechanically linked (need manual attach): {len(report.doubts_unlinked)}"
        )
        for path in report.doubts_unlinked:
            print(f"  - {path}")
    if report.headings_skipped:
        print(f"structural headings skipped: {len(report.headings_skipped)}")
        for h in report.headings_skipped:
            print(f"  - {h}")
    return 0


@_locked_command
def cmd_capture_scan(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    found, added = scan_and_merge(vault)
    print(f"scanned: {len(found)} callouts found, {added} new")
    return 0


@_locked_command
def cmd_inbox(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    knowledge = load_knowledge(vault) or Knowledge()
    inputs = load_records(args.apply, ProposalInput, "inbox proposals")
    proposals = [Proposal(**p.model_dump()) for p in inputs]
    knowledge, report = apply_proposals(
        vault,
        knowledge,
        proposals,
        operation_id=getattr(args, "operation_id", None),
    )
    save_knowledge(vault, knowledge)

    if args.json:
        print(json.dumps(asdict(report), ensure_ascii=False, indent=2))
        return 0
    print(f"applied: {len(report.applied)}")
    if report.skipped_no_target:
        print(f"skipped (no target_slug): {len(report.skipped_no_target)}")
    if report.skipped_unknown_concept:
        print(f"skipped (unknown concept): {len(report.skipped_unknown_concept)}")
        for cid in report.skipped_unknown_concept:
            print(f"  - {cid}")
    return 0


@_locked_command
def cmd_today(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    scan_and_merge(vault)
    knowledge = load_knowledge(vault) or Knowledge()
    doctor = doctor_run(vault, existing=knowledge, deck=args.deck)

    from . import review as review_mod

    reviews = review_mod.load_reviews(vault)
    contradictions = recall.cross_check(knowledge)
    recall_stats = review_mod.stats(vault, knowledge=knowledge) if knowledge.concepts else None
    audit_report = audit.run(
        vault, knowledge, lapses_by_slug=review_mod.lapses_by_slug(reviews), deck=args.deck
    )

    lines = build_report(
        vault,
        knowledge,
        unresolved_refs=[(d["card"], d["ref"]) for d in doctor.dangling_refs],
        contradictions=contradictions,
        vault_path=vault.root,
        deck=args.deck,
        recall_stats=recall_stats,
        audit_report=audit_report,
    )
    print(render(lines))
    return 0


@_locked_command
def cmd_cards(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    knowledge = load_knowledge(vault) or Knowledge()

    if args.list_gaps:
        gaps = coverage.coverage_gap(knowledge)
        if args.json:
            print(
                json.dumps(
                    [
                        {"slug": c.slug, "title": c.title, "notes_ref": c.notes_ref}
                        for c in gaps
                    ],
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        print(f"{len(gaps)} needed concepts with no cards")
        for c in gaps:
            print(f"  - {c.slug} ({c.notes_ref})")
        return 0

    if args.decide:
        if args.json:
            raise QuironError(
                "INTERACTIVE_JSON_UNSUPPORTED",
                "--decide is interactive and cannot be combined with --json",
                exit_code=2,
            )
        report = coverage.decide(knowledge)
        save_knowledge(vault, knowledge)
        print(f"decided: {report.decided}")
        if report.quit_early:
            print("stopped early — the rest stays undecided, safe to resume later")
        return 0

    if args.audit:
        from . import review as review_mod

        lapses = review_mod.lapses_by_slug(review_mod.load_reviews(vault))
        report = audit.run(vault, knowledge, lapses_by_slug=lapses, deck=args.deck)

        result = {
            "checked": report.checked,
            "candidates": [
                {
                    "card_path": c.card_path,
                    "concept_slug": c.concept_slug,
                    "reasons": c.reasons,
                    "lapses": c.lapses,
                }
                for c in report.candidates
            ],
            "informational": [
                {
                    "card_path": i.card_path,
                    "concept_slug": i.concept_slug,
                    "reason": i.reason,
                    "lapses": i.lapses,
                }
                for i in report.informational
            ],
        }
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"checked: {report.checked}")
            print(f"candidates: {len(report.candidates)}")
            for c in report.candidates:
                print(f"  - {c.card_path} [{', '.join(c.reasons)}]")
            print(f"informational: {len(report.informational)}")
            for i in report.informational:
                print(f"  - {i.card_path} ({i.reason}, lapses={i.lapses})")
        return 0

    if args.record_review:
        inputs = load_records(
            args.record_review, ReviewProposalInput, "review proposals"
        )
        proposals = [audit.ReviewProposal(**p.model_dump()) for p in inputs]
        op_id = getattr(args, "operation_id", None) or derive_operation_id(
            "cards.record-review", [p.model_dump(mode="json") for p in inputs]
        )
        review_report = audit.record_review(knowledge, proposals)
        save_knowledge(vault, knowledge)
        append_events(
            vault,
            [
                make_event(
                    "card_reviewed",
                    op_id,
                    proposal.card_path,
                    quality=proposal.quality,
                    reviewer_verdict=proposal.reviewer_verdict,
                    lapses_at_review=proposal.lapses_at_review,
                )
                for proposal in inputs
                if proposal.card_path in review_report.recorded
            ],
        )
        if args.json:
            print(json.dumps(asdict(review_report), ensure_ascii=False, indent=2))
            return 0
        print(f"recorded: {len(review_report.recorded)}")
        if review_report.skipped_no_card_ref:
            print(
                f"skipped (no matching card_ref): {len(review_report.skipped_no_card_ref)}"
            )
            for path in review_report.skipped_no_card_ref:
                print(f"  - {path}")
        return 0

    if args.list_undecided:
        pending = coverage.undecided(knowledge)
        if args.json:
            print(
                json.dumps(
                    [
                        {"slug": c.slug, "title": c.title, "notes_ref": c.notes_ref}
                        for c in pending
                    ],
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(f"{len(pending)} undecided concepts")
            for c in pending:
                print(f"  - {c.slug} ({c.notes_ref})")
        return 0

    if args.set_policy:
        inputs = load_records(args.set_policy, PolicyDecisionInput, "policy decisions")
        decisions = [coverage.PolicyDecision(**d.model_dump()) for d in inputs]
        op_id = getattr(args, "operation_id", None) or derive_operation_id(
            "cards.set-policy", [d.model_dump(mode="json") for d in inputs]
        )
        policy_report = coverage.set_policy(knowledge, decisions)
        save_knowledge(vault, knowledge)
        decisions_by_slug = {decision.slug: decision for decision in inputs}
        append_events(
            vault,
            [
                make_event(
                    "policy_decided",
                    op_id,
                    slug,
                    card_policy=decisions_by_slug[slug].card_policy,
                    declined_reason=decisions_by_slug[slug].declined_reason,
                )
                for slug in policy_report.decided
            ],
        )
        if args.json:
            print(json.dumps(asdict(policy_report), ensure_ascii=False, indent=2))
            return 0
        print(f"decided: {len(policy_report.decided)}")
        if policy_report.skipped_unknown_slug:
            print(f"skipped (unknown slug): {len(policy_report.skipped_unknown_slug)}")
            for slug in policy_report.skipped_unknown_slug:
                print(f"  - {slug}")
        return 0

    raise QuironError(
        "NO_ACTION",
        "pass exactly one cards action: --decide, --list-gaps, --list-undecided, "
        "--audit, --record-review, or --set-policy",
        exit_code=2,
    )


def cmd_doctor(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    knowledge = load_knowledge(vault)
    report = doctor_run(vault, existing=knowledge, deck=args.deck)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"concepts: {report.concept_count}")
        print(f"cards resolved: {report.card_resolved_count}")
        print(f"dangling refs: {len(report.dangling_refs)}")
        for d in report.dangling_refs:
            print(f"  - {d['card']} -> {d['ref']}")
        print(f"orphaned concepts: {len(report.orphaned_concepts)}")
        for s in report.orphaned_concepts:
            print(f"  - {s}")
        print(f"unlinked doubts: {len(report.unlinked_doubts)}")
        for d in report.unlinked_doubts:
            print(f"  - {d}")
    return 0


def cmd_standard_check(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    report = standard_check(vault)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return 0
    print(
        f"vault: {report.vault} ({report.kind}, quiron.toml {'yes' if report.config_present else 'no'}, "
        f"quiron {report.quiron_version or 'unknown'})"
    )
    print(f"notes scanned: {report.notes_scanned}")
    counts = ", ".join(f"{k}={v}" for k, v in sorted(report.status_counts.items()))
    print(f"statuses: {counts or 'none'}")
    for f in report.status_findings:
        target = f" -> {f.canonical}" if f.canonical else ""
        print(f"  - [{f.issue}] {f.path}: {f.raw!r}{target}")
    upgrade = " (needs upgrade)" if report.knowledge_needs_upgrade else ""
    print(f"knowledge.json schema: {report.knowledge_schema}{upgrade}")
    print(f"progress.json shape: {report.progress_shape}")
    if report.progress_core:
        for k, v in report.progress_core.items():
            text = str(v) if v is not None else "-"
            print(f"  {k}: {text[:80]}")
    print(f"open todos: {report.todo_total} in {len(report.todos)} files")
    for rel_dir, missing in report.commands_missing.items():
        extra = report.commands_extra.get(rel_dir, [])
        print(f"{rel_dir}: missing {missing or '-'}, extra {extra or '-'}")
    print(f"clean: {report.clean}")
    return 0


def cmd_vaults(args: argparse.Namespace) -> int:
    from . import registry

    if args.action == "add":
        if not args.path:
            raise QuironError("USAGE", "vaults add needs a path", exit_code=2)
        e = registry.add_vault(Path(args.path), name=args.name, kind=args.kind)
        print(f"registered {e.name} ({e.kind}) -> {e.path}")
    elif args.action == "remove":
        if not args.name:
            raise QuironError("USAGE", "vaults remove needs --name", exit_code=2)
        ok = registry.remove_vault(args.name)
        print("removed" if ok else f"not registered: {args.name}")
        return 0 if ok else 1
    else:
        entries = registry.load_registry()
        if args.json:
            print(json.dumps([{"name": e.name, "path": str(e.path), "kind": e.kind} for e in entries], indent=2))
        else:
            for e in entries:
                print(f"{e.name:24} {e.kind:11} {e.path}")
            if not entries:
                print(f"no vaults registered ({registry.registry_path()})")
    return 0


def cmd_upgrade(args: argparse.Namespace) -> int:
    from .migrations import upgrade
    from .registry import resolve_targets

    from .registry import load_registry

    registered = {e.name for e in load_registry()}
    reports = []
    for entry in resolve_targets(args.vault, args.all):
        reports.append(
            upgrade(
                entry.path,
                name=entry.name,
                kind=entry.kind if entry.name in registered else None,
                apply=args.apply,
                allow_dirty=args.allow_dirty,
                target=args.to,
            )
        )
    syncs = {}
    if not args.no_templates:
        from . import template_sync
        from .migrate import _record_quiron_version

        for entry in resolve_targets(args.vault, args.all):
            v = Vault(root=entry.path.resolve())
            sync = template_sync.plan(v)
            if args.apply and sync.changes():
                template_sync.apply(v, sync)
                _record_quiron_version(v.root)
            syncs[entry.name] = sync
    if args.json:
        print(json.dumps([r.to_dict() | ({"templates": syncs[r.vault].to_dict()} if r.vault in syncs else {})
                          for r in reports], ensure_ascii=False, indent=2))
    else:
        for r in reports:
            mode = "applied" if r.applied else ("dry-run" if not args.apply else "skipped")
            print(f"== {r.vault}: v{r.from_version} -> v{r.to_version} [{mode}]")
            for st in r.steps:
                print(f"  {st.number:03d} {st.name}: {st.notes[0] if st.notes else ''}")
                if args.verbose:
                    for n in st.notes[1:]:
                        print(f"      {n}")
            print(f"  files: {len(r.files)}")
            if r.skipped_reason:
                print(f"  {r.skipped_reason}")
            for b in r.blocked_dirty:
                print(f"    dirty: {b}")
            if r.vault in syncs:
                _print_sync(r.vault, syncs[r.vault], args.apply)
        if not args.apply:
            print("dry-run: nothing written; pass --apply")
    return 1 if args.apply and any(r.skipped_reason and r.files for r in reports) else 0


def cmd_review(args: argparse.Namespace) -> int:
    from . import review

    if args.all:
        if args.action != "next":
            raise QuironError("USAGE", "--all works with `review next` only", exit_code=2)
        per_vault = []
        for name, v, k in _targets(args):
            if k is None:
                continue
            per_vault.append([{"vault": name, "vault_path": str(v.root), **asdict(i)}
                              for i in review.next_items(v, n=args.n, voice=args.voice, knowledge=k)])
        merged = []
        while any(per_vault) and len(merged) < args.n:
            for bucket in per_vault:
                if bucket and len(merged) < args.n:
                    merged.append(bucket.pop(0))
        if args.json:
            print(json.dumps(merged, ensure_ascii=False, indent=2))
        else:
            for i in merged:
                print(f"[{i['vault']}] [{i['kind']}/{i['mode']}] {i['slug']} — {i['title']}")
        return 0
    if not args.vault:
        raise QuironError("USAGE", "pass --vault (or --all with next)", exit_code=2)
    vault = Vault(root=Path(args.vault).resolve())
    if args.action == "next":
        items = review.next_items(vault, n=args.n, voice=args.voice)
        if args.json:
            print(json.dumps([asdict(i) for i in items], ensure_ascii=False, indent=2))
        else:
            for i in items:
                print(f"[{i.kind}/{i.mode}] {i.slug} — {i.title} (seeds: {len(i.seed_cards)})")
            if not items:
                print("nothing due")
        return 0
    if args.action == "grade":
        if not args.slug or args.rating is None or not args.question:
            raise QuironError("USAGE", "grade needs --slug --rating --question", exit_code=2)
        r = review.grade(
            vault, args.slug, args.rating, args.mode, args.question,
            answer=args.answer or "", grader=args.grader,
            operation_id=args.operation_id, duration_ms=args.duration_ms,
            seed_card=args.seed_card, note=args.note,
        )
        out = asdict(r)
        print(json.dumps(out, ensure_ascii=False) if args.json else
              f"{r.slug}: rating {r.rating} -> due {r.due}" + ("" if r.changed else " (already recorded)")
              + (" · doubt opened" if r.doubt_opened else "")
              + (f" · evidence {r.evidence_added}" if r.evidence_added else ""))
        return 0
    if args.action == "import":
        from .migrations import Workspace, m004_srs

        ws = Workspace(vault)
        notes = m004_srs.run(ws)
        changes = ws.changed()
        if args.apply and changes:
            with vault_lock(vault):
                for rel, text in changes.items():
                    vault.write_text(vault.path(rel), text)
        for n in notes:
            print(n)
        print(f"{len(changes)} files " + ("written" if args.apply else "would change (dry-run; --apply)"))
        return 0
    if args.action == "rebuild":
        res = review.rebuild_all(vault, apply=args.apply)
        print(json.dumps(res) if args.json else f"{res['changed']} concepts differ from log" + (" (rewritten)" if args.apply else " (dry-run)"))
        return 0
    st = review.stats(vault)
    if args.json:
        print(json.dumps(st.to_dict(), indent=2))
    else:
        print(f"eligible {st.eligible} · scheduled {st.scheduled} · due {st.due_now} · new {st.new}")
        print(f"reviews {st.reviews_total} (today {st.reviews_today}) · avg retrievability {st.avg_retrievability}")
    return 0


def _targets(args: argparse.Namespace):
    """(name, Vault, Knowledge|None) for --vault or --all."""
    from .registry import resolve_targets

    out = []
    for e in resolve_targets(getattr(args, "vault", None), getattr(args, "all", False)):
        v = Vault(root=e.path.resolve())
        out.append((e.name, v, load_knowledge(v)))
    return out


def cmd_todos(args: argparse.Namespace) -> int:
    from .notes import index_notes

    rows = []
    for name, v, k in _targets(args):
        for n in index_notes(v, k):
            for t in n.todos:
                rows.append({"vault": name, "path": t.path, "line": t.line, "text": t.text, "status": n.status})
            if args.work and n.status in ("planned", "active", "on-hold") and not n.todos:
                rows.append({"vault": name, "path": n.path, "line": 0, "text": f"[{n.status}] {n.title}", "status": n.status})
    if args.query:
        q = args.query.lower()
        rows = [r for r in rows if q in r["text"].lower() or q in r["path"].lower()]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    current = None
    for r in rows:
        if (r["vault"], r["path"]) != current:
            current = (r["vault"], r["path"])
            print()
            print(f"{r['vault']} · {r['path']}" + (f" [{r['status']}]" if r["status"] else ""))
        print(f"  {r['line']:>4}  {r['text']}")
    print(f"{len(rows)} open")
    return 0


def cmd_find(args: argparse.Namespace) -> int:
    from .find import find
    from .notes import index_notes

    rows = []
    for name, v, k in _targets(args):
        for n in find(index_notes(v, k), args.query):
            rows.append({"vault": name, "path": n.path, "title": n.title, "status": n.status,
                         "tags": n.tags, "todos": len(n.todos), "doubts": n.open_doubts, "due": n.due})
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows[: args.limit]:
            extra = " ".join(f"{k}={r[k]}" for k in ("status", "todos", "doubts", "due") if r[k])
            print(f"{r['vault']} · {r['path']}  {extra}")
        print(f"{len(rows)} notes")
    return 0


def cmd_lint(args: argparse.Namespace) -> int:
    from . import lint
    from .notes import index_notes

    rows = []
    for name, v, k in _targets(args):
        for f in lint.run(index_notes(v, k), k):
            rows.append({"vault": name, **f.to_dict()})
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for r in rows:
            print(f"[{r['kind']}] {r['vault']} · {r['subject']}: {r['detail']}")
        print(f"{len(rows)} candidates (run /quiron-lint for the LLM pass)")
    return 0


def cmd_overview(args: argparse.Namespace) -> int:
    from . import review as review_mod
    from .notes import index_notes
    from .progress import read_progress

    rows = []
    for name, v, k in _targets(args):
        core, _ = read_progress(v)
        st = review_mod.stats(v, knowledge=k) if k and k.concepts else None
        notes = index_notes(v, k)
        rows.append({
            "vault": name,
            "next_up": core.next_up if core else None,
            "due": st.due_now if st else 0,
            "new": st.new if st else 0,
            "open_doubts": sum(1 for c in (k.concepts if k else []) for d in c.doubts if d.status == "open"),
            "todos": sum(len(n.todos) for n in notes),
            "active": sum(1 for n in notes if n.status == "active"),
        })
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    for r in rows:
        print(f"{r['vault']}: {r['due']} due · {r['new']} new · {r['open_doubts']} doubts · "
              f"{r['todos']} todos · {r['active']} active")
        if r["next_up"]:
            print(f"   next: {r['next_up'][:100]}")
    return 0


def cmd_council(args: argparse.Namespace) -> int:
    from . import council

    vault = Vault(root=Path(args.vault).resolve())
    if args.action == "candidates":
        rows = [c.to_dict() for c in council.candidates(vault)]
        if args.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
        else:
            for r in rows:
                print(f"{r['note']}  ({len(r['concepts'])} concepts, min stability {r['min_stability']}d, "
                      f"{r['good_reviews']}+ good reviews)")
            print(f"{len(rows)} candidates")
        return 0
    if not args.note or not args.verdict or not args.reasons:
        raise QuironError("USAGE", "record needs --note --verdict --reasons", exit_code=2)
    out = council.record(vault, args.note, args.verdict, args.reasons,
                         [m for m in (args.members or "").split(",") if m],
                         operation_id=args.operation_id)
    print(json.dumps(out) if args.json else f"{out['note']}: {out['verdict']}"
          + (" (status -> solid)" if out["status_changed"] else ""))
    return 0


def cmd_maintain(args: argparse.Namespace) -> int:
    from . import maintain

    reports = [maintain.run(name, v, apply=args.apply) for name, v, _ in _targets(args)]
    if args.json:
        print(json.dumps([r.to_dict() for r in reports], ensure_ascii=False, indent=2, default=str))
        return 0
    for r in reports:
        print(f"== {r.vault}")
        for a in r.actions:
            print(f"  done: {a}")
        for t in r.todo_for_human:
            print(f"  you:  {t}")
        if r.report_path:
            print(f"  report: {r.report_path}")
    if not args.apply:
        print("dry-run: measured only; --apply runs safe fixes and writes reports")
    return 0


def _print_sync(name: str, sync, applied: bool) -> None:
    from collections import Counter

    counts = Counter(a.action for a in sync.actions)
    shown = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    print(f"  templates [{'applied' if applied else 'dry-run'}]: {shown}")
    for line in sync.summary():
        print(f"    {line}")
    if sync.conflicts():
        print("    conflicts: your edited file was left as is; the new template is next to it as *.quiron-new.")
        print(f"    merge, then: quiron sync --vault {name} --resolved <path>  (or --accept / --pin)")


def cmd_sync(args: argparse.Namespace) -> int:
    from . import template_sync

    rc = 0
    for name, v, _ in _targets(args):
        if args.accept or args.resolved or args.pin:
            for how, paths in (("accept", args.accept), ("resolved", args.resolved), ("pin", args.pin)):
                if paths:
                    done = template_sync.resolve(v, paths, how)
                    print(f"{name}: {how} {', '.join(done)}")
            continue
        sync = template_sync.plan(v)
        if args.apply and sync.changes():
            template_sync.apply(v, sync)
            from .migrate import _record_quiron_version

            _record_quiron_version(v.root)
        if args.json:
            print(json.dumps(sync.to_dict(), ensure_ascii=False))
        else:
            print(f"== {name}")
            _print_sync(name, sync, args.apply)
            pending = template_sync.pending_new_files(v)
            if pending:
                print(f"    pending *.quiron-new: {len(pending)}")
        if sync.conflicts():
            rc = 1
    if not args.apply and not (args.accept or args.resolved or args.pin):
        print("dry-run: nothing written; pass --apply")
    return rc


def cmd_migrate(args: argparse.Namespace) -> int:
    vault_path = Path(args.vault).resolve()
    is_existing = vault_path.exists() and any(vault_path.iterdir())
    if args.dry_run is None:
        dry_run = (
            is_existing  # existing vault: safe by default; new vault: nothing to lose
        )
    else:
        dry_run = args.dry_run.lower() != "false"

    answers = {
        "subject_expertise": args.subject_expertise,
        "deck_path": args.deck_path,
        "topic_notes_path": args.topic_notes_path,
        "resync_command": args.resync_command,
        "domain_framing": args.domain_framing,
        "voice_lang": args.voice_lang,
        "vault_kind": args.vault_kind,
    }
    report = run_migrate(
        vault_path,
        answers,
        dry_run=dry_run,
        deck=args.deck,
        templates_only=args.templates_only,
    )

    if args.json:
        result = {
            "status": "dry_run" if dry_run else "ok",
            "changes": report.copier_output,
            "conflicts": report.conflicts,
        }
        if report.seed_report is not None:
            result["seed"] = asdict(report.seed_report)
        if report.doctor_report is not None:
            result["doctor"] = asdict(report.doctor_report)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if dry_run:
        print("dry run — nothing written (pass --dry-run=false to apply)")
        return 0

    if report.seed_report:
        sr = report.seed_report
        print(
            f"concepts: {sr.concepts_created} created, {sr.concepts_refreshed} refreshed"
        )
    if report.doctor_report:
        dr = report.doctor_report
        print(
            f"doctor: {dr.concept_count} concepts, {len(dr.dangling_refs)} dangling refs, "
            f"{len(dr.orphaned_concepts)} orphaned, {len(dr.unlinked_doubts)} unlinked doubts"
        )
    return 0


@_locked_command
def cmd_evidence(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    knowledge = load_knowledge(vault) or Knowledge()
    evidence = validate_record(
        {
            "card_path": args.card,
            "kind": args.kind,
            "ref": args.ref,
            "scope": args.scope,
        },
        EvidenceInput,
        "evidence input",
    )
    op_id = getattr(args, "operation_id", None) or derive_operation_id(
        "evidence.add", evidence.model_dump(mode="json")
    )
    result = add_evidence(
        knowledge,
        card_path=evidence.card_path,
        kind=evidence.kind,
        ref=evidence.ref,
        scope=evidence.scope,
        operation_id=op_id,
    )
    if result.slug is None:
        if args.json:
            print(
                json.dumps(
                    {"status": "skipped", "code": "UNMAPPED_CARD"},
                    ensure_ascii=False,
                )
            )
            return 0
        print("card not mapped to any concept — nothing recorded")
        return 0
    save_knowledge(vault, knowledge)
    if result.changed:
        append_events(
            vault,
            [
                make_event(
                    "evidence_added",
                    op_id,
                    evidence.card_path,
                    slug=result.slug,
                    kind=evidence.kind,
                    ref=evidence.ref,
                )
            ],
        )
    if args.json:
        print(
            json.dumps(
                {
                    "status": "ok",
                    "slug": result.slug,
                    "concept_title": result.concept_title,
                    "kind": evidence.kind,
                },
                ensure_ascii=False,
            )
        )
        return 0
    print(f"{result.slug}: {args.kind} evidence added ({result.concept_title})")
    return 0


def cmd_next(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    knowledge = load_knowledge(vault) or Knowledge()
    result = nextup.candidates(knowledge)

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "slug": c.slug,
                        "title": c.title,
                        "reason": c.reason,
                        "detail": c.detail,
                    }
                    for c in result
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    symbol = {
        "open_doubt": "⚠",
        "unblocked": "←",
        "coverage_gap": "✗",
        "no_explained": "•",
    }
    for i, c in enumerate(result, start=1):
        row = f"{i}. {c.title} {symbol[c.reason]} {c.reason}"
        if c.detail:
            row += f" {c.detail}"
        print(row)
    if not result:
        print("no candidates — nothing has an open signal right now")
    return 0


def cmd_sources(args: argparse.Namespace) -> int:
    vault = Vault(root=Path(args.vault).resolve())
    knowledge = load_knowledge(vault) or Knowledge()
    rows = sources.yield_by_source(knowledge)

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "ref": r.ref,
                        "concept_count": r.concept_count,
                        "explained_count": r.explained_count,
                        "applied_count": r.applied_count,
                    }
                    for r in rows
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    for r in rows:
        print(
            f"{r.ref}  {r.concept_count} conceptos "
            f"· {r.explained_count} explicados "
            f"· {r.applied_count} aplicados"
        )
    if not rows:
        print("no sources recorded yet")
    return 0


def build_parser() -> argparse.ArgumentParser:
    from . import __version__

    p = argparse.ArgumentParser(prog="quiron")
    p.add_argument("--version", action="version", version=f"quiron {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("capture-scan")
    sp.add_argument("--vault", required=True, help="path to the Obsidian vault root")
    sp.set_defaults(func=cmd_capture_scan)

    for name, fn in (
        ("today", cmd_today),
        ("seed", cmd_seed),
    ):
        sp = sub.add_parser(name)
        sp.add_argument(
            "--vault", required=True, help="path to the Obsidian vault root"
        )
        sp.add_argument(
            "--deck",
            default="karpathy",
            help="live quiz-bank deck folder under 04-Quiz-Bank/",
        )
        sp.set_defaults(func=fn)

    sp = sub.add_parser("doctor")
    sp.add_argument("--vault", required=True)
    sp.add_argument(
        "--deck",
        default="karpathy",
        help="live quiz-bank deck folder under 04-Quiz-Bank/",
    )
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser(
        "standard-check", help="read-only report of drift from the quiron standard"
    )
    sp.add_argument("--vault", required=True)
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_standard_check)

    sp = sub.add_parser("vaults", help="manage the registry of vaults (~/.quiron/vaults.toml)")
    sp.add_argument("action", choices=["list", "add", "remove"], nargs="?", default="list")
    sp.add_argument("path", nargs="?")
    sp.add_argument("--name")
    sp.add_argument("--kind", default="curriculum", choices=["curriculum", "course", "interview", "project"])
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_vaults)

    sp = sub.add_parser("upgrade", help="run numbered standard migrations on one or all vaults")
    target = sp.add_mutually_exclusive_group(required=True)
    target.add_argument("--vault", help="path or registered name")
    target.add_argument("--all", action="store_true", help="every registered vault")
    sp.add_argument("--apply", action="store_true", help="write changes (default: dry-run)")
    sp.add_argument("--allow-dirty", action="store_true", help="write even over uncommitted files")
    sp.add_argument("--to", type=int, help="stop at this migration number")
    sp.add_argument("--no-templates", action="store_true", help="skip the template sync phase")
    sp.add_argument("--verbose", "-v", action="store_true")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_upgrade)

    sp = sub.add_parser("review", help="native recall: next / grade / stats / rebuild")
    sp.add_argument("action", choices=["next", "grade", "stats", "rebuild", "import"])
    sp.add_argument("--vault")
    sp.add_argument("--all", action="store_true", help="next: interleave across registered vaults")
    sp.add_argument("--n", type=int, default=5)
    sp.add_argument("--voice", action="store_true", help="next: prefer explain mode")
    sp.add_argument("--slug")
    sp.add_argument("--rating", type=int, choices=[1, 2, 3, 4])
    sp.add_argument("--mode", default="recall", choices=["recall", "why", "apply", "explain", "voice"])
    sp.add_argument("--question")
    sp.add_argument("--answer")
    sp.add_argument("--grader", default="llm", choices=["self", "llm", "council"])
    sp.add_argument("--operation-id")
    sp.add_argument("--duration-ms", type=int)
    sp.add_argument("--seed-card")
    sp.add_argument("--note")
    sp.add_argument("--apply", action="store_true", help="rebuild/import: write changes")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_review)

    def _target(sp):
        g = sp.add_mutually_exclusive_group(required=True)
        g.add_argument("--vault", help="path or registered name")
        g.add_argument("--all", action="store_true", help="every registered vault")
        sp.add_argument("--json", action="store_true")

    sp = sub.add_parser("todos", help="open - [ ] items (and work notes) across vaults")
    _target(sp)
    sp.add_argument("--work", action="store_true", help="also list planned/active/on-hold notes")
    sp.add_argument("query", nargs="?")
    sp.set_defaults(func=cmd_todos)

    sp = sub.add_parser("find", help='filter notes: "status:learning tag:rl doubts:>0 words"')
    _target(sp)
    sp.add_argument("query")
    sp.add_argument("--limit", type=int, default=50)
    sp.set_defaults(func=cmd_find)

    sp = sub.add_parser("lint", help="candidates for the semantic lint pass")
    _target(sp)
    sp.set_defaults(func=cmd_lint)

    sp = sub.add_parser("overview", help="one line per vault: due, doubts, todos, next up")
    _target(sp)
    sp.set_defaults(func=cmd_overview)

    sp = sub.add_parser("sync", help="sync packaged templates into vaults (safe 3-way)")
    _target(sp)
    sp.add_argument("--apply", action="store_true")
    sp.add_argument("--accept", nargs="+", metavar="PATH", help="take the .quiron-new version")
    sp.add_argument("--resolved", nargs="+", metavar="PATH", help="I merged it; keep mine as the new baseline")
    sp.add_argument("--pin", nargs="+", metavar="PATH", help="never sync this file again")
    sp.set_defaults(func=cmd_sync)

    sp = sub.add_parser("council", help="council gate: candidates for solid / record a verdict")
    sp.add_argument("action", choices=["candidates", "record"])
    sp.add_argument("--vault", required=True)
    sp.add_argument("--note")
    sp.add_argument("--verdict", choices=["promote", "hold"])
    sp.add_argument("--reasons")
    sp.add_argument("--members", help="comma-separated model names that sat on the council")
    sp.add_argument("--operation-id")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_council)

    sp = sub.add_parser("maintain", help="nightly loop: safe fixes + report per vault")
    _target(sp)
    sp.add_argument("--apply", action="store_true")
    sp.set_defaults(func=cmd_maintain)

    sp = sub.add_parser("inbox")
    sp.add_argument("--vault", required=True)
    sp.add_argument(
        "--apply", required=True, help="path to a JSON list of classified proposals"
    )
    sp.add_argument("--operation-id", help="stable key used to make a retry idempotent")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_inbox)

    sp = sub.add_parser("cards")
    sp.add_argument("--vault", required=True)
    sp.add_argument(
        "--deck",
        default="karpathy",
        help="live quiz-bank deck folder under 04-Quiz-Bank/ (used by --audit)",
    )
    actions = sp.add_mutually_exclusive_group()
    actions.add_argument(
        "--decide", action="store_true", help="interactive retention-decision walker"
    )
    actions.add_argument(
        "--list-gaps", action="store_true", help="list needed-but-empty concepts"
    )
    actions.add_argument(
        "--list-undecided",
        action="store_true",
        help="list concepts with no retention decision yet, non-interactively",
    )
    actions.add_argument(
        "--audit",
        action="store_true",
        help="read-only card-quality report (layers 1+2)",
    )
    actions.add_argument(
        "--record-review",
        metavar="FILE",
        help="apply a JSON list of ReviewProposal after harvard-reviewer ran",
    )
    actions.add_argument(
        "--set-policy",
        metavar="FILE",
        help="apply a JSON list of PolicyDecision — non-interactive counterpart to --decide, for a skill/agent to drive",
    )
    sp.add_argument("--operation-id", help="stable key used to make a retry idempotent")
    sp.add_argument(
        "--json",
        action="store_true",
        help="print machine-readable JSON instead of a text summary",
    )
    sp.set_defaults(func=cmd_cards)

    sp = sub.add_parser("evidence")
    sp.add_argument("--vault", required=True)
    sp.add_argument(
        "--add",
        action="store_true",
        required=True,
        help="only action today; explicit flag leaves room for --list later",
    )
    sp.add_argument(
        "--card", required=True, help="card path relative to the vault root"
    )
    sp.add_argument(
        "--kind", required=True, choices=["encountered", "explained", "applied"]
    )
    sp.add_argument("--ref", required=True)
    sp.add_argument("--scope")
    sp.add_argument("--operation-id", help="stable key used to make a retry idempotent")
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_evidence)

    sp = sub.add_parser("migrate")
    sp.add_argument(
        "--vault",
        required=True,
        help="path to the Obsidian vault root (created if missing)",
    )
    sp.add_argument(
        "--deck",
        default="karpathy",
        help="live quiz-bank deck folder under 04-Quiz-Bank/",
    )
    sp.add_argument("--subject-expertise", default=None, dest="subject_expertise")
    sp.add_argument("--deck-path", default=None, dest="deck_path")
    sp.add_argument(
        "--topic-notes-path", default=None, dest="topic_notes_path"
    )
    sp.add_argument(
        "--resync-command",
        default=None,
        dest="resync_command",
    )
    sp.add_argument(
        "--domain-framing",
        default=None,
        dest="domain_framing",
    )
    sp.add_argument(
        "--vault-kind",
        choices=["curriculum", "course", "interview", "project"],
        default=None,
    )
    sp.add_argument(
        "--voice-lang",
        choices=["en", "es"],
        default=None,
        dest="voice_lang",
        help="language the /talk, /explain and /drill voice commands speak",
    )
    sp.add_argument(
        "--dry-run",
        nargs="?",
        const="true",
        default=None,
        help="report what would change without writing; defaults to on for an "
        "existing vault (has 00-Meta/knowledge.json already) and off for a new "
        "one. Pass --dry-run=false to force apply.",
    )
    sp.add_argument(
        "--templates-only",
        action="store_true",
        help="update prompt plumbing without seeding knowledge or running doctor",
    )
    sp.add_argument("--json", action="store_true")
    sp.set_defaults(func=cmd_migrate)

    for name, fn in (("next", cmd_next), ("sources", cmd_sources)):
        sp = sub.add_parser(name)
        sp.add_argument("--vault", required=True)
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(func=fn)

    return p


VOICE_COMMANDS = {"say": "say", "answer": "answer", "voice-server": "server"}


def run_voice(command: str, rest: list[str]) -> int:
    """Delegate to the optional quiron-voice package; core never imports torch."""
    try:
        from quiron_voice.cli import main as voice_main
    except ImportError:
        print(
            "quiron voice is not installed. From the quiron repo run:\n"
            "  uv tool install './packages/quiron-voice[all]'\n"
            "or, inside the repo: uv sync --package quiron-voice --extra all",
            file=sys.stderr,
        )
        return 2
    return voice_main([VOICE_COMMANDS[command], *rest])


def main(argv: list[str] | None = None) -> int:
    # Windows consoles default to cp1252, which can't encode em dashes or
    # the emoji tier markers `today` prints — force UTF-8 regardless of
    # locale, matching every other read/write in this codebase.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            reconfigure(encoding="utf-8")

    raw = list(sys.argv[1:] if argv is None else argv)
    if raw and raw[0] in VOICE_COMMANDS:
        return run_voice(raw[0], raw[1:])

    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except QuironError as exc:
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {"status": "error", **exc.as_dict()},
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
