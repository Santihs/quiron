from datetime import date, datetime, timezone

from quiron.recall import cross_check
from quiron.schema import Concept, Evidence, Knowledge, SrsState


def _concept(slug, stability, evidence=()):
    return Concept(
        slug=slug,
        title=slug,
        unit="u",
        evidence=list(evidence),
        srs=None
        if stability is None
        else SrsState(state=2, stability=stability, difficulty=5, due=datetime(2027, 1, 1, tzinfo=timezone.utc)),
    )


def test_strong_recall_without_explanation_is_flagged():
    k = Knowledge(
        concepts=[
            _concept("a", 30.0, [Evidence(kind="encountered", at=date(2026, 1, 1), ref="x")]),
            _concept("b", 30.0, [Evidence(kind="explained", at=date(2026, 1, 1), ref="x")]),
            _concept("c", 5.0),
            _concept("d", None),
        ]
    )
    out = cross_check(k)
    assert [c.concept.slug for c in out] == ["a"]
    assert out[0].stability_days == 30.0
