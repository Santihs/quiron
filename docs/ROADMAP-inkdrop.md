# Roadmap: Inkdrop-style Quiron

Status: phases A–E implemented on branch `feat/inkdrop-phase-a` (B–E uncommitted). Vaults not yet upgraded.

## Vision

A published tool (`uv tool install quiron`) for me and other users that works
like [Inkdrop](https://www.inkdrop.app/) but is about *knowing*, not only
*storing*: notes with statuses, todos, queries, and an MCP server so any AI
client (Claude Code, OpenCode, voice) can capture, organize, and quiz.

Obsidian stays the editor and storage; Anki stays the scheduler.

## Inkdrop feature map

| Inkdrop feature | Decision | Where |
|---|---|---|
| Note statuses (active/on-hold/done/dropped) | **Copy** (two axes, see below) | Phase A |
| Filtered search (`tag:` `status:` `book:`) | **Copy** as `quiron find` | Phase C |
| Built-in MCP server | **Copy** | Phase D |
| Notebooks, tags, Markdown editor, Vim, Mermaid | Skip: Obsidian has it | — |
| Encrypted sync, mobile apps | Skip: Obsidian Sync / git | — |
| Plugin API | Skip for now | — |

Quiron's edge over Inkdrop: concepts/evidence/doubts model, coverage, quizzes,
Anki scheduling, voice capture.

## Vaults in scope

| Vault | kind | knowledge.json | Notes |
|---|---|---|---|
| karpathy-path | curriculum | schema 2, 252 concepts | mixed status values + template placeholders |
| claude-devtalles | course | **schema 1**, 20 concepts | no note statuses; lessons tree in progress.json |
| achilles | interview | schema 2, 45 concepts | draft/ready statuses |

## Decisions

- **Two status axes.**
  - knowledge notes: `seed → learning → solid`, `dropped`
  - work items: `planned → active → on-hold → done`, `dropped`
  - legacy aliases: `not_started→planned`, `in_progress→active`,
    `draft→learning`, `ready→solid`
- **progress.json common core** `{goal, next_up, streak, hours, last_session, extra}`.
  Phase A reads all three shapes in memory; Phase B rewrites files.
- **Achilles included** (kind=interview).

## Phase A — Standard (read-only)

- [x] `src/quiron/status.py`: vocabulary, aliases, `normalize`, `axis_of`
- [x] `src/quiron/config.py`: optional `quiron.toml` loader (vault name/kind,
      extra aliases, enabled commands)
- [x] `ProgressCore` model + `read_progress()` for the 3 known shapes
- [x] `quiron standard-check --vault X [--json]`: statuses, schema version,
      progress shape, `- [ ]` counts, command drift
- [x] Templates: `progress.json` core, `quiron.toml`, no placeholder statuses
- [x] Tests (`test_status`, `test_config`, `test_standard`) + pyright green
- [x] Run against all 3 vaults; vault git trees stay clean
- [x] DECISIONS.md entries

## Phase B — Quiron updates all vaults (registry + migrations)

- [x] Registry `~/.quiron/vaults.toml` (`quiron vaults add/list/remove`)
- [x] `standard_version` in each vault's `quiron.toml`
- [x] Numbered idempotent steps `src/quiron/migrations/NNN_*.py`:
      001 statuses, 002 progress.json core, 003 knowledge v1→v2
- [x] `quiron upgrade --all` (dry-run) / `--apply`; skip dirty git trees;
      `standard-check` after; undo = `git restore`
- [ ] Copier template sync looped over registry (still per vault: `migrate --templates-only`)

## Phase R — Native recall (Anki removed)

- [x] `srs.py` FSRS adapter (only file importing `fsrs`)
- [x] `00-Meta/reviews.jsonl` log + cached `Concept.srs`; knowledge schema v3
- [x] `quiron review next/grade/stats`: concepts, interleaved, cards as seeds;
      fail → doubt, good explain/apply → evidence
- [x] Replace Anki in recall/audit/today/doctor; delete `ankiconnect.py`
- [x] `/quiz-me` + `/talk` rewritten: answer before feedback (guardrail)
- [x] Migration 004: import `<!-- srs -->` history (49 seen cards), strip Anki plumbing
- [x] Docs: DECISIONS supersedes "Anki owns scheduling"

## Phase C — Inkdrop features

- [x] `quiron todos` across vaults (`- [x]` + work-status notes)
- [x] `quiron find "status:learning tag:rl doubts:>0"`
- [x] `quiron today` / `review next` across all registered vaults
- [x] Semantic lint (contradictions, low-confidence claims), LLM-Wiki style

## Phase D — MCP server

- [x] Tools (13): vaults, overview, find, todos, read_note, search/get concept,
      add_doubt, capture, review_next, grade, review_stats, lint
- [x] stdio server `quiron-mcp` (smoke-tested with MCP client); register per client
- [ ] Publish (`uv tool install`), register in clients, commit

## Phase E — Council + nightly loop

- [x] Council (multi-model, anonymized peer review, chairman) gates `solid`
      promotion and card deletes; batched, not per question
- [x] autoresearch-style nightly maintenance loop over registered vaults
