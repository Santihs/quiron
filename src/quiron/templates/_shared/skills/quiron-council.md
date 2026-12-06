LLM council (Karpathy's llm-council pattern) gating `solid` promotions.
Costly (~5-8x one answer): run it once per batch, only on Quiron's candidates.

Q = `uv run --directory C:\SANTIAGO\quiron quiron council`, vault = this vault's root.

1. `Q candidates --vault <vault> --json`. Empty → say so and stop.
2. For each candidate note (read it and its concepts' evidence):
   - **Stage 1 — answers.** Dispatch 3 subagents in parallel (different models
     where available, e.g. haiku, sonnet, opus). Each gets only the note path
     and the question: "Is this note's content correct and complete enough to
     call it mastered? List concrete errors or gaps." No identities.
   - **Stage 2 — anonymous peer review.** Label the three answers A/B/C (shuffled)
     and give all three to each member: "Rank A/B/C by accuracy and insight; say
     what each missed." Members don't know which answer is theirs.
   - **Stage 3 — chairman.** One strong model gets answers + rankings and returns
     `promote` or `hold` with 1-3 reasons (hold if any real error survived review).
3. Record it: `Q record --vault <vault> --note <path> --verdict <promote|hold>
   --reasons "<reasons>" --members "<m1,m2,m3,chair>" --json`.
   `promote` sets the note's `status: solid`; `hold` reasons that are real
   gaps should also be captured as doubts (`> [!duda] ...` in today's log).
4. Summarise verdicts in a short table. Never promote without step 3.
