"""Ask parser fixes from the polish audit: French "ces/les N derniers mois" is a period, never a
merchant name (item 4)."""

import pytest

from lookahead.ask.offline import parse_question


def _rows(plan: dict | None) -> dict:  # type: ignore[type-arg]
    assert plan is not None
    return plan["steps"][0]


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
