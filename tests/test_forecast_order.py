"""Polish batch 2-8 (audit item 11): the Forecast page reads in order. The warning comes right
under the title (no planned-item button above it: adding one is inside Planned items), one line
explains the words the cards lean on, Big one-time events is closed and short, and the page says
"you", not "I". Synthetic data only."""

from pathlib import Path

import pytest

from tests.test_app import FORECAST, isolated, on, page_text  # noqa: F401  (the fixture)

pytestmark = pytest.mark.slow


def test_the_warning_comes_first_and_planned_items_are_added_inside_their_section(
    isolated: Path,  # noqa: F811
) -> None:
    at = on(FORECAST, "synthetic-C")
    assert not [b for b in at.button if b.label == "New planned item"]
    texts = [str(m.value) for m in at.markdown]
    title = next(i for i, t in enumerate(texts) if "<h1>Next " in t)
    warning = next(i for i, t in enumerate(texts) if "Possible shortfall" in t)
    assert warning == title + 1  # nothing between the title and the warning
    planned = next(e for e in at.expander if e.label.startswith("Planned items"))
    assert planned.label == "Planned items (money in or out that you enter)"
    assert [b for b in planned.button if b.label == "Add planned item"]


def test_one_glossary_line_explains_the_cards_words(isolated: Path) -> None:  # noqa: F811
    text = page_text(on(FORECAST, "synthetic-C"))
    assert text.count("Words used here:") == 1
    assert "the <strong>middle future</strong> is the middle of the 500 simulated futures" in text
    assert "<strong>80% of futures</strong> is the band that holds the middle 8 in 10" in text
    assert "<strong>irregular deposits</strong> are money in that is in no recurring" in text


def test_big_one_time_events_is_closed_and_short(isolated: Path) -> None:  # noqa: F811
    at = on(FORECAST, "synthetic-B")
    big = next(e for e in at.expander if e.label == "Big one-time events (not forecast)")
    assert big.proto.expanded is False
    caption = str(big.caption[0].value)
    assert caption.count(". ") + caption.endswith(".") == 2  # two sentences
    assert "85 to 115 percent" not in caption


def test_the_page_says_you_not_i(isolated: Path) -> None:  # noqa: F811
    text = page_text(on(FORECAST, "synthetic-C"))
    labels = " ".join(e.label for e in on(FORECAST, "synthetic-C").expander)
    for first_person in ("that I enter", "entered by me", "Added by me", "my own account"):
        assert first_person not in text and first_person not in labels


def test_planned_items_is_easy_to_find(isolated: Path) -> None:  # noqa: F811
    """Clean-up 2026-12-07: Planned items is the first folded section and open (its form shows),
    and Coming up links to it."""
    at = on(FORECAST, "synthetic-B")
    labels = [e.label for e in at.expander]
    planned = labels.index("Planned items (money in or out that you enter)")
    assert planned < labels.index("Assumptions behind this forecast")
    assert at.expander[planned].proto.expanded is True
    text = page_text(at)
    assert '<div id="planned"></div>' in text and 'href="#planned"' in text
    assert "Add a planned item ↓" in text
