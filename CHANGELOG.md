## v0.3.0 (2026-12-06)

### Feat

- **sync**: three-way template sync that never overwrites edits

## v0.2.1 (2026-12-06)

### Fix

- **release**: take notes from CHANGELOG.md and push the tag explicitly

## v0.2.0 (2026-12-06)

### BREAKING CHANGE

- Anki is no longer read; knowledge.json is schema v3.

### Feat

- **release**: versioning with commitizen, release script and workflow
- **cli**: wire vaults, upgrade, review, todos, find, lint, overview, council, maintain
- **council**: council gate for solid notes and nightly maintain loop
- **mcp**: quiron-mcp stdio server over a plain service layer
- **notes**: todos, Inkdrop-style find, overview and lint candidates
- **recall**: native FSRS recall over concepts replaces Anki
- **upgrade**: vault registry and numbered standard migrations
- **standard**: status vocabulary, quiron.toml, progress core, standard-check

### Fix

- **history**: keep earlier lines when appending events

## v0.1.0 (2026-12-04)

### Feat

- **voice**: per-machine speech threshold via QUIRON_VOICE_THRESHOLD
- **migrate**: ship /talk, /explain and /drill voice commands
- **voice**: add quiron-voice workspace package
- **migrate**: add templates-only sync mode
- **migrate**: sync shared quiz evidence
- **today**: automate scan and card audit
- **hardening**: strengthen persisted and Anki boundaries
- **store**: add atomic vault persistence
- **history**: make knowledge writes retry-safe
- **inputs**: validate agent payloads before writes
- **cli**: enforce action and output contracts
- **migrate**: copier-based scaffolder for templates
- **cards**: agent-drivable retention decisions via --set-policy
- **templates**: parametrized reviewer, templates/ as canon
- **seed**: support second vault, scope-cut cards
- **evidence**: next, sources and evidence commands
- **audit**: card-quality audit layers 1+2
- **cards**: coverage gap, retention decision, understand-vs-recall
- capture, seeding and quiron today

### Fix

- **capture**: skip daily-log template in capture scan
- **voice**: lower speech threshold, add --threshold flag
- **voice**: pad and lengthen record beep for USB outputs
- **voice**: real-model smoke tests and warm decoder at load
- **pyright**: silence msvcrt attribute errors on Linux CI
- **migrate**: make templates-only previews accurate
- **next**: block unknown prerequisites
- **integrity**: harden markdown and vault references
- **migrate**: make previews side-effect free

### Refactor

- **templates**: centralize prompts for OpenCode
