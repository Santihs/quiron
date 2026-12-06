This is the part of `/quiz-me` shared by every vault. Each vault's command
may add its own extensions (topic choice, saving new questions, card format);
the managed recall section below always wins for scheduling and grading.

---

1. Quiron owns scheduling (FSRS over concepts, log in `00-Meta/reviews.jsonl`). There is no Anki step and no `<!-- srs -->` bookkeeping.
2. Generation first, one question at a time: the user answers before any hint, option or stored answer is shown (answer-before-feedback guardrail).
3. Grade strictly after they answer, then explain only what was missing.

{% include "_shared/commands/quiz-me-evidence.md" %}
