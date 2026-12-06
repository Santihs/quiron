---
name: quiron-cards-audit
description: Run quiron's card-quality audit (layers 1 and 2 — static checks plus the recall-lapses cross-signal from reviews.jsonl), dispatch quiz-reviewer only on the cards it flags, apply the fixes, and persist the reviewer's verdicts back into knowledge.json. Trigger on "/quiron-cards-audit", "audit the cards", "audita las tarjetas", "check card quality", or when quiron today reports suspect cards.
---

# quiron-cards-audit

{% include "_shared/skills/quiron-cards-audit.md" %}
