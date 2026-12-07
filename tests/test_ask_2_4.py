"""Polish batch 2-4: questions the offline Ask read wrong before this batch. Each is now answered
correctly or refused, in English and French: "How much was I paid" is money in (never spending,
and refused at a shop), "How much is my phone bill / rent" with no period is refused (it was an
all-time total), "my budget for / on / pour / au <a shop in my data>" is refused (it read the
category word in the shop's name), "combien de dépenses" counts, a count "on average" is refused
(it averaged dollars; an average count is not an answer the offline Ask gives), and "my biggest
purchases" lists the largest five (it gave one). "By June" / "jusqu'en juin" stay refused.
Made-up data only."""

from typing import Any

import pytest

from lookahead.ask.answer import ask_offline
from lookahead.ask.offline import parse_question
from lookahead.ask.plan import check_phrases, parse
from lookahead.ask.run import Context
from tests.test_ask_shapes import hand, said  # noqa: F401  (the fixture)

NAMES = ("Metro", "Quorvel Market", "Pho Tavo", "Bell Mobility")


def plan_of(question: str, names: tuple[str, ...] = NAMES) -> dict[str, Any]:
    data = parse_question(question, names)
    assert data is not None, question
    check_phrases(parse(data), question)
    return data


SUM = {"op": "aggregate", "name": "answer", "source": "rows", "measure": "sum"}
COUNT = {"op": "aggregate", "name": "answer", "source": "rows", "measure": "count"}


@pytest.mark.parametrize(
    ("question", "period"),
    [
        ("How much was I paid last month?", {"kind": "last_month"}),
        ("How much was I paid in September?", {"kind": "named_month", "month": 9}),
        ("Combien j'ai été payé le mois dernier ?", {"kind": "last_month"}),
        ("How much have I been paid last month?", {"kind": "last_month"}),
        ("J'ai été payé combien le mois dernier ?", {"kind": "last_month"}),
    ],
)
def test_was_i_paid_is_money_in(question: str, period: dict[str, Any]) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "rows", "name": "rows", "direction": "in", "period": period, "kinds": ["income"]},
        SUM,
    ]


@pytest.mark.parametrize(
    ("question", "merchant"),
    [("Combien d'achats chez Metro ?", "metro"),
     ("Combien de dépenses chez Metro ?", "metro"),
     ("Combien de transactions chez Metro ?", "metro")],
)  # fmt: skip
def test_combien_de_depenses_counts(question: str, merchant: str) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "rows", "name": "rows", "direction": "out", "merchants": [merchant]},
        COUNT,
    ]


@pytest.mark.parametrize(
    "question",
    ["What were my biggest purchases?", "What were my biggest expenses?",
     "Show me my biggest expenses", "What were my largest transactions?",
     "Quels sont mes plus gros achats ?"],
)  # fmt: skip
def test_biggest_purchases_lists_five(question: str) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "rows", "name": "rows", "direction": "out"},
        {"op": "list", "name": "answer", "source": "rows", "order": "largest", "limit": 5},
    ]


def test_the_biggest_purchase_is_still_one() -> None:
    assert plan_of("What was my biggest purchase last month?")["steps"][-1] == {
        "op": "aggregate",
        "name": "answer",
        "source": "rows",
        "measure": "max",
    }


@pytest.mark.parametrize(
    "question",
    [
        # money in at a shop: never its spending
        "How much was I paid at Metro?",
        # what a bill usually is: no offline plan gives it (was an all-time total)
        "How much is my phone bill?",
        "How much is my internet bill?",
        "How much is my rent?",
        "C'est combien ma facture de téléphone ?",
        "How much is Bell Mobility?",
        "How much does my phone bill cost?",
        # "by" / "jusqu'en": up to a month, not that month only
        "How much did I spend by June?",
        "How much had I spent by June?",
        "Combien j'ai dépensé jusqu'en juin ?",
        "Combien j'ai dépensé jusqu'à juin ?",
        # a budget question naming a shop of my data: budgets are by category
        "Did I go over my budget for Metro?",
        "Did I go over my budget on Metro?",
        "Did I go over my budget pour Metro?",
        "Est-ce que j'ai dépassé mon budget pour Metro ?",
        "Est-ce que j'ai dépassé mon budget au Metro ?",
        "Am I going to go over my budget for Metro?",
        # a count "on average": not an answer the offline Ask gives (it averaged dollars)
        "Combien d'achats en moyenne chez Metro ?",
        "Combien d'achats en moyenne chez Metro par mois ?",
        "How many purchases a week on average at Metro?",
        "How many $ do I spend on average per month at Metro?",
        # money in at a shop or in a category
        "How much was I paid for groceries?",
        "Combien j'ai été payé chez Metro ?",
        "Did I go over my budget aux Metro?",
        "Did I go over my budget sur Metro?",
    ],
)
def test_refused(question: str) -> None:
    assert parse_question(question, NAMES) is None


@pytest.mark.parametrize(
    ("question", "category", "language"),
    [
        ("Did I go over my budget for groceries?", "Groceries", "en"),
        ("Est-ce que j'ai dépassé mon budget au restaurant ?", "Restaurants & cafés", "fr"),
        ("Did I go over my grocery budget?", "Groceries", "en"),
    ],
)
def test_a_budget_for_a_category_still_answers(question: str, category: str,
                                                language: str) -> None:  # fmt: skip
    assert plan_of(question) == {
        "steps": [{"op": "budget", "name": "answer", "asks": "over_so_far", "category": category}],
        "language": language,
    }


def test_a_budget_au_metro_with_no_such_shop_is_the_category() -> None:
    # no shop called Metro in the data: "au métro" is the Transport budget, as before
    plan = plan_of("Est-ce que j'ai dépassé mon budget au Metro ?", ("Pho Tavo",))
    assert plan["steps"][0]["category"] == "Transport"


@pytest.mark.parametrize(
    "question",
    ["How much is my rent last month?", "How much is my phone bill in total?"],
)  # fmt: skip
def test_a_bill_with_a_period_or_a_total_still_answers(question: str) -> None:
    assert plan_of(question)["steps"][-1] == SUM


@pytest.mark.parametrize(
    ("question", "last"),
    [
        ("How much is my biggest purchase?", {"measure": "max"}),
        ("How much is my average grocery purchase?", {"measure": "average"}),
        ("How much does my rent cost on average?", {"measure": "average"}),
        ("How much is my rent per month?", {"by": "month", "measure": "sum"}),
        ("How much does my phone bill cost per month?", {"by": "month", "measure": "sum"}),
        ("How much is my income?", {"measure": "sum"}),
    ],
)
def test_how_much_is_with_what_it_asks_still_answers(question: str, last: dict[str, str]) -> None:
    # "how much is my ..." that says which number it wants (largest, average, per month, income)
    # is read as before
    step = plan_of(question)["steps"][-1]
    assert {k: step[k] for k in last} == last


def test_biggest_purchases_keep_the_shop_and_the_period() -> None:
    assert plan_of("What were my biggest purchases at Metro last month?")["steps"] == [
        {"op": "rows", "name": "rows", "direction": "out", "merchants": ["metro"],
         "period": {"kind": "last_month"}},
        {"op": "list", "name": "answer", "source": "rows", "order": "largest", "limit": 5},
    ]  # fmt: skip


# --- End to end on the hand-worked account (tests/test_ask_hand.py): $10.00 at Quorvel Market
# every day (Groceries), $100.00 to Lumen Hydro each month, no income ---


@pytest.mark.slow
def test_the_answers_on_the_hand_account(hand: Context) -> None:  # noqa: F811
    for q in ("How much was I paid last month?", "Combien j'ai été payé le mois dernier ?"):
        text = said(q, hand)
        assert "$0.00" in text and "310" not in text, text  # no income; never last month's spend
    for q in ("Combien de dépenses chez Quorvel Market le mois dernier ?",
              "Combien d'achats chez Quorvel Market le mois dernier ?"):  # fmt: skip
        assert said(q, hand) == "31 transactions (at Quorvel Market, last month)."
    asked = ask_offline("What were my biggest purchases?", hand)
    assert asked.outcome is not None and asked.outcome.kind == "answer"
    # the five Lumen Hydro bills
    assert list(asked.outcome.result.rows["amount_cents"]) == [-10_000] * 5


@pytest.mark.parametrize(
    "question",
    ["How much do I spend on groceries?", "How much did I spend on my phone bill last month?",
     "How much do I spend per month on groceries on average?"],
)  # fmt: skip
def test_how_much_do_i_spend_is_not_what_it_is(question: str) -> None:
    assert parse_question(question, NAMES) is not None
