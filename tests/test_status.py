import pytest

from quiron.status import axis_of
from quiron.status import normalize


@pytest.mark.parametrize("raw", ["seed", "learning", "solid", "planned", "active", "on-hold", "done", "dropped"])
def test_canonical_passes_through(raw):
    assert normalize(raw) == (raw, None)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("not_started", "planned"),
        ("in_progress", "active"),
        ("draft", "learning"),
        ("ready", "solid"),
        ("  In_Progress ", "active"),
    ],
)
def test_legacy_aliases(raw, expected):
    assert normalize(raw) == (expected, "ALIASED")


def test_template_placeholder():
    assert normalize("seed | learning | solid") == (None, "TEMPLATE_PLACEHOLDER")


def test_unknown_and_empty():
    assert normalize("banana") == (None, "UNKNOWN")
    assert normalize("") == (None, "EMPTY")
    assert normalize(None) == (None, "EMPTY")


def test_extra_aliases_override():
    assert normalize("draft", {"draft": "seed"}) == ("seed", "ALIASED")
    assert normalize("parked", {"Parked": "on-hold"}) == ("on-hold", "ALIASED")


def test_extra_alias_to_non_canonical_is_unknown():
    assert normalize("x", {"x": "bogus"}) == (None, "UNKNOWN")


def test_axis_of():
    assert axis_of("learning") == "knowledge"
    assert axis_of("on-hold") == "work"
    assert axis_of("dropped") == "both"
    with pytest.raises(ValueError):
        axis_of("draft")
