"""Ask parser fixes from the polish audit (items 3 and 4). Item 3 as changed in polish batch 1c:
"at Metro" / "chez Metro" with no Metro merchant answers for the category and says so, as the
lowercase form does (letter case never changes the path); a merchant in the data is still found.
Item 4: French "ces/les N derniers mois" is a period, never a merchant name."""

import pytest

from lookahead.ask.offline import parse_question


def _rows(plan: dict | None) -> dict:  # type: ignore[type-arg]
    assert plan is not None
    return plan["steps"][0]


# --- item 3: "at Metro" with no Metro merchant ---


@pytest.mark.parametrize("q", ["How much did I spend at Metro last month?",
                               "Combien j'ai dépensé chez Metro le mois dernier?"])  # fmt: skip
def test_a_capitalized_category_word_with_no_merchant_is_the_category_with_a_note(q: str) -> None:
    rows = _rows(parse_question(q, ["Tim Hortons", "Uber"]))
    assert rows.get("categories") == ["Transport"] and rows.get("instead_of") == "metro"
    assert "merchants" not in rows


def test_a_category_word_after_at_still_means_the_category() -> None:
    rows = _rows(parse_question("How much did I spend at restaurants last month?", []))
    assert rows.get("categories") == ["Restaurants & cafés"]
    assert "merchants" not in rows


def test_a_merchant_in_the_data_is_still_found() -> None:
    rows = _rows(parse_question("How much did I spend at Metro last month?", ["Metro"]))
    assert rows.get("merchants") == ["metro"]


# --- item 4: French "ces/les N derniers mois" ---


@pytest.mark.parametrize(("q", "n", "unit"), [
    ("Combien j'ai dépensé ces 3 derniers mois?", 3, "months"),
    ("Combien j'ai dépensé dans les 3 derniers mois?", 3, "months"),
    ("Combien j'ai dépensé les 2 dernières semaines?", 2, "weeks"),
    ("Combien j'ai dépensé ces 10 derniers jours?", 10, "days"),
    ("Combien j'ai dépensé les 3 mois derniers?", 3, "months"),
])  # fmt: skip
def test_french_last_n_periods(q: str, n: int, unit: str) -> None:
    rows = _rows(parse_question(q, ["Metro"]))
    assert rows.get("period") == {"kind": f"last_n_{unit}", "n": n}
    assert "merchants" not in rows


@pytest.mark.slow
def test_at_metro_on_an_account_with_no_metro_says_so(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """End to end on synthetic-A (no merchant called Metro): Transport answers, and the answer
    says there is no merchant of that name (polish batch 1c; it was "not found" before)."""
    import shutil
    from datetime import date
    from pathlib import Path

    from lookahead.ask.answer import ask_offline, headline
    from lookahead.ask.run import Context
    from lookahead.db import connect
    from lookahead.demo import build_demo_db

    root = Path(__file__).resolve().parents[1]
    shutil.copytree(root / "data" / "synthetic", tmp_path / "synthetic")
    build_demo_db(tmp_path / "demo.db", tmp_path / "synthetic")
    conn = connect(tmp_path / "demo.db")
    asked = ask_offline("How much did I spend at Metro last month?",
                        Context(conn, "synthetic-A", date(2026, 10, 2), None))  # fmt: skip
    assert asked.outcome.kind == "answer"
    assert "No merchant called metro; showing Transport instead." in asked.outcome.notes
    assert "Transport" in headline(asked) or "transport" in headline(asked).lower()
