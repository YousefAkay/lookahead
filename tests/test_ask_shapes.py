"""Polish batch 2-3: questions read by their sentence shape, never by adding words to the grammar
list. "Did I go over my grocery budget?" (in September so far, "You don't have a grocery budget
set." when there is none), a leading "show me", the passive "has been spent", "how many times per
month", "a risk ... by the end of the month" and "how many purchases did I make", in English and
French. Questions close to them that the parser cannot answer correctly stay refused."""

import sqlite3
from pathlib import Path
from typing import Any

import pytest

from lookahead.ask.answer import ask_offline, headline, result_table
from lookahead.ask.offline import parse_question
from lookahead.ask.plan import check_phrases, parse
from lookahead.ask.run import Context
from lookahead.budgets import set_limit

NAMES = ("Metro", "Quorvel Market", "Pho Tavo")


def plan_of(question: str) -> dict[str, Any]:
    data = parse_question(question, NAMES)
    assert data is not None, question
    check_phrases(parse(data), question)
    return data


ROWS_METRO_LAST_MONTH = {"op": "rows", "name": "rows", "direction": "out",
                         "merchants": ["metro"], "period": {"kind": "last_month"}}  # fmt: skip


@pytest.mark.parametrize(
    ("question", "category", "language"),
    [
        ("Did I go over my grocery budget?", "Groceries", "en"),
        ("Have I gone over my grocery budget this month?", "Groceries", "en"),
        ("Est-ce que j'ai dépassé mon budget d'épicerie ?", "Groceries", "fr"),
        ("Ai-je dépassé mon budget d'épicerie ?", "Groceries", "fr"),
        ("Did I go over my budget?", None, "en"),
        ("J'ai dépassé mon budget ?", None, "fr"),
    ],
)
def test_did_i_go_over_my_budget(question: str, category: str | None, language: str) -> None:
    plan = plan_of(question)
    step = {"op": "budget", "name": "answer", "asks": "over_so_far"}
    if category is not None:
        step["category"] = category
    assert plan == {"steps": [step], "language": language}


@pytest.mark.parametrize(
    "question",
    ["Show me how much I spent at Metro last month",
     "Montre-moi combien j'ai dépensé chez Metro le mois dernier"],
)  # fmt: skip
def test_show_me_how_much(question: str) -> None:
    assert plan_of(question)["steps"] == [
        ROWS_METRO_LAST_MONTH,
        {"op": "aggregate", "name": "answer", "source": "rows", "measure": "sum"},
    ]


@pytest.mark.parametrize(
    "question", ["Show me my biggest purchase", "Montre-moi mon plus gros achat"]
)
def test_show_me_my_biggest_purchase(question: str) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "rows", "name": "rows", "direction": "out"},
        {"op": "aggregate", "name": "answer", "source": "rows", "measure": "max"},
    ]


@pytest.mark.parametrize(
    "question", ["How much has been spent on groceries?", "Combien a été dépensé en épicerie ?"]
)
def test_the_passive(question: str) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "rows", "name": "rows", "direction": "out", "categories": ["Groceries"]},
        {"op": "aggregate", "name": "answer", "source": "rows", "measure": "sum"},
    ]


@pytest.mark.parametrize(
    "question",
    ["How many times per month did I go to Metro?",
     "Combien de fois par mois je vais chez Metro ?"],
)  # fmt: skip
def test_how_many_times_per_month(question: str) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "rows", "name": "rows", "direction": "out", "merchants": ["metro"]},
        {"op": "group", "name": "answer", "source": "rows", "by": "month", "measure": "count"},
    ]


@pytest.mark.parametrize(
    "question",
    [
        "Risque de passer sous zéro d'ici la fin du mois ?",
        "Il y a un risque de passer sous zéro d'ici la fin du mois ?",
        "Y a-t-il un risque de passer sous zéro d'ici la fin du mois ?",
        "Is there a risk I go below zero by the end of the month?",
        "Is there a risk of going below zero by the end of the month?",
    ],
)
def test_risk_by_the_end_of_the_month(question: str) -> None:
    assert plan_of(question)["steps"] == [
        {"op": "forecast", "name": "answer", "measure": "chance_below", "below": {"dollars": 0},
         "until": {"kind": "end_of_month"}},
    ]  # fmt: skip


@pytest.mark.parametrize(
    "question",
    ["How many purchases did I make at Metro last month?",
     "Combien d'achats j'ai faits chez Metro le mois dernier ?"],
)  # fmt: skip
def test_how_many_purchases_did_i_make(question: str) -> None:
    # a count of rows, never a dollar total (the French one was a dollar total before)
    assert plan_of(question)["steps"] == [
        ROWS_METRO_LAST_MONTH,
        {"op": "aggregate", "name": "answer", "source": "rows", "measure": "count"},
    ]


@pytest.mark.parametrize(
    "question",
    [
        # a future question, never in September so far
        "Combien vais-je dépenser en épicerie ce mois-ci ?",
        "Combien de fois je vais chez Metro le mois prochain ?",
        "Show me my biggest purchase next month",
        # "did I go over" is answered for this month only, and never by an amount
        "Did I go over my grocery budget last month?",
        "Did I go over my grocery budget by $50?",
        "Est-ce que je vais dépasser mon budget d'épicerie ?",
        # money in, or a limit the passive does not read
        "How much has been paid to me?",
        "How much had been spent by June?",
        "How many purchases have I made at Metro?",
        # "est-ce que" is a question marker; a comparison's "que" is still not answered
        "Est-ce que j'ai dépensé plus que 100 $ ?",
        # an order with nothing it can show
        "Montre-moi mon solde",
        "Show me how much I can spend",
        "Il y a un risque que je passe sous zéro ?",
        # budgets are by category: a merchant named is not one (review 2-3, B1)
        "Did I go over my budget at Metro?",
        "Ai-je dépassé mon budget chez Metro ?",
        # "je vais" is read only in a count of visits (review 2-3, B2)
        "Combien je vais au total dépenser chez Metro ce mois-ci ?",
        "Combien je vais au resto par mois ?",
        "Combien je vais chez Metro ?",
    ],
)
def test_close_questions_stay_refused(question: str) -> None:
    assert parse_question(question, NAMES) is None


def test_going_over_in_the_future_is_still_the_pace() -> None:
    assert plan_of("Am I going to go over my grocery budget?")["steps"] == [
        {"op": "budget", "name": "answer", "category": "Groceries"}
    ]


# --- End to end on the hand-worked account (tests/test_ask_hand.py: $10.00 at Quorvel Market,
# category Groceries, every day; September so far = 14 days = $140.00; August = 31 purchases) ---


@pytest.fixture
def hand(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Context:
    """The hand-worked account, forecast on v1 as tests/test_ask_hand.py does."""
    from lookahead.ask import engine
    from lookahead.forecast.path import V1_OPTIONS
    from tests.test_ask_hand import ACCOUNT, KEY, TODAY, build

    real = engine.build_forecast
    monkeypatch.setattr(engine, "build_forecast",
                        lambda *a, **k: real(*a, **{"options": V1_OPTIONS, **k}))  # fmt: skip
    return Context(build(tmp_path / "hand.db"), ACCOUNT, TODAY, KEY)


def said(question: str, ctx: Context) -> str:
    asked = ask_offline(question, ctx)
    assert asked.outcome is not None and asked.outcome.kind == "answer", question
    return headline(asked)


def limit(ctx: Context, category: str, cents: int) -> None:
    conn: sqlite3.Connection = ctx.conn
    set_limit(conn, ctx.account, category, cents)


@pytest.mark.slow
def test_over_budget_answers(hand: Context) -> None:
    en, fr = "Did I go over my grocery budget?", "Est-ce que j'ai dépassé mon budget d'épicerie ?"
    assert said(en, hand) == "You don't have a grocery budget set."
    assert said(fr, hand) == "Vous n'avez pas de budget Épicerie."
    assert said("Did I go over my budget?", hand) == "You don't have a budget set."
    assert said("Ai-je dépassé mon budget ?", hand) == "Vous n'avez aucun budget."
    limit(hand, "Groceries", 10_000)
    assert said(en, hand) == (
        "Yes, over by $40.00: $140.00 spent of $100.00 (Groceries), in September so far."
    )
    assert said(fr, hand) == (
        "Oui, dépassé de $40.00 : $140.00 dépensés sur $100.00 (Épicerie), "
        "en septembre jusqu'à présent.")  # fmt: skip
    limit(hand, "Groceries", 25_000)
    assert said(en, hand) == "Not yet: $140.00 spent of $250.00 (Groceries), in September so far."
    assert said(fr, hand) == (
        "Pas encore : $140.00 dépensés sur $250.00 (Épicerie), en septembre jusqu'à présent."
    )
    limit(hand, "Groceries", 14_000)  # exactly at the limit is not over, as the Budgets tab says
    assert said(en, hand).startswith("Not yet: $140.00 spent of $140.00")
    # a budget set for another category is not the grocery one
    limit(hand, "Shopping", 5_000)
    assert said("Did I go over my shopping budget?", hand).startswith("Not yet: $0.00 spent")
    assert said("Did I go over my health budget?", hand) == (
        "You don't have a health & pharmacy budget set."
    )
    assert said("Did I go over my entertainment budget?", hand) == (
        "You don't have an entertainment budget set."
    )
    # no budget: a sentence and no table
    asked = ask_offline("Did I go over my education budget?", hand)
    assert asked.outcome is not None and result_table(asked.outcome.result) is None


@pytest.mark.slow
def test_the_other_shapes_answer_on_the_hand_account(hand: Context) -> None:
    month = "You spent $310.00 (at Quorvel Market, last month)."
    assert said("Show me how much I spent at Quorvel Market last month", hand) == month
    assert (
        said("Montre-moi combien j'ai dépensé chez Quorvel Market le mois dernier", hand) == month
    )
    # 137 days x $10.00
    total = "You spent $1,370.00 (in Groceries, all your data)."
    assert said("How much has been spent on groceries?", hand) == total
    assert said("Combien a été dépensé en épicerie ?", hand) == total
    count = "31 transactions (at Quorvel Market, last month)."
    assert said("How many purchases did I make at Quorvel Market last month?", hand) == count
    assert said("Combien d'achats j'ai faits chez Quorvel Market le mois dernier ?", hand) == count
    for q in ("Show me my biggest purchase", "Montre-moi mon plus gros achat"):
        assert said(q, hand).startswith("The largest was $100.00 at Lumen Hydro")
    for q in ("How many times per month did I go to Quorvel Market?",
              "Combien de fois par mois je vais chez Quorvel Market ?"):  # fmt: skip
        asked = ask_offline(q, hand)
        assert asked.outcome is not None and asked.outcome.kind == "answer"
        pairs = dict(asked.outcome.result.pairs)
        assert pairs["2026-08"] == 31 and pairs["2026-09"] == 14
    # $1,130.00 at the start, $10.00 a day, no bill before October: never below zero
    for q in ("Risque de passer sous zéro d'ici la fin du mois ?",
              "Is there a risk I go below zero by the end of the month?"):  # fmt: skip
        assert said(q, hand).startswith("A 0% chance your balance goes below $0.00")


@pytest.mark.parametrize(
    ("names", "aliases"),
    [
        (("Metro", "Pho Tavo"), None),  # the shop stored under the category word itself
        (("Metro Plus", "Pho Tavo"), None),  # a longer stored name
        (("Metro Plus Plateau",), None),
        (("Marche Quorvel 123",), {"metro": "Marche Quorvel 123"}),  # a spelling I joined
        (("Pho Tavo",), None),  # no such shop: never the Transport budget either
    ],
)
@pytest.mark.parametrize(
    "question",
    [
        "Did I go over my budget at Metro?",
        "Did I go over my grocery budget at Metro?",
        "Ai-je dépassé mon budget chez Metro ?",
        "Est-ce que j'ai dépassé mon budget d'épicerie chez Metro ?",
        "Am I going to go over my budget at Metro?",
        "Où en est mon budget chez Metro ?",
    ],
)
def test_a_budget_question_at_a_shop_is_refused(
    question: str, names: tuple[str, ...], aliases: dict[str, str] | None
) -> None:
    # budgets are by category: "at / chez <name>" is never read as the category word in it
    assert parse_question(question, names, aliases) is None


@pytest.mark.slow
def test_how_i_worked_it_out_names_the_budget_month(hand: Context) -> None:
    question = "Did I go over my grocery budget?"
    asked = ask_offline(question, hand)
    assert asked.outcome is not None
    assert asked.outcome.words == [
        "1. Spent so far in the budget month against your Groceries budget: over or not yet."
    ]  # no budget set: no month worked out
    limit(hand, "Groceries", 10_000)
    asked = ask_offline(question, hand)
    assert asked.outcome is not None
    assert asked.outcome.words == [
        "1. Spent so far in September (the budget month) against your Groceries budget: over or "
        "not yet."
    ]
    assert headline(asked).endswith("in September so far.")
