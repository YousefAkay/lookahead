"""'How I worked it out': a checked plan in plain words, written by code from the plan's fields.

Nothing here comes from the plan's author as free text: every word is fixed wording or a value
of a checked field (a category from the fixed list, a number, a day). Steps are named by their
number, never by the name the plan gives them. The only text copied from the plan is a name
phrase, which `plan.check_phrases` has already found in my own question.
The refusal and ask-back messages are fixed sentences chosen by a reason code.
"""

from calendar import month_name
from collections.abc import Callable
from datetime import date

from lookahead.ask.plan import (
    Aggregate,
    Amount,
    Budget,
    CannotAnswer,
    Change,
    Clarify,
    Compare,
    Day,
    Forecast,
    Group,
    ListRows,
    Period,
    Plan,
    Recurring,
    Rows,
    SafeToSpend,
    Top,
    WhatIf,
)

REFUSALS: dict[str, str] = {
    "advice": "I can't give advice or opinions. I can only work out figures from your data.",
    "not_in_data": "I can't answer that: it is not something your bank data shows.",
    "beyond_horizon": "I can't answer that: I forecast only 30 days ahead of your data.",
    "unsupported": "I can't answer that yet.",
    # Not a plan's reason: said by the run when the data cannot answer at all.
    "no_categories": "Ask needs categories first: run the categorizer (Transactions page).",
    "no_data": "There is no data for this account yet: import a bank export first.",
    "before_forecast": "I can't answer that: the forecast starts the day after your data ends.",
    "no_amount": "I can't answer that: the amount it needs came out empty (no matching rows).",
    "no_budget": "You have no budget set for that. Set one on the Budgets tab first.",
    "negative_amount": "I can't use that amount: it came out below zero.",
}
# A plan that still fails its checks after the one retry (his reading, 2026-11-21): not a
# refusal, so it is said differently from "I can't answer that yet".
COULD_NOT_PLAN = "I couldn't work that question out. Try asking it another way."
CLARIFY: dict[str, str] = {
    "subject": "Which category, merchant or payment do you mean? Try asking again with a name.",
    "period": "Which period do you mean? Try asking again with a month, a year or 'last month'.",
    "amount": "Which amount do you mean? Try asking again with a dollar figure.",
    "which_one": "That could mean more than one thing. Try asking again more precisely.",
    "did_you_mean": "Ask which of the names close to the word was meant.",
}
# Category names in French, for the notes said in a French question's language.
CATEGORY_FR: dict[str, str] = {
    "Income": "Revenus",
    "Rent & housing": "Loyer et logement",
    "Groceries": "Épicerie",
    "Restaurants & cafés": "Restaurants et cafés",
    "Food delivery": "Livraison de repas",
    "Transport": "Transport",
    "Phone, internet & utilities": "Téléphone, internet et services",
    "Subscriptions": "Abonnements",
    "Shopping": "Magasinage",
    "Health & pharmacy": "Santé et pharmacie",
    "Personal care": "Soins personnels",
    "Education": "Études",
    "Entertainment": "Divertissement",
    "Gifts & donations": "Cadeaux et dons",
    "Transfers": "Virements",
    "Fees & interest": "Frais et intérêts",
    "Cash": "Argent comptant",
}
# Examples the offline parser answers (every chip is tested on the demo data). What-ifs and
# comparisons are added when the LLM is on (step 8).
EXAMPLES: tuple[str, ...] = (
    "How much did I spend on groceries last month?",
    "What were my top 5 categories this year?",
    "What will my balance be in 2 weeks?",
    "What is the chance I go below my buffer this month?",
    "How much is safe to spend?",
    "How am I doing on my Shopping budget?",
    "What are my recurring payments?",
)
MEASURE: dict[str, str] = {
    "sum": "total",
    "average": "average",
    "count": "number of rows",
    "max": "largest",
    "min": "smallest",
}


def money(dollars: float) -> str:
    return f"${dollars:,.2f}".replace(".00", "")


def quoted(phrase: str) -> str:
    return f"“{phrase}”"


def period_words(p: Period | None) -> str:
    if p is None or p.kind == "all":
        return "all your data"
    k = p.kind
    simple = {
        "today": "today",
        "yesterday": "yesterday",
        "this_week": "this week so far (from Monday)",
        "last_week": "last week (Monday to Sunday)",
        "this_month": "this month so far",
        "last_month": "last month",
        "this_year": "this year so far",
        "last_year": "last year",
    }
    if k in simple:
        return simple[k]
    if k == "last_n_days":
        return f"the last {p.n} days"
    if k == "last_n_weeks":
        return f"the last {p.n} full weeks"
    if k == "last_n_months":
        return f"the last {p.n} full months"
    if k == "month":
        return f"{month_name[p.month or 1]} {p.year}"
    if k == "named_month":
        return f"{month_name[p.month or 1]} (the latest one)"
    if k == "year":
        return f"{p.year}"
    if k == "range":
        return f"from {p.start} to {p.end}"
    if k == "since_named":
        return f"since {month_name[p.month or 1]} {p.day} (the latest one)"
    return f"since {p.start}"  # since


def day_words(d: Day) -> str:
    k = d.kind
    if k == "tomorrow":
        return "tomorrow"
    if k == "in_days":
        return f"in {d.n} days"
    if k == "date":
        return f"on {d.date}"
    if k == "day_of_month":
        return f"on the next {_ordinal(d.day or 1)}"
    if k == "named_date":
        return f"on the next {month_name[d.month or 1]} {d.day}"
    if k == "end_of_week":
        return "at the end of this week (Sunday)"
    return "at the end of this month"


def until_words(d: Day | None) -> str:
    """The end of a window: "by the end of this month", or the forecast's 30 days."""
    if d is None:
        return "over the next 30 days"
    if d.kind == "in_days":
        return f"within the next {d.n} days"
    words = day_words(d)
    for lead in ("on the ", "on ", "at the ", "at "):
        if words.startswith(lead):
            return "by " + ("the " if lead.endswith("the ") else "") + words[len(lead) :]
    return f"by {words}"


def _ordinal(n: int) -> str:
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


Ref = Callable[[str], str]


def _no_ref(name: str) -> str:
    return "an earlier step"


def step_ref(plan: Plan) -> Ref:
    """How a step points at an earlier one on the page: by its number ("step 2"), never by the
    name the plan's author gave it (a name is free text and never reaches the page)."""
    numbers = {s.name: i for i, s in enumerate(plan.steps, start=1)}
    return lambda name: f"step {numbers[name]}" if name in numbers else "an earlier step"


def amount_words(a: Amount, ref: Ref = _no_ref) -> str:
    return money(a.dollars) if a.dollars is not None else f"the result of {ref(a.ref or '')}"


def instead_note(phrase: str, category: str) -> str:
    """Said when a name after "at" / "chez" is no merchant of my data but is a category word:
    the answer is for the category, and never silently (polish batch 1b)."""
    return f"No merchant called {phrase}; showing {category} instead."


ENGLISH_MONTHS = (
    "january february march april may june july august september october november december".split()
)
FRENCH_MONTHS = (
    "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
)
PLAIN_FRENCH_MONTHS = {"fevrier": "février", "aout": "août", "decembre": "décembre"}
ACCENTED = {"annee": "année", "annees": "années"}


def shown_name(name: str, language: str) -> str:
    """A category in the question's language (French names for a French question); a month in
    the question's language (English capitalized, French with its accents); a period word with
    its accents; a merchant as it is."""
    month = PLAIN_FRENCH_MONTHS.get(name, name)
    for months in (ENGLISH_MONTHS, FRENCH_MONTHS):
        if month in months:
            i = months.index(month)
            return FRENCH_MONTHS[i] if language == "fr" else ENGLISH_MONTHS[i].capitalize()
    if name in ACCENTED:
        return ACCENTED[name]
    return CATEGORY_FR.get(name, name) if language == "fr" else name


def over_so_far_words(category: str | None, month: date | None) -> str:
    """The "did I go over" step in plain words; the run names the budget month once it is known."""
    which = f"your {category} budget" if category else "each of your budgets"
    when = f"in {month:%B} (the budget month)" if month else "in the budget month"
    return f"Spent so far {when} against {which}: over or not yet."


def budget_word(category: str) -> str:
    """A category as it reads before "budget" ("a grocery budget", "a shopping budget")."""
    return {"Groceries": "grocery"}.get(category, category.lower())


def closest_note(phrase: str, name: str, language: str) -> str:
    """Said whenever a misspelt word is read as the one name it is close to (polish batch 1c)."""
    if language == "fr":
        return f"Résultat pour {shown_name(name, language)} (le plus proche de « {phrase} »)."
    return f"Showing {shown_name(name, language)} (closest match to '{phrase}')."


def period_note(phrase: str, word: str, language: str) -> str:
    """Said when a misspelt month or period word is read as the one it is close to."""
    if language == "fr":
        return f"Lu « {phrase} » comme « {shown_name(word, language)} »."
    return f"Read '{phrase}' as '{shown_name(word, language)}'."


def did_you_mean(options: list[str], language: str) -> str:
    """Asked when a misspelt word is close to two or more names."""
    shown = [shown_name(o, language) for o in options]
    if language == "fr":
        return f"Vouliez-vous dire {', '.join(shown[:-1])} ou {shown[-1]} ?"
    return f"Did you mean {', '.join(shown[:-1])} or {shown[-1]}?"


def _rows(s: Rows) -> str:
    direction = {"out": "money out", "in": "money in", "both": "money in and out"}[s.direction]
    parts = [f"Find {direction}"]
    if s.categories:
        parts.append(f"in {' or '.join(s.categories)}")
    if s.merchants and s.closest_to is not None:
        parts.append(f"at the merchant closest to {quoted(s.closest_to)}")
    elif s.merchants:
        parts.append(f"at merchants matching {' or '.join(quoted(m) for m in s.merchants)}")
    if s.kinds:
        parts.append(f"of kind {' or '.join(s.kinds)}")
    if s.min_dollars is not None:
        parts.append(f"of {money(s.min_dollars)} or more")
    if s.max_dollars is not None:
        parts.append(f"of at most {money(s.max_dollars)}")
    text = " ".join(parts[:2]) + "".join(f", {p}" for p in parts[2:])
    text += f", {period_words(s.period)}"
    if "transfer" not in s.kinds and "Transfers" not in s.categories:
        text += "; transfers between accounts left out"
    return text + "."


def _change(c: Change, ref: Ref = _no_ref) -> str:
    if c.kind in ("category", "everyday"):
        what = f"on {c.category}" if c.kind == "category" else "on everyday spending"
        size = amount_words(c.amount, ref) + " a month" if c.amount else f"{c.percent:g}%"
        return f"spend {size} {c.direction} {what}"
    if c.kind == "cancel":
        return f"stop the recurring payment {quoted(c.target or '')}"
    if c.kind == "swap":
        assert c.amount is not None
        return f"pay {amount_words(c.amount, ref)} each time for {quoted(c.target or '')}"
    assert c.amount is not None
    when = day_words(c.day) if c.day else "on the first forecast day"
    way = "a deposit" if c.direction == "in" else "a payment"
    return f"add {way} of {amount_words(c.amount, ref)} {when}"


def step_words(step: object, ref: Ref = _no_ref) -> str:
    """One step in plain words. Earlier steps are named by `ref` (their number on the page)."""
    if isinstance(step, Rows):
        return _rows(step)
    if isinstance(step, Group):
        return (f"Group {ref(step.source)} by {step.by}: the "
                f"{MEASURE[step.measure]} of each.")  # fmt: skip
    if isinstance(step, Aggregate):
        return f"The {MEASURE[step.measure]} of {ref(step.source)}."
    if isinstance(step, Top):
        return f"The {step.n} {step.order} of {ref(step.source)}."
    if isinstance(step, Compare):
        a, b = ref(step.a).capitalize(), ref(step.b)
        return {
            "difference": f"{a} minus {b}.",
            "percent_change": f"The change from {b} to {a.lower()}, in percent.",
            "share": f"{a} as a percent of {b}.",
        }[step.how]
    if isinstance(step, ListRows):
        return f"List {ref(step.source)}, {step.order} first, up to {step.limit} rows."
    if isinstance(step, Forecast):
        until = until_words(step.until)
        if step.measure == "balance_on":
            assert step.on is not None
            return f"Forecast your balance at the end of the day {day_words(step.on)}."
        if step.measure == "lowest":
            return f"Forecast your lowest balance (the middle future's), {until}."
        below = amount_words(step.below, ref) if step.below else "your safety buffer"
        return f"Forecast the chance of going below {below} on some day, {until}."
    if isinstance(step, WhatIf):
        changes = "; ".join(_change(c, ref) for c in step.changes)
        return (f"What if you {changes}? Compare your lowest balance and the chance of going "
                "below your buffer over the next 30 days, as things are now and with the "
                "change (the same simulated futures).")  # fmt: skip
    if isinstance(step, Budget):
        if step.asks == "over_so_far":
            return over_so_far_words(step.category, None)
        return (f"Your {step.category} budget this month." if step.category
                else "All your budgets this month.")  # fmt: skip
    if isinstance(step, SafeToSpend):
        return "Safe to spend (the same figure as Home)."
    if isinstance(step, Recurring):
        which = {"out": "payments", "in": "deposits", "both": "payments and deposits"}
        found = f" matching {quoted(step.find)}" if step.find else ""
        return f"Your recurring {which[step.direction]}{found}."
    if isinstance(step, CannotAnswer):
        return REFUSALS[step.reason]
    if isinstance(step, Clarify):
        return CLARIFY[step.about]
    raise TypeError(f"unknown step {type(step).__name__}")


def plan_words(plan: Plan) -> list[str]:
    """Numbered lines, one per step; a later step points at an earlier one by its number."""
    ref = step_ref(plan)
    return [f"{i}. {step_words(step, ref)}" for i, step in enumerate(plan.steps, start=1)]
