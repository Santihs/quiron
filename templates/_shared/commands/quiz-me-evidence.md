<!-- quiron:shared-quiz-me-evidence:start -->
## Native recall (managed by quiron — overrides any earlier step about Anki or `<!-- srs -->` comments)

Quiron schedules **concepts** with FSRS. Cards in the quiz bank are seed
material for a fresh question, never something to show. Do not read, write,
or reason about Anki or `<!-- srs: ... -->` comments.

Q = `uv run --directory C:\SANTIAGO\quiron quiron review`, vault = this vault's root.

1. Run `Q next --vault <vault> --n 5 --json` (add `--voice` when the user is
   talking). Empty list → say nothing is due and stop.
2. For each item, in order, one at a time:
   - Write ONE new question for the concept from its `seed_cards`, topic note
     (`notes_ref`) and `open_doubts`, shaped by `mode`:
     `recall` = state/define it · `why` = why is it true / why does it matter ·
     `apply` = small new problem or example · `explain` = explain it as to a
     beginner (Feynman). Don't reuse a seed card's wording.
   - Show only the question. No hints, no options, no seed answer. Wait.
   - After the answer, grade against the seed answer and the topic note:
     1 again = wrong or blank · 2 hard = gist but a key part missing or shaky ·
     3 good = correct with small gaps · 4 easy = correct, precise, fast.
     Then give the missing piece in 1–3 sentences.
   - Record it: `Q grade --vault <vault> --slug <slug> --rating <1-4>
     --mode <mode> --question "<question>" --answer "<their answer, short>"
     --operation-id <slug>-<YYYYMMDDHHMM> --json`.
     Rating 1 opens a doubt; 3–4 on `explain`/`apply` adds evidence — say so.
3. At the end: score per item, which concepts failed, next due dates.
   Never reveal answers before the user tries; never grade for them.
<!-- quiron:shared-quiz-me-evidence:end -->
