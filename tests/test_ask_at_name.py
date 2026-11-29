"""Ask, polish batch 1b: a category word written in lowercase after "at" / "chez" ("at metro",
"chez metro") is looked up in the account's merchants first, ignoring case and accents. A
merchant answers for the merchant; otherwise the category answers and the answer says so ("No
merchant called metro; showing Transport instead"), never silently. Made-up rows only."""

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lookahead.ask.offline import parse_question
from lookahead.ask.plan import PlanError, check_phrases, parse
from lookahead.ask.run import Context, run
from lookahead.db import connect

ACCOUNT = "made-up"
TODAY = date(2026, 10, 16)  # last month = September 2026
TRANSPORT_ROWS = [  # day, cents, merchant, category
    ("2026-09-03", -9_700, "Stm Opus", "Transport"),
    ("2026-09-18", -1_100, "Bixi Velo", "Transport"),
    ("2026-09-20", -4_200, "Quorvel Market", "Groceries"),
]
METRO_STORE = [  # a grocery store whose name has the category word, with an accent
    ("2026-09-05", -6_400, "Métro Plus", "Groceries"),
    ("2026-09-25", -3_600, "Métro Plus", "Groceries"),
]
QUESTIONS = (
    "How much did I spend at metro last month?",
    "Combien j'ai dépensé chez metro le mois dernier ?",
)
NOTE = "No merchant called metro; showing Transport instead."


def build(path: Path, rows: list[tuple[str, int, str, str]]) -> sqlite3.Connection:
    conn = connect(path)
    balance = 500_000
    with conn:
        for i, (day, cents, merchant, category) in enumerate(rows):
            balance += cents
            fp = f"fp{i:02d}"
            conn.execute(
                "INSERT INTO transactions (account, posted_date, amount_cents, description,"
                " sub_description, balance_after_cents, fingerprint, source_file, imported_at)"
                " VALUES (?, ?, ?, 'Purchase', ?, ?, ?, 'made-up.csv', '2026-10-16')",
                (ACCOUNT, day, cents, merchant, balance, fp),
            )
            conn.execute(
                "INSERT INTO category_predictions (fingerprint, account, merchant, flow_type,"
                " category, source, detail, flagged, confidence, model_version, predicted_at)"
                " VALUES (?, ?, ?, 'everyday', ?, 'rule', '', 0, NULL, 'test', '2026-10-16')",
                (fp, ACCOUNT, merchant, category),
            )
    return conn


def plan_for(question: str, ctx: Context) -> dict[str, Any]:
    data = parse_question(question, ctx.merchant_names())
    assert data is not None, question
    check_phrases(parse(data), question)  # every name phrase is copied from the question
    return data


@pytest.mark.parametrize("question", QUESTIONS)
def test_a_merchant_with_that_name_answers_for_the_merchant(tmp_path: Path, question: str) -> None:
    ctx = Context(build(tmp_path / "m.db", TRANSPORT_ROWS + METRO_STORE), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    rows = data["steps"][0]
    assert rows["merchants"] == ["metro"] and "categories" not in rows
    assert "instead_of" not in rows
    out = run(parse(data), ctx)
    assert out.kind == "answer", out.result
    assert out.result.value == 10_000  # Métro Plus: $64 + $36, accent and case ignored
    assert [m.names for m in out.matches] == [("Métro Plus",)]
    assert NOTE not in out.notes


@pytest.mark.parametrize("question", QUESTIONS)
def test_no_such_merchant_answers_for_the_category_and_says_so(
    tmp_path: Path, question: str
) -> None:
    ctx = Context(build(tmp_path / "c.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    rows = data["steps"][0]
    assert rows["categories"] == ["Transport"] and rows["instead_of"] == "metro"
    assert "merchants" not in rows
    out = run(parse(data), ctx)
    assert out.kind == "answer", out.result
    assert out.result.value == 10_800  # Transport in September: $97 + $11
    assert NOTE in out.notes  # never a silent swap


LATER_AT = (
    "How much did I spend in total at metro last month?",
    "Combien j'ai dépensé au total chez metro le mois dernier ?",
)


@pytest.mark.parametrize("question", LATER_AT)
def test_at_or_chez_after_another_preposition_is_still_looked_up(
    tmp_path: Path, question: str
) -> None:
    """Review N1: "in total at metro" / "au total chez metro" (another preposition first) take
    the same two paths: the merchant when there is one, else the category with the note."""
    shop = Context(build(tmp_path / "m.db", TRANSPORT_ROWS + METRO_STORE), ACCOUNT, TODAY)
    rows = plan_for(question, shop)["steps"][0]
    assert rows["merchants"] == ["metro"] and "categories" not in rows
    none = Context(build(tmp_path / "c.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, none)
    assert data["steps"][0]["categories"] == ["Transport"]
    assert data["steps"][0]["instead_of"] == "metro"
    assert NOTE in run(parse(data), none).notes


def test_a_typo_of_a_merchant_is_not_taken_for_it(tmp_path: Path) -> None:
    """Only same name, same letters or whole words of a name count: "metro" is not "Metra" (a
    close spelling), so the category answers, with the note."""
    rows = TRANSPORT_ROWS + [("2026-09-07", -2_000, "Metra Shoes", "Shopping")]
    ctx = Context(build(tmp_path / "t.db", rows), ACCOUNT, TODAY)
    data = plan_for(QUESTIONS[0], ctx)
    assert data["steps"][0]["categories"] == ["Transport"]
    assert NOTE in run(parse(data), ctx).notes


def test_a_capitalized_name_that_is_no_merchant_is_still_said_to_be_missing(
    tmp_path: Path,
) -> None:
    """Polish audit item 3 stays: "at Metro" written with a capital is a name, so a merchant
    missing from the data is said to be missing, not answered for a category."""
    ctx = Context(build(tmp_path / "n.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for("How much did I spend at Metro last month?", ctx)
    assert data["steps"][0]["merchants"] == ["metro"]
    assert run(parse(data), ctx).kind == "not_found"


def test_a_category_after_on_or_en_has_no_note(tmp_path: Path) -> None:
    """Only a name after "at" / "chez" can be a merchant; "on transport" is the category."""
    ctx = Context(build(tmp_path / "o.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    for question in ("How much did I spend on metro last month?",
                     "Combien j'ai dépensé en transport le mois dernier ?"):  # fmt: skip
        rows = plan_for(question, ctx)["steps"][0]
        assert rows["categories"] == ["Transport"] and "instead_of" not in rows


def test_the_plan_checks_hold_instead_of_to_one_category_and_the_question() -> None:
    base = {"op": "rows", "name": "r", "categories": ["Transport"], "instead_of": "metro"}
    agg = {"op": "aggregate", "name": "t", "source": "r", "measure": "sum"}
    plan = parse({"steps": [base, agg]})
    check_phrases(plan, "spent at metro")
    with pytest.raises(PlanError):  # the name must be copied from the question
        check_phrases(plan, "spent on transport")
    for bad in ({**base, "categories": []}, {**base, "merchants": ["metro"]},
                {**base, "categories": ["Transport", "Groceries"]}):  # fmt: skip
        with pytest.raises(PlanError):
            parse({"steps": [bad, agg]})
