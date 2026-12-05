"""Ask, polish batch 1b: a category word written in lowercase after "at" / "chez" ("at metro",
"chez metro") is looked up in the account's merchants first, ignoring case and accents. A
merchant answers for the merchant; otherwise the category answers and the answer says so ("No
merchant called metro; showing Transport instead"), never silently. Polish batch 1c: the same
path however the name is written ("at Metro", "at metro", "in total at Metro", French with
"chez" / "au total chez"), and a category said beside "at X" never drops it silently. Made-up rows
only."""

import sqlite3
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from lookahead.ask.answer import ask_offline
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
    data = parse_question(question, ctx.merchant_names(), ctx.aliases())  # as the app does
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


# --- Polish batch 1c: letter case never changes the path; "at X" is never dropped ---

SAME_PATH = (  # one question written eight ways: capital or not, another preposition or not
    "How much did I spend at Metro last month?",
    "How much did I spend at metro last month?",
    "How much did I spend in total at Metro last month?",
    "How much did I spend in total at metro last month?",
    "Combien j'ai dépensé chez Metro le mois dernier ?",
    "Combien j'ai dépensé chez metro le mois dernier ?",
    "Combien j'ai dépensé au total chez Metro le mois dernier ?",
    "Combien j'ai dépensé au total chez metro le mois dernier ?",
)


@pytest.mark.parametrize("question", SAME_PATH)
def test_case_and_preposition_never_change_the_path(tmp_path: Path, question: str) -> None:
    """The merchant when there is one (case and accents ignored); else the category with the
    note; the same for every way of writing it."""
    shop = Context(build(tmp_path / "m.db", TRANSPORT_ROWS + METRO_STORE), ACCOUNT, TODAY)
    data = plan_for(question, shop)
    assert data["steps"][0]["merchants"] == ["metro"] and "categories" not in data["steps"][0]
    out = run(parse(data), shop)
    assert out.kind == "answer" and out.result.value == 10_000 and NOTE not in out.notes
    none = Context(build(tmp_path / "c.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, none)
    assert data["steps"][0]["categories"] == ["Transport"]
    assert data["steps"][0]["instead_of"] == "metro"
    out = run(parse(data), none)
    assert out.kind == "answer" and out.result.value == 10_800 and NOTE in out.notes


NEITHER = (  # a name that is no merchant and no category word
    "How much did I spend at Lumenwick last month?",
    "How much did I spend at lumenwick last month?",
    "How much did I spend in total at Lumenwick last month?",
    "Combien j'ai dépensé chez lumenwick le mois dernier ?",
    "Combien j'ai dépensé au total chez Lumenwick le mois dernier ?",
)


@pytest.mark.parametrize("question", NEITHER)
def test_neither_a_merchant_nor_a_category_is_not_found(tmp_path: Path, question: str) -> None:
    ctx = Context(build(tmp_path / "n.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    assert data["steps"][0]["merchants"] == ["lumenwick"]
    assert run(parse(data), ctx).kind == "not_found"


BOTH = (  # a category and "at / chez X" in one question
    ("How much did I spend on groceries at metro last month?", "metro"),
    ("How much did I spend on groceries at Metro last month?", "metro"),
    ("Combien j'ai dépensé en épicerie chez metro le mois dernier ?", "metro"),
    ("Combien j'ai dépensé en épicerie chez Metro le mois dernier ?", "metro"),
)
GROCERIES_NOTE = "No merchant called {}; showing Groceries instead."


@pytest.mark.parametrize(("question", "name"), BOTH)
def test_a_category_with_a_merchant_answers_within_the_category(
    tmp_path: Path, question: str, name: str
) -> None:
    rows = TRANSPORT_ROWS + METRO_STORE + [("2026-09-26", -500, "Métro Plus", "Shopping")]
    ctx = Context(build(tmp_path / "m.db", rows), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    step = data["steps"][0]
    assert step["categories"] == ["Groceries"] and step["merchants"] == [name]
    out = run(parse(data), ctx)
    assert out.kind == "answer" and out.result.value == 10_000  # its groceries, not its $5 shop
    assert [m.names for m in out.matches] == [("Métro Plus",)]
    assert not any("No merchant called" in n for n in out.notes)


@pytest.mark.parametrize(("question", "name"), BOTH)
def test_a_category_with_no_such_merchant_says_at_x_was_not_used(
    tmp_path: Path, question: str, name: str
) -> None:
    """No merchant called metro: Groceries answers, with the note ("at metro" is never dropped)."""
    ctx = Context(build(tmp_path / "c.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    step = data["steps"][0]
    assert step["categories"] == ["Groceries"] and step["instead_of"] == name
    assert "merchants" not in step
    out = run(parse(data), ctx)
    assert out.kind == "answer" and out.result.value == 4_200  # Quorvel Market
    assert GROCERIES_NOTE.format(name) in out.notes


@pytest.mark.parametrize("question", [
    "How much did I spend on groceries at Lumenwick last month?",
    "Combien j'ai dépensé en épicerie chez lumenwick le mois dernier ?",
])  # fmt: skip
def test_a_category_with_an_unknown_name_after_at_also_says_so(
    tmp_path: Path, question: str
) -> None:
    ctx = Context(build(tmp_path / "u.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    assert data["steps"][0]["instead_of"] == "lumenwick"
    assert GROCERIES_NOTE.format("lumenwick") in run(parse(data), ctx).notes


def test_a_spelling_joined_to_a_merchant_counts_as_that_merchant(tmp_path: Path) -> None:
    """Review N3: the parser looks names up with the spellings I joined on the merchants page,
    as the run does, so it never says "No merchant called X" for one the run would match."""
    conn = build(tmp_path / "a.db", TRANSPORT_ROWS)
    with conn:
        conn.execute("INSERT INTO merchants VALUES (1, 'Quorvel Market', 'user')")
        conn.execute("INSERT INTO merchant_aliases VALUES ('qvl mkt', 1, 'user')")
    ctx = Context(conn, ACCOUNT, TODAY)
    asked = ask_offline("How much did I spend on groceries at qvl mkt last month?", ctx)
    assert asked.outcome is not None and asked.outcome.kind == "answer"
    assert asked.outcome.result.value == 4_200  # Quorvel Market's groceries
    assert not any("No merchant called" in n for n in asked.outcome.notes)
    step = parse_question("How much did I spend on groceries at qvl mkt last month?",
                          ["Quorvel Market"])["steps"][0]  # fmt: skip
    assert step.get("instead_of") == "qvl mkt"  # without the spellings it would be "no merchant"


@pytest.mark.parametrize(("question", "category"), [
    ("How much did I spend on groceries at night last month?", "Groceries"),
    ("How much did I spend on groceries at home last month?", "Groceries"),
    ("Combien j'ai dépensé en épicerie chez moi le mois dernier ?", "Groceries"),
])  # fmt: skip
def test_words_that_start_no_name_after_at_get_no_note(
    tmp_path: Path, question: str, category: str
) -> None:
    """Review N2: "at night", "at home", "chez moi" name no merchant: the category answers
    without a note about them."""
    ctx = Context(build(tmp_path / "w.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for(question, ctx)["steps"][0]
    assert step["categories"] == [category] and "instead_of" not in step
    assert "merchants" not in step


def test_at_least_is_not_a_name(tmp_path: Path) -> None:
    """ "at least $40" names no merchant: Groceries, with no note about "least 40". (How the
    amount itself is read is the shape's business, not this rule's.)"""
    ctx = Context(build(tmp_path / "l.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for("How many grocery purchases at least $40 last month?", ctx)["steps"][0]
    assert step["categories"] == ["Groceries"]
    assert "instead_of" not in step and "merchants" not in step


def test_a_merchant_called_like_such_a_word_is_still_found(tmp_path: Path) -> None:
    """Review R2: a spelling "home" joined to a merchant is not taken for "at home" (the name is
    not seen by the full-name lookup, only by the matcher with my spellings)."""
    conn = build(
        tmp_path / "h.db", TRANSPORT_ROWS + [("2026-09-08", -2_500, "Lumenwick", "Shopping")]
    )
    with conn:
        conn.execute("INSERT INTO merchants VALUES (1, 'Lumenwick', 'user')")
        conn.execute("INSERT INTO merchant_aliases VALUES ('home', 1, 'user')")
    ctx = Context(conn, ACCOUNT, TODAY)
    step = plan_for("How much did I spend at home last month?", ctx)["steps"][0]
    assert step["merchants"] == ["home"]
    assert (
        run(parse(plan_for("How much did I spend at home last month?", ctx)), ctx).result.value
        == 2_500
    )


@pytest.mark.parametrize("question", [
    "How many purchases over $50 at Home Depot last month?",
    "List my purchases at Home Depot last month",
    "How many purchases of at least $40 at lumenwick last month?",
])  # fmt: skip
def test_a_name_starting_with_such_a_word_is_still_a_name(tmp_path: Path, question: str) -> None:
    """Review R1: only an "at" followed by nothing but those words (or numbers) is skipped, and a
    later "at X" is still read; a name that is no merchant stays "not found", never all rows."""
    ctx = Context(build(tmp_path / "d.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    step = data["steps"][0]
    assert step.get("merchants") in (["home depot"], ["lumenwick"])
    assert run(parse(data), ctx).kind == "not_found"


def test_at_least_then_a_category_word_after_at_keeps_the_note(tmp_path: Path) -> None:
    ctx = Context(build(tmp_path / "e.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for("How many purchases of at least $40 at metro last month?", ctx)["steps"][0]
    assert step["categories"] == ["Transport"] and step["instead_of"] == "metro"


@pytest.mark.parametrize(("question", "category"), [
    ("How many purchases of at least $40 on groceries last month?", "Groceries"),
    ("Combien j'ai dépensé chez moi en épicerie le mois dernier ?", "Groceries"),
])  # fmt: skip
def test_a_filler_at_before_a_category_keeps_the_category(
    tmp_path: Path, question: str, category: str
) -> None:
    """Review round 3, N1: the words after "at least" end at the next preposition, so the
    category said after them still answers, with no note."""
    ctx = Context(build(tmp_path / "f.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for(question, ctx)["steps"][0]
    assert step["categories"] == [category]
    assert "instead_of" not in step and "merchants" not in step


def test_an_amount_in_words_after_at_least_still_reads_the_later_name(tmp_path: Path) -> None:
    ctx = Context(build(tmp_path / "w.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    q = "How many purchases of at least 40 dollars at metro last month?"
    step = plan_for(q, ctx)["steps"][0]
    assert step["categories"] == ["Transport"] and step["instead_of"] == "metro"


@pytest.mark.parametrize("question", [
    "How many purchases over $20 at night last month?",
    "List my purchases chez moi le mois dernier",
    "How many purchases over $20 at the end of the month?",
])  # fmt: skip
def test_a_filler_at_with_nothing_else_to_count_is_not_answered_over_all_rows(
    tmp_path: Path, question: str
) -> None:
    """Review round 3, N2: with no category or merchant said, "at night" stays a name, so the
    answer is "not found" (as before batch 1c), never a count or list of every row."""
    ctx = Context(build(tmp_path / "n.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    assert data["steps"][0].get("merchants"), data["steps"][0]
    assert run(parse(data), ctx).kind == "not_found"


@pytest.mark.parametrize(("question", "field", "category"), [
    ("How many grocery purchases of at most $40 last month?", "max_dollars", "Groceries"),
    ("How many grocery purchases of at least $40 last month?", "min_dollars", "Groceries"),
    ("List my grocery purchases of at least $50 last month", "min_dollars", "Groceries"),
    ("List my grocery purchases of at most $50 last month", "max_dollars", "Groceries"),
    ("List my purchases of at least $50 on groceries last month", "min_dollars", "Groceries"),
    ("List my purchases of at least $40 at metro last month", "min_dollars", "Transport"),
    ("How many purchases of at most $40 at metro last month?", "max_dollars", "Transport"),
])  # fmt: skip
def test_at_least_and_at_most_are_kept_as_amount_limits(
    tmp_path: Path, question: str, field: str, category: str
) -> None:
    """Review round 4, B1 and B2: once "at least $X" / "at most $X" is no merchant name, the
    amount is still a limit: a floor or a ceiling, never dropped and never the wrong way."""
    ctx = Context(build(tmp_path / "a.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for(question, ctx)["steps"][0]
    other = "min_dollars" if field == "max_dollars" else "max_dollars"
    assert step["categories"] == [category]
    assert step[field] == float(question.split("$")[1].split()[0]) and other not in step


@pytest.mark.parametrize("question", [
    "Show at most 10 grocery purchases over $40 last month",
    "Show at most 10 grocery purchases above $40 last month",
])  # fmt: skip
def test_at_most_a_number_of_rows_is_no_ceiling(tmp_path: Path, question: str) -> None:
    """Review round 5, B1: "at most" counts as a ceiling only right before a dollar amount; in
    "at most 10 purchases over $40" it is about rows, and "over" makes $40 a floor."""
    ctx = Context(build(tmp_path / "r.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for(question, ctx)["steps"][0]
    assert step.get("min_dollars") == 40 and "max_dollars" not in step


@pytest.mark.parametrize(("question", "count"), [
    ("How many purchases of at most $100 at metro last month?", 2),  # $97 and $11
    ("How many purchases of at least $50 at metro last month?", 1),  # $97
])  # fmt: skip
def test_a_floor_and_a_ceiling_count_the_right_rows(
    tmp_path: Path, question: str, count: int
) -> None:
    """Review round 5, N2: the limits counted end to end on made-up Transport rows."""
    ctx = Context(build(tmp_path / "e.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    out = run(parse(plan_for(question, ctx)), ctx)
    assert out.kind == "answer" and out.result.value == count


@pytest.mark.parametrize("question", [
    "How much did I spend at least $40 on groceries last month?",
    "How much did I spend at most $40 at metro last month?",
    "Combien ai-je dépensé au moins 40 $ en épicerie le mois dernier ?",
])  # fmt: skip
def test_a_total_with_at_least_or_at_most_is_not_answered_over_every_row(
    tmp_path: Path, question: str
) -> None:
    """Review round 6, B1: a "how much" total has no amount limit, so "at least / at most $X"
    is not answered offline, never a total of every row presented as right."""
    ctx = Context(build(tmp_path / "t.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    assert parse_question(question, ctx.merchant_names(), ctx.aliases()) is None


@pytest.mark.parametrize(("question", "field"), [
    ("Combien de transactions moins  de 40 $ le mois dernier ?", "max_dollars"),
    ("Combien de transactions moins\u00a0de 40 $ le mois dernier ?", "max_dollars"),
    ("List my grocery purchases of at  most $50 last month", "max_dollars"),
    ("List my grocery purchases of at least  $50 last month", "min_dollars"),
])  # fmt: skip
def test_extra_spaces_do_not_change_an_amount_limit(
    tmp_path: Path, question: str, field: str
) -> None:
    """Review round 6, B2: two spaces or a no-break space between the words read the same."""
    ctx = Context(build(tmp_path / "s.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for(question, ctx)["steps"][0]
    other = "min_dollars" if field == "max_dollars" else "max_dollars"
    assert field in step and other not in step, step
