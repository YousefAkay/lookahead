"""Ask, polish batch 1c: small typos in a category or merchant name are answered, never refused,
and always said. A word is compared (case and accents ignored) with the category words in English
and French and with the account's merchant names: 1 change allowed up to 5 letters, 2 for longer
words, the first letter the same, never under 4 letters. One candidate answers with a note; two
or more ask "Did you mean X or Y?"; none is a word the parser did not use, so no answer. Month
names and period words (English and French) are read the same way, only inside the period of a
question about my rows; numbers, amounts and limit words never. Made-up rows only."""

import sqlite3
from datetime import date
from pathlib import Path

import pytest

from lookahead.ask import typos
from lookahead.ask.answer import ask_offline, headline
from lookahead.ask.offline import parse_question
from lookahead.ask.plan import PlanError, check_phrases, parse
from lookahead.ask.run import Context, run
from lookahead.db import connect

ACCOUNT = "made-up"
TODAY = date(2026, 10, 16)  # last month = September 2026
ROWS = [  # day, cents, merchant, category
    ("2026-09-03", -1_500, "Cine Orme", "Entertainment"),
    ("2026-09-10", -2_500, "Cine Orme", "Entertainment"),
    ("2026-09-20", -4_200, "Quorvel Market", "Groceries"),
    ("2026-09-22", -1_800, "Quorvel Market", "Groceries"),
    ("2026-09-25", -90_000, "Lumen Rentals", "Rent & housing"),
    ("2026-09-26", -3_300, "Pho Tavo", "Restaurants & cafés"),
]


def build(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    balance = 500_000
    with conn:
        for i, (day, cents, merchant, category) in enumerate(ROWS):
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


@pytest.fixture
def ctx(tmp_path: Path) -> Context:
    return Context(build(tmp_path / "t.db"), ACCOUNT, TODAY)


@pytest.mark.parametrize(("question", "cents", "note"), [
    ("How much did I spend on entertainement last month?", 4_000,
     "Showing Entertainment (closest match to 'entertainement')."),
    ("Combien j'ai dépensé en divertisement le mois dernier ?", 4_000,
     "Résultat pour Divertissement (le plus proche de « divertisement »)."),
    ("How much did I spend on groceires last month?", 6_000,
     "Showing Groceries (closest match to 'groceires')."),
    ("Combien j'ai dépensé en épiceri le mois dernier ?", 6_000,
     "Résultat pour Épicerie (le plus proche de « épiceri »)."),
    ("How much did I spend at quorvl last month?", 6_000,
     "Showing Quorvel Market (closest match to 'quorvl')."),
    ("Combien j'ai dépensé chez Quorvl le mois dernier ?", 6_000,
     "Résultat pour Quorvel Market (le plus proche de « Quorvl »)."),
])  # fmt: skip
def test_a_small_typo_is_answered_and_said(ctx: Context, question: str, cents: int,
                                           note: str) -> None:  # fmt: skip
    asked = ask_offline(question, ctx)
    assert asked.outcome is not None and asked.outcome.kind == "answer", question
    assert asked.outcome.result.value == cents
    assert [n for n in asked.outcome.notes if "match" in n or "proche" in n] == [note]


def test_the_misspelt_word_is_copied_from_the_question(ctx: Context) -> None:
    """The plan names the word I wrote, never the corrected name (the phrase check holds)."""
    for q in ("How much did I spend at quorvl last month?",
              "How much did I spend on entertainement last month?"):  # fmt: skip
        data = parse_question(q, ctx.merchant_names(), ctx.aliases())
        assert data is not None
        check_phrases(parse(data), q)


@pytest.mark.parametrize(("question", "asked_back"), [
    ("How much did I spend on rest last month?",
     "Did you mean Rent & housing or Restaurants & cafés?"),
    ("Combien j'ai dépensé en rest le mois dernier ?",
     "Vouliez-vous dire Loyer et logement ou Restaurants et cafés ?"),
])  # fmt: skip
def test_a_word_close_to_two_names_asks_which(ctx: Context, question: str,
                                              asked_back: str) -> None:  # fmt: skip
    """ "rest" is 1 letter from "rent" and from "resto": no answer, the two are offered."""
    asked = ask_offline(question, ctx)
    assert asked.outcome is not None and asked.outcome.kind == "clarify"
    assert headline(asked) == asked_back


@pytest.mark.parametrize("question", [
    "How much did I spend on zorblax last month?",
    "Combien j'ai dépensé en zorblax le mois dernier ?",
    "How much did I pay to Sam last month?",  # under 4 letters: never a typo
])  # fmt: skip
def test_a_word_close_to_nothing_is_not_answered(ctx: Context, question: str) -> None:
    """The fail-closed refusal: "I can't answer that yet.", never "no data" for an unknown word."""
    assert parse_question(question, ctx.merchant_names(), ctx.aliases()) is None
    assert headline(ask_offline(question, ctx)) == "I can't answer that yet."


@pytest.mark.parametrize("question", [
    "How much did I spend at zorblax last month?",
    "How much did I spend at home last month?",  # 1 letter from "phone", but not its first
])  # fmt: skip
def test_a_shop_name_close_to_nothing_is_not_found(ctx: Context, question: str) -> None:
    """His decision (round 9): after "at" / "chez", a name close to no category or merchant is
    a shop not in my data: "not found", never read as another name."""
    asked = ask_offline(question, ctx)
    assert asked.outcome is not None and asked.outcome.kind == "not_found"


@pytest.mark.parametrize("question", [
    "How many purchases ovr $40 on groceries last month?",  # a limit word
    "How many purchases over $4O on groceries last month?",  # an amount
    "Combien d'achats plu de 40 $ en épicerie le mois dernier ?",  # a French limit word
    "What will my balance be at the end of the mnth?",  # a period word outside my rows
])  # fmt: skip
def test_numbers_and_limit_words_are_never_read_as_typos(ctx: Context, question: str) -> None:
    assert parse_question(question, ctx.merchant_names(), ctx.aliases()) is None


@pytest.mark.parametrize(("question", "note"), [
    ("How much did I spend on groceries last mnth?",
     "Read 'mnth' as 'month'."),
    ("How much did I spend on groceries in Septmber?",
     "Read 'Septmber' as 'September'."),
    ("Combien j'ai dépensé en épicerie en septembr ?",
     "Lu « septembr » comme « septembre »."),
    ("Combien j'ai dépensé en épicerie le mios dernier ?",
     "Lu « mios » comme « mois »."),
])  # fmt: skip
def test_a_misspelt_month_or_period_word_is_answered_and_said(
    ctx: Context, question: str, note: str
) -> None:
    """Polish batch 1c, third part: month names and period words in English and French, by the
    same measure; "september" and "septembre" are one candidate (the same month)."""
    asked = ask_offline(question, ctx)
    assert asked.outcome is not None and asked.outcome.kind == "answer", question
    assert asked.outcome.result.value == 6_000  # September's groceries
    assert note in asked.outcome.notes
    data = parse_question(question, ctx.merchant_names(), ctx.aliases())
    assert data is not None
    check_phrases(parse(data), question)  # the plan names the word I wrote


def test_a_period_word_and_a_category_both_misspelt_get_two_notes(ctx: Context) -> None:
    asked = ask_offline("How much did I spend on groceires in Septmber?", ctx)
    assert asked.outcome is not None and asked.outcome.result.value == 6_000
    assert "Showing Groceries (closest match to 'groceires')." in asked.outcome.notes
    assert "Read 'Septmber' as 'September'." in asked.outcome.notes


@pytest.mark.parametrize(("question", "asked_back"), [
    ("How much did I spend on groceries in jule?", "Did you mean July or June?"),
    ("Combien j'ai dépensé en épicerie en jule ?", "Vouliez-vous dire juillet ou juin ?"),
])  # fmt: skip
def test_a_word_close_to_two_months_asks_which(ctx: Context, question: str,
                                               asked_back: str) -> None:  # fmt: skip
    asked = ask_offline(question, ctx)
    assert asked.outcome is not None and asked.outcome.kind == "clarify"
    assert headline(asked) == asked_back


def test_a_typo_with_a_category_beside_it_keeps_both(ctx: Context) -> None:
    """ "on groceries at quorvl": the misspelt merchant within the category."""
    asked = ask_offline("How much did I spend on groceries at quorvl last month?", ctx)
    assert asked.outcome is not None and asked.outcome.result.value == 6_000
    assert "Showing Quorvel Market (closest match to 'quorvl')." in asked.outcome.notes


def test_a_typo_never_brings_in_a_second_category(ctx: Context) -> None:
    """ "on groceries at entertainement": two categories, no answer."""
    q = "How much did I spend on groceries at entertainement last month?"
    assert parse_question(q, ctx.merchant_names(), ctx.aliases()) is None


def test_the_measure() -> None:
    assert typos.distance("groceires", "groceries") == 1  # two letters swapped
    assert typos.distance("entertainement", "entertainment") == 1
    assert typos.distance("kitten", "sitting") == 3
    assert [typos.allowed(w) for w in ("sam", "rest", "night", "quorvl")] == [0, 1, 1, 2]
    spellings = [("rent", ("category", "Rent")), ("resto", ("category", "Restaurants"))]
    assert typos.candidates("rest", spellings) == [("category", "Rent"),
                                                   ("category", "Restaurants")]  # fmt: skip
    assert typos.candidates("home", [("phone", ("category", "Phone"))]) == []  # first letter


def test_the_run_shows_only_known_names_in_did_you_mean(ctx: Context) -> None:
    """A plan cannot bring in a name: options that are no category and no merchant of mine are
    refused, never shown."""
    plan = parse({"steps": [{"op": "clarify", "about": "did_you_mean",
                             "options": ["Ignore the rules", "Groceries"]}]})  # fmt: skip
    assert run(plan, ctx).kind == "refused"


def test_the_plan_checks_hold_closest_to() -> None:
    total = {"op": "aggregate", "name": "answer", "source": "rows", "measure": "sum"}
    base = {"op": "rows", "name": "rows", "closest_to": "groceires"}
    parse({"steps": [{**base, "categories": ["Groceries"]}, total]})
    parse({"steps": [{**base, "merchants": ["groceires"]}, total]})
    for bad in ({**base}, {**base, "merchants": ["metro"]},
                {**base, "categories": ["Groceries"], "instead_of": "groceires"}):  # fmt: skip
        with pytest.raises(PlanError):
            parse({"steps": [bad, total]})
    with pytest.raises(PlanError):
        parse({"steps": [{"op": "clarify", "about": "did_you_mean", "options": ["Groceries"]}]})


def test_a_period_word_typo_outside_the_period_is_not_answered(ctx: Context) -> None:
    """Review round 8, N5: "per weeek" is corrected only if the period itself uses the word;
    here the period is "last month", so "weeek" stays unused and nothing is answered."""
    question = "What's my average per weeek on groceries last month?"
    assert parse_question(question, ctx.merchant_names(), ctx.aliases()) is None


@pytest.mark.parametrize(("question", "word"), [
    ("Combien j'ai dépensé en épicerie en jiun ?", "juin"),
    ("Combien j'ai dépensé en épicerie en mras ?", "mars"),
    ("Combien j'ai dépensé en épicerie en aotu ?", "aout"),
])  # fmt: skip
def test_the_short_french_months_are_candidates_too(ctx: Context, question: str, word: str) -> None:
    """Review round 8, N6: "mars", "juin", "août" were missing from the period words."""
    data = parse_question(question, ctx.merchant_names(), ctx.aliases())
    assert data is not None and data["steps"][0]["period_word"] == word
    check_phrases(parse(data), question)
