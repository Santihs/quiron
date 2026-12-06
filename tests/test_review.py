import json
from datetime import datetime, timedelta, timezone

import pytest

from quiron import review, srs
from quiron.cli import main
from quiron.migrations import Workspace, m004_srs
from quiron.schema import CardRef, Concept, Knowledge
from quiron.srs_import import parse_entries, strip_comments
from quiron.vault import Vault

T0 = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)


def _write(root, rel, text):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _card(root, name, q, a):
    _write(root, f"04-Quiz-Bank/k/{name}.md", f"---\nnoteId: 1\n---\n{q}\n\n---\n\n{a}\n\nRef: `x`\n")
    return f"04-Quiz-Bank/k/{name}.md"


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "v"
    concepts = []
    words = ["determinante", "subespacio", "autovector", "gradiente", "entropia"]
    for i, topic in enumerate(["A", "A", "A", "B", "C"]):
        path = _card(root, f"c{i}", f"Que significa {words[i]} en algebra lineal?", f"Respuesta {i}")
        concepts.append(
            Concept(slug=f"c{i}", title=f"C{i}", unit="u", notes_ref=f"02-Topics/{topic}.md",
                    card_refs=[CardRef(path=path)])
        )
    concepts.append(Concept(slug="declined", title="D", unit="u", card_policy="declined",
                            card_refs=[CardRef(path=concepts[0].card_refs[0].path)]))
    concepts.append(Concept(slug="unseen", title="U", unit="u"))
    _write(root, "00-Meta/knowledge.json", Knowledge(concepts=concepts).model_dump_json(indent=2))
    _write(root, "quiron.toml", "[srs]\nnew_per_day = 3\nmax_reviews_per_day = 4\n")
    return Vault(root=root)


def test_srs_rebuild_matches_incremental():
    s = srs.review(None, 3, T0)
    s = srs.review(s, 1, T0 + timedelta(days=3))
    s = srs.review(s, 4, T0 + timedelta(days=5))
    events = [
        {"type": "review", "rating": r, "at": (T0 + timedelta(days=d)).isoformat()}
        for r, d in [(4, 5), (3, 0), (1, 3)]
    ]
    assert srs.rebuild(events) == s
    assert 0 < srs.retrievability(s, T0 + timedelta(days=6)) <= 1
    with pytest.raises(ValueError):
        srs.review(None, 5, T0)


def test_queue_new_limit_interleave_and_seeds(vault):
    items = review.next_items(vault, n=10, now=T0)
    slugs = [i.slug for i in items]
    assert len(items) == 3  # new_per_day
    assert "declined" not in slugs and "unseen" not in slugs
    assert [i.notes_ref for i in items] == ["02-Topics/A.md", "02-Topics/B.md", "02-Topics/C.md"]
    assert items[0].seed_cards[0]["answer"] == "Respuesta 0"  # Ref: line stripped
    assert all(i.mode == "recall" for i in items)
    assert review.next_items(vault, n=10, voice=True, now=T0)[0].mode == "explain"


def test_grade_updates_state_and_is_idempotent(vault):
    r = review.grade(vault, "c0", 3, "recall", "Q?", answer="A", operation_id="op1", now=T0)
    assert r.changed and r.due == (T0 + timedelta(days=2)).isoformat()
    again = review.grade(vault, "c0", 3, "recall", "Q?", operation_id="op1", now=T0)
    assert not again.changed
    assert len(review.load_reviews(vault)) == 1
    k = review.load_knowledge(vault)
    assert next(c for c in k.concepts if c.slug == "c0").srs is not None
    # not due now -> excluded; due after 2 days with mode rotated
    assert "c0" not in [i.slug for i in review.next_items(vault, n=10, now=T0)]
    later = review.next_items(vault, n=10, now=T0 + timedelta(days=3))
    c0 = next(i for i in later if i.slug == "c0")
    assert c0.kind == "due" and c0.mode == "why"


def test_fail_opens_doubt_and_explain_adds_evidence(vault):
    r1 = review.grade(vault, "c1", 1, "recall", "Define X", operation_id="a", now=T0)
    r2 = review.grade(vault, "c2", 4, "explain", "Explain Y", operation_id="b", now=T0)
    r3 = review.grade(vault, "c3", 3, "apply", "Use Z", operation_id="c", now=T0)
    assert r1.doubt_opened and r2.evidence_added == "explained" and r3.evidence_added == "applied"
    k = review.load_knowledge(vault)
    by = {c.slug: c for c in k.concepts}
    assert by["c1"].doubts[0].question == "[recall fail] Define X"
    assert by["c2"].understanding == "explained"
    assert by["c2"].evidence[0].ref.startswith("00-Meta/reviews.jsonl#")
    st = review.stats(vault, now=T0)
    assert st.reviews_today == 3 and st.lapses_by_slug == {"c1": 1}


def test_daily_review_budget(vault):
    for i, slug in enumerate(["c0", "c1", "c2", "c3"]):
        review.grade(vault, slug, 3, "recall", "q", operation_id=str(i), now=T0)
    assert review.next_items(vault, n=10, now=T0) == []


def test_grade_errors(vault):
    from quiron.errors import QuironError

    with pytest.raises(QuironError):
        review.grade(vault, "nope", 3, "recall", "q", now=T0)
    with pytest.raises(QuironError):
        review.grade(vault, "c0", 3, "recall", "  ", now=T0)


def test_rebuild_all_restores_cache(vault):
    review.grade(vault, "c0", 3, "recall", "q", operation_id="x", now=T0)
    k = review.load_knowledge(vault)
    for c in k.concepts:
        c.srs = None
    review.save_knowledge(vault, k)
    assert review.rebuild_all(vault, apply=True)["changed"] == 1
    assert review.load_knowledge(vault).concepts[0].srs is not None


def test_parse_and_strip_srs_comments():
    text = (
        "## Q: Que es el concepto numero 1 del tema A?\n**A:** x\n\n"
        "<!-- srs: ease=2.3 interval=4 due=2026-07-13 lapses=1 last_seen=2026-07-09 -->\n\n---\n\n"
        "## Q: otra\n**A:** y\n<!-- srs: ease=2.5 interval=1 due=2026-07-28 lapses=0 last_seen=none -->\n"
    )
    entries = parse_entries("f.md", text)
    assert [(e.question[:10], e.last_seen) for e in entries] == [("Que es el ", "2026-07-09"), ("otra", None)]
    assert "srs:" not in strip_comments(text)


def test_m004_imports_and_strips(vault):
    _write(vault.root, "04-Quiz-Bank/old.md",
           "## Q: Que significa subespacio en algebra lineal?\n**A:** x\n"
           "<!-- srs: ease=2.5 interval=10 due=2026-07-20 lapses=0 last_seen=2026-07-10 -->\n")
    ws = Workspace(vault)
    notes = m004_srs.run(ws)
    assert notes[0].startswith("1 srs comments, 1 with history, 1 concepts scheduled, 0 unmapped")
    changes = ws.changed()
    assert "srs:" not in changes["04-Quiz-Bank/old.md"]
    k = Knowledge.model_validate_json(changes["00-Meta/knowledge.json"])
    st = next(c for c in k.concepts if c.slug == "c1").srs
    assert st is not None and st.stability == 10.0
    log = [json.loads(l) for l in changes["00-Meta/reviews.jsonl"].splitlines()]
    assert log[0]["type"] == "srs_import" and srs.rebuild(log) == st


def test_m004_keeps_unmapped_history(vault):
    _write(vault.root, "04-Quiz-Bank/old.md",
           "Q: algo totalmente distinto sin tarjeta\nA: x\n"
           "<!-- srs: ease=2.5 interval=3 due=2026-07-20 lapses=0 last_seen=2026-07-10 -->\n")
    ws = Workspace(vault)
    notes = m004_srs.run(ws)
    assert any("kept comments" in n for n in notes)
    assert "04-Quiz-Bank/old.md" not in ws.changed()


def test_cli_review_flow(vault, capsys):
    root = str(vault.root)
    assert main(["review", "next", "--vault", root, "--json"]) == 0
    items = json.loads(capsys.readouterr().out)
    slug = items[0]["slug"]
    assert main(["review", "grade", "--vault", root, "--slug", slug, "--rating", "3",
                 "--mode", "explain", "--question", "Explica", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["evidence_added"] == "explained"
    assert main(["review", "stats", "--vault", root, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reviews_total"] == 1


def test_append_events_keeps_previous_lines(tmp_path):
    from quiron.history import append_events, load_history, make_event

    v = Vault(root=tmp_path)
    append_events(v, [make_event("a", "1", "s")])
    append_events(v, [make_event("b", "2", "s")])
    assert [e["type"] for e in load_history(v)] == ["a", "b"]
