Semantic lint of this vault (LLM-Wiki style). Quiron finds cheap candidates;
you judge them.

1. Run `uv run --directory C:\SANTIAGO\quiron quiron lint --vault <this vault> --json`.
2. For each candidate, read the listed notes and decide:
   - `duplicate_concepts`: same idea twice? contradictory definitions? If they
     disagree, that's a doubt; if identical, propose merging (do not merge).
   - `solid_with_open_doubts`: is the doubt really still open? Otherwise propose
     resolving it; if open, the note is not `solid` → propose `learning`.
   - `done_with_open_todos`: todos stale or status wrong?
   - `orphan_note`: suggest `quiron seed` or headings that should be concepts.
   - `strong_unexplained`: suggest an `explain` review (`/quiz-me`).
3. Also skim the candidate notes for claims that contradict each other or
   look low-confidence (no source, hedged, "creo que").
4. Report a short table: finding · evidence (quote + path) · proposed action.
   Record each real contradiction or doubt as a capture
   (`> [!duda] ...` in today's daily log) so `quiron capture-scan` picks it up.
   Never edit notes without the user's OK.
