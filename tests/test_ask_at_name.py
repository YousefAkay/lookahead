"""Ask, polish batch 1b: a category word written in lowercase after "at" / "chez" ("at metro",
"chez metro") is looked up in the account's merchants first, ignoring case and accents. A
merchant answers for the merchant; otherwise the category answers and the answer says so ("No
merchant called metro; showing Transport instead"), never silently. Polish batch 1c: the same
path however the name is written ("at Metro", "at metro", "in total at Metro", French with
"chez" / "au total chez"), and a category said beside "at X" never drops it silently. Fail closed
(also 1c): a name that is no merchant and no category word, a person ("to Sam"), a limit a total
cannot use, or any other word the plan does not use means no answer. Made-up rows only."""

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


def not_found(question: str, ctx: Context) -> None:
    """A question the parser understood whole, naming after "at" / "chez" a shop that is not in
    my data: the answer is "No merchant like ... in your data" (never a total of other rows)."""
    data = plan_for(question, ctx)
    assert data["steps"][0].get("merchants"), data
    out = run(parse(data), ctx)
    assert out.kind == "not_found", (question, out.kind)


def not_answered(question: str, ctx: Context) -> None:
    """Fail closed: no plan, so the page says "I can't answer that yet." (never a total or list
    that leaves part of the question out)."""
    assert parse_question(question, ctx.merchant_names(), ctx.aliases()) is None, question
    assert ask_offline(question, ctx).outcome is None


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
    """A shop not in my data, in a question otherwise understood: "not found", as on main."""
    not_found(question, Context(build(tmp_path / "n.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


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
def test_a_category_with_an_unknown_name_after_at_is_not_found(
    tmp_path: Path, question: str
) -> None:
    """ "lumenwick" is no merchant and no category word: not found, never the category alone."""
    not_found(question, Context(build(tmp_path / "u.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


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
    # without the joined spellings "qvl mkt" is a shop the parser does not know: not found
    data = parse_question("How much did I spend on groceries at qvl mkt last month?",
                          ["Quorvel Market"])  # fmt: skip
    assert data is not None and data["steps"][0]["merchants"] == ["qvl mkt"]


@pytest.mark.parametrize("question", [
    "How much did I spend on groceries at night last month?",
    "How much did I spend on groceries at home last month?",
    "Combien j'ai dépensé en épicerie chez moi le mois dernier ?",
    "Combien j'ai dépensé chez moi en épicerie le mois dernier ?",
])  # fmt: skip
def test_words_after_at_that_name_nothing_are_not_found(tmp_path: Path, question: str) -> None:
    """ "at night", "at home", "chez moi" name no merchant: read as a shop name that is not in my
    data, so "not found" (no word list of such words), never the category's total."""
    not_found(question, Context(build(tmp_path / "w.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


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
def test_an_unknown_store_is_not_found(tmp_path: Path, question: str) -> None:
    """Review R1: a name that is no merchant is never answered as a count or list of all rows."""
    not_found(question, Context(build(tmp_path / "d.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


def test_at_least_then_a_category_word_after_at_keeps_the_note(tmp_path: Path) -> None:
    ctx = Context(build(tmp_path / "e.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    step = plan_for("How many purchases of at least $40 at metro last month?", ctx)["steps"][0]
    assert step["categories"] == ["Transport"] and step["instead_of"] == "metro"


def test_at_least_before_a_category_keeps_the_category(tmp_path: Path) -> None:
    """Review round 3, N1: "at least $40" is an amount limit, never a name, so the category said
    after it answers, with no note."""
    ctx = Context(build(tmp_path / "f.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    q = "How many purchases of at least $40 on groceries last month?"
    step = plan_for(q, ctx)["steps"][0]
    assert step["categories"] == ["Groceries"] and step["min_dollars"] == 40
    assert "instead_of" not in step and "merchants" not in step


def test_an_amount_in_words_after_at_least_still_reads_the_later_name(tmp_path: Path) -> None:
    ctx = Context(build(tmp_path / "w.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    q = "How many purchases of at least 40 dollars at metro last month?"
    step = plan_for(q, ctx)["steps"][0]
    assert step["categories"] == ["Transport"] and step["instead_of"] == "metro"


@pytest.mark.parametrize("question", [
    "How many purchases over $20 at night last month?",
    "List my purchases chez moi le mois dernier",
])  # fmt: skip
def test_a_filler_at_with_nothing_else_to_count_is_not_counted_over_all_rows(
    tmp_path: Path, question: str
) -> None:
    """Review round 3, N2: "at night" is a shop name not in my data, so "not found", never a
    count or list of every row."""
    not_found(question, Context(build(tmp_path / "n.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


def test_the_end_of_the_month_is_not_answered(tmp_path: Path) -> None:
    ctx = Context(build(tmp_path / "e.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    not_answered("How many purchases over $20 at the end of the month?", ctx)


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
    steps = plan_for(question, ctx)["steps"]
    assert steps[0].get("min_dollars") == 40 and "max_dollars" not in steps[0]
    assert steps[-1]["limit"] == 10  # the 10 rows asked for (it was 20 before batch 1c)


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


ROUND_7 = (  # a person before "at <category word>": the parser does not use "Sam"
    "How much did I pay to Sam at the cinema last month?",
    "How much did I receive from Sam at the restaurant?",
    "How much did I spend with Sam at the restaurant?",
    "Show my payments to Sam at the restaurant",
    "Combien j'ai payé à Sam au cinéma le mois dernier ?",
    "Combien j'ai reçu de Sam au restaurant ?",
    "Combien j'ai dépensé avec Sam au restaurant ?",
    "Combien j'ai reçu de Sam chez le resto ?",
)


@pytest.mark.parametrize("question", ROUND_7)
def test_a_person_with_a_category_is_not_answered(tmp_path: Path, question: str) -> None:
    """Review round 7, B1: "to / from / with Sam" is never dropped for a category or spending
    total (a "receive" question was answered as Restaurants spending)."""
    rows = TRANSPORT_ROWS + [("2026-09-12", -3_000, "Pho Tavo", "Restaurants & cafés"),
                             ("2026-09-13", -1_500, "Cine Orme", "Entertainment")]  # fmt: skip
    not_answered(question, Context(build(tmp_path / "p.db", rows), ACCOUNT, TODAY))


@pytest.mark.parametrize("question", [
    "How much did I receive at the restaurant?",  # money in, but the rows would be spending
    "How much did I spend over $20 and under $50 last month?",  # only one limit can be used
    "How much did I spend over $20 on groceries last month?",  # a total has no amount limit
    "How much did I spend on groceries at the end of the month?",  # not a period it reads
    "How much did I spend on groceries and restaurants last month?",  # two categories
    "How much did I spend on groceries on Jan 5?",  # a day it does not read
    "Combien j'ai dépensé en épicerie et au resto le mois dernier ?",
    "Combien j'ai dépensé plus de 20 $ en épicerie le mois dernier ?",
])  # fmt: skip
def test_any_word_the_plan_does_not_use_means_no_answer(tmp_path: Path, question: str) -> None:
    """Fail closed (polish batch 1c): a limit, a person, a name or any other word the parser did
    not use to build the plan means it does not answer."""
    not_answered(question, Context(build(tmp_path / "x.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


@pytest.mark.parametrize("question", [
    "How much did I spend at metro on groceries last month?",
    "Combien j'ai dépensé chez metro en épicerie le mois dernier ?",
])  # fmt: skip
def test_a_merchant_then_a_category_answers_within_the_category(
    tmp_path: Path, question: str
) -> None:
    """The category after "at X" narrows the merchant as one said before it does."""
    rows = TRANSPORT_ROWS + METRO_STORE + [("2026-09-26", -500, "Métro Plus", "Shopping")]
    ctx = Context(build(tmp_path / "m.db", rows), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    assert data["steps"][0]["categories"] == ["Groceries"]
    assert data["steps"][0]["merchants"] == ["metro"]
    assert run(parse(data), ctx).result.value == 10_000


@pytest.mark.parametrize("question", [
    "How much did I make last month?",  # money in or out: not said
    "How much did the bank charge me last month?",  # a bank, but no fee category asked
    "Combien j'ai payé à la banque le mois dernier ?",
    "How much were the bills last month?",  # which bills
    "How much will I pay this month?",  # the future, not my rows
    "How much am I going to spend this month?",
    "Combien je vais dépenser ce mois-ci ?",
])  # fmt: skip
def test_words_with_a_meaning_are_never_grammar(tmp_path: Path, question: str) -> None:
    """Review round 8, B1: "make", "bank", "bill", "will", "going" change what is asked, so a
    plan that does not use them is not answered."""
    not_answered(question, Context(build(tmp_path / "g.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


@pytest.mark.parametrize("question", [
    "What were my largest and smallest purchases overall?",
    "What's my average and my biggest purchase overall?",
    "Quel est mon plus gros et mon plus petit achat ?",
])  # fmt: skip
def test_two_measures_in_one_question_are_not_answered(tmp_path: Path, question: str) -> None:
    """Review round 8, B2: only the measure the plan uses is read, so the other one is left."""
    not_answered(question, Context(build(tmp_path / "t.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


@pytest.mark.parametrize("question", [
    "How much did I pay to June?",
    "How much did I get from April?",
    "How much did I spend with August last month?",
    "Combien j'ai envoyé à Juin ?",
])  # fmt: skip
def test_a_month_after_to_from_or_with_is_a_person(tmp_path: Path, question: str) -> None:
    """Review round 8, B3: "to June" is someone, never the month of June."""
    not_answered(question, Context(build(tmp_path / "j.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


@pytest.mark.parametrize(("question", "limit"), [
    ("Show my purchases over $1,000", 20),
    ("Show my purchases over $1 000", 20),
    ("Show my purchases over $40.50", 20),
    ("Show my purchases over 12,50 $", 20),
    ("Show my purchases in the last 3 months", 20),
    ("Show my 5 purchases over $40", 5),
    ("Show my purchases over 1 000,00 $", 20),
])  # fmt: skip
def test_the_amount_or_the_period_never_sets_how_many_rows(
    tmp_path: Path, question: str, limit: int
) -> None:
    """Review round 8, B4: the digits of "$1,000", "$40.50" or "the last 3 months" are not the
    number of rows to list (before, "$1,000" listed 1 row and "$40.50" 50)."""
    ctx = Context(build(tmp_path / "l.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    steps = plan_for(question, ctx)["steps"]
    assert steps[-1]["op"] == "list" and steps[-1]["limit"] == limit, steps


@pytest.mark.parametrize("question", [
    "At metro, how much did I spend last month?",
    "Chez metro, combien j'ai dépensé le mois dernier ?",
    "How much did I pay to metro last month?",
])  # fmt: skip
def test_a_name_first_or_after_to_takes_the_same_two_paths(tmp_path: Path, question: str) -> None:
    """Review round 8, N1: the name before the spend word, or after "to", is the merchant when
    there is one, else the category with the note (never the category silently)."""
    shop = Context(build(tmp_path / "m.db", TRANSPORT_ROWS + METRO_STORE), ACCOUNT, TODAY)
    out = run(parse(plan_for(question, shop)), shop)
    assert out.result.value == 10_000 and NOTE not in out.notes
    none = Context(build(tmp_path / "c.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    out = run(parse(plan_for(question, none)), none)
    assert out.result.value == 10_800 and NOTE in out.notes


@pytest.mark.parametrize("question", [
    "Which day do I spend the least and the most?",
    "Quel jour je dépense le moins et le plus ?",
])  # fmt: skip
def test_least_and_most_together_are_not_answered(tmp_path: Path, question: str) -> None:
    """Review round 8, N4: "most" is read only when the plan shows the highest."""
    not_answered(question, Context(build(tmp_path / "d.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


@pytest.mark.parametrize("question", [
    "Which 3 merchants did I spend the most at in September?",
    "How much did I spend in September?",
])  # fmt: skip
def test_a_month_after_in_stays_the_period(tmp_path: Path, question: str) -> None:
    """The month is a person only when "to / from / with / at" is the word right before it;
    "the most at in September" keeps September as the period."""
    ctx = Context(build(tmp_path / "s.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    rows = plan_for(question, ctx)["steps"][0]
    assert rows["period"] == {"kind": "named_month", "month": 9}


@pytest.mark.parametrize("question", [
    "How much money do I have in total?",
    "How much money do I have?",
    "What's my balance?",
    "Combien d'argent j'ai en tout ?",
    "Combien d'argent j'ai ?",
    "C'est quoi mon solde ?",
    "How much money went in last month?",
])  # fmt: skip
def test_a_balance_or_a_total_with_no_direction_is_not_answered(
    tmp_path: Path, question: str
) -> None:
    """Review round 9, B1: these ask for a balance (offline Ask has no current-balance answer) or
    for money in, never for a total of spending; "much", "money", "have" and "went" are no
    grammar words, and a total needs a money in / out word, a purchase word, a category or a
    merchant."""
    not_answered(question, Context(build(tmp_path / "b.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


@pytest.mark.parametrize("question", [
    "How much and how often did I spend at Metro?",
    "How much did I spend at Metro and how many times?",
    "Combien et combien de fois j'ai dépensé chez Metro ?",
])  # fmt: skip
def test_how_much_with_how_often_is_not_answered(tmp_path: Path, question: str) -> None:
    """Review round 9, B2: a total and a count in one question; never the count alone."""
    rows = TRANSPORT_ROWS + METRO_STORE
    not_answered(question, Context(build(tmp_path / "o.db", rows), ACCOUNT, TODAY))


@pytest.mark.parametrize(("question", "value"), [
    ("What was my average grocery purchase last month?", 6_000),
    ("Quelle est ma dépense moyenne en épicerie le mois dernier ?", 6_000),
])  # fmt: skip
def test_an_average_purchase_last_month_is_per_purchase(
    tmp_path: Path, question: str, value: int
) -> None:
    """Review round 9, B3: the "month" of "last month" is the period's, so the average is per
    purchase ($84 + $36 over 2), not one month's total called an average."""
    rows = TRANSPORT_ROWS[:2] + [("2026-09-05", -8_400, "Quorvel Market", "Groceries"),
                                 ("2026-09-25", -3_600, "Quorvel Market", "Groceries")]  # fmt: skip
    ctx = Context(build(tmp_path / "a.db", rows), ACCOUNT, TODAY)
    data = plan_for(question, ctx)
    assert [s["op"] for s in data["steps"]] == ["rows", "aggregate"]
    out = run(parse(data), ctx)
    assert out.result.value == value


def test_an_average_per_month_still_groups_by_month(tmp_path: Path) -> None:
    ctx = Context(build(tmp_path / "g.db", TRANSPORT_ROWS), ACCOUNT, TODAY)
    data = plan_for("How much do I spend per month on groceries on average?", ctx)
    assert [s["op"] for s in data["steps"]] == ["rows", "group", "aggregate"]
    assert data["steps"][1]["by"] == "month"


@pytest.mark.parametrize("question", [
    "How much did I spend at Costco last month?",
    "Combien j'ai dépensé chez Provigo le mois dernier ?",
    "How much did I spend on groceries at Costco last month?",
])  # fmt: skip
def test_a_shop_not_in_my_data_is_not_found(tmp_path: Path, question: str) -> None:
    """His decision (round 9): a question understood whole that names a shop not in my data is
    "not found", as the 1c spec said; only a word the parser did not use means no answer."""
    not_found(question, Context(build(tmp_path / "s.db", TRANSPORT_ROWS), ACCOUNT, TODAY))


def plan_of(question: str) -> list[dict[str, Any]] | None:
    data = parse_question(question, ["Quorvel Market", "Métro Plus", "Netflix"])
    return None if data is None else data["steps"]


@pytest.mark.parametrize("question", [
    "How much did I spend there last month?",
    "How many times did I pay there last month?",
    "Combien j'y ai dépensé le mois dernier ?",
    "Combien j'ai dépensé ici le mois dernier ?",
])  # fmt: skip
def test_there_y_and_ici_ask_which_place(question: str) -> None:
    """Review round 10, B1: a place said earlier is asked back, like "it" / "that"; never a total
    of every row."""
    steps = plan_of(question)
    assert steps is not None and steps[0]["op"] == "clarify", steps
    assert steps[0]["about"] == "subject"


@pytest.mark.parametrize("question", [
    "Combien j'ai dépensé jusqu'en juin ?",
    "Combien j'ai dépensé jusqu'à aujourd'hui ?",
    "How much had I spent by June?",
    "How much has been spent by June?",
    "How much did I spend by June?",
])  # fmt: skip
def test_up_to_a_day_is_not_read_as_that_day(question: str) -> None:
    """Review round 10, B2: "jusqu'en juin" / "by June" is up to June, a period the parser has
    not got; never June alone."""
    assert plan_of(question) is None


@pytest.mark.parametrize("question", [
    "What was my balance on the 15th?",  # the past, never the forecast of the 15th
    "When did my Netflix payment come out?",  # the past, never the next payment
    "How much did I spend on groceries and restaurants?",  # two categories
    "Il y a 3 mois, combien j'ai dépensé ?",  # "ago"
])  # fmt: skip
def test_the_word_list_audit_refuses_what_it_cannot_read(question: str) -> None:
    """The audit of the grammar list (round 10): "did", "was", "and", "il", "y" can change what
    is asked, so a plan that does not use them is not answered."""
    assert plan_of(question) is None


@pytest.mark.parametrize(("question", "op", "detail"), [
    ("Which month did I spend the most money on groceries?", "top", "month"),
    ("Quel mois j'ai dépensé le plus d'argent en épicerie ?", "top", "month"),
    ("Which merchants did I spend the most money at?", "top", "merchant"),
    ("Mes plus gros marchands cette année", "top", "merchant"),
    ("How many times did I spend money at Metro?", "aggregate", "count"),
    ("Combien de fois j'ai dépensé de l'argent chez Metro ?", "aggregate", "count"),
    ("How much will I have left at the end of the month?", "forecast", "balance_on"),
    ("How much money will I have left on the 15th?", "forecast", "balance_on"),
    ("Combien d'argent j'aurai à la fin du mois ?", "forecast", "balance_on"),
    ("Is there a chance I'll overdraft this month?", "forecast", "chance_below"),
    ("Risque de passer sous zéro ce mois-ci ?", "forecast", "chance_below"),
    ("How am I doing on my restaurant budget?", "budget", "Restaurants & cafés"),
    ("Show my spending by category last month", "group", "category"),
    ("Chance my balance goes under $1,000 by the end of the week?", "forecast", "chance_below"),
])  # fmt: skip
def test_questions_main_answered_are_still_answered(question: str, op: str, detail: str) -> None:
    """Rounds 9 and 10: ordinary questions main answered correctly, kept after "money", "have",
    "by", "show", "doing" and "did" stopped being grammar words."""
    steps = plan_of(question)
    assert steps is not None, question
    last = steps[-1]
    if op == "top":
        assert steps[1]["by"] == detail and last["op"] == "top"
    elif op == "aggregate":
        assert last["measure"] == detail
    elif op == "forecast":
        assert last["op"] == "forecast" and last["measure"] == detail
    elif op == "budget":
        assert last["op"] == "budget" and last["category"] == detail
    else:
        assert last["op"] == "group" and last["by"] == detail
