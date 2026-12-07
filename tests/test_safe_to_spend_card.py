"""Polish batch 2-6b: Home's Safe to spend card names one day for a dip (the middle future's, as
the Forecast warning says it), says "Below your buffer now" when the forecast starts below the
buffer, and its no-safe-amount sentence names the days it covers instead of a day of its own.
Made-up numbers only: no database."""

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any

from streamlit.testing.v1 import AppTest

from lookahead.safe_to_spend import MiddleDip, SafeToSpend, middle_dip, page_sentence, sentence

DAY = date(2026, 10, 2)
BUFFER = 20_000


def fake_forecast(p50: list[int], buffer: int = BUFFER, simulated: bool = True) -> Any:
    """Just what `middle_dip` reads: the middle future by day and the buffer."""
    days = tuple(DAY + timedelta(days=k) for k in range(len(p50)))
    sim = SimpleNamespace(days=days, p50=tuple(p50)) if simulated else None
    return SimpleNamespace(simulation=sim, buffer_cents=buffer)


def no_safe(start: int = 50_000, income: date | None = None) -> SafeToSpend:
    return SafeToSpend(None, DAY, DAY + timedelta(days=29), income, 4_319, BUFFER,
                       DAY + timedelta(days=20), 500, start)  # fmt: skip


# --- middle_dip, directly ---


def test_no_simulation_means_no_dip() -> None:
    assert middle_dip(fake_forecast([10_000], simulated=False)) is None


def test_a_middle_future_that_never_goes_below_the_buffer_has_no_dip() -> None:
    assert middle_dip(fake_forecast([50_000, 30_000, BUFFER, 25_000])) is None  # equal is not below


def test_the_dip_day_is_the_first_day_below_and_the_low_the_lowest_point() -> None:
    dip = middle_dip(fake_forecast([50_000, 30_000, 19_999, 5_000, 12_000, 40_000]))
    assert dip == MiddleDip(DAY + timedelta(days=2), DAY + timedelta(days=3), 5_000, 15_000)


def test_a_tie_for_the_lowest_point_takes_the_earliest_day() -> None:
    dip = middle_dip(fake_forecast([30_000, -1_000, 4_000, -1_000]))
    assert dip is not None and dip.low_day == DAY + timedelta(days=1) and dip.low_cents == -1_000
    assert dip.below_cents == BUFFER + 1_000


def test_starting_below_the_buffer_dips_on_the_first_day() -> None:
    dip = middle_dip(fake_forecast([15_000, 18_000, 25_000]))
    assert dip == MiddleDip(DAY, DAY, 15_000, 5_000)


# --- the sentence the card and its one-line copies show ---


def test_the_page_sentence_names_the_window_and_no_day_of_its_own() -> None:
    to_income = page_sentence(no_safe(income=DAY + timedelta(days=7)))
    assert to_income == ("No safe amount: even with no everyday spending, more than 1 in 5 "
                         "simulated futures go below your $200 buffer before your next expected "
                         "income on Oct 9.")  # fmt: skip
    plain = page_sentence(no_safe())
    assert plain.endswith("go below your $200 buffer in the next 30 days.")
    assert "before Oct 23" in sentence(no_safe())  # the no-spending day stays in `sentence` (Ask)
    assert "Oct 22" not in plain and "Oct 23" not in plain


def test_below_the_buffer_already_and_with_a_safe_amount_the_sentence_is_unchanged() -> None:
    below = no_safe(start=10_000)
    assert (
        page_sentence(below)
        == sentence(below)
        == ("No safe amount: your balance is already below your $200 buffer.")
    )
    room = SafeToSpend(5_000, DAY, DAY + timedelta(days=12), DAY + timedelta(days=13), 4_319,
                       BUFFER, None, 500, 50_000)  # fmt: skip
    assert page_sentence(room) == sentence(room)


# --- the card ---


def card(s: SafeToSpend, p50: list[int]) -> AppTest:
    def script(s: "Any", forecast: "Any") -> None:  # quoted: the script has no imports
        from app.theme import safe_to_spend_card

        safe_to_spend_card(s, forecast)

    at = AppTest.from_function(script, args=(s, fake_forecast(p50)), default_timeout=60).run()
    assert not at.exception, at.exception
    return at


def labels(at: AppTest) -> dict[str, tuple[str, str]]:
    return {m.label: (str(m.value), str(m.delta)) for m in at.metric}


def test_no_safe_amount_but_the_middle_future_never_dips_shows_the_sentence_only() -> None:
    at = card(no_safe(), [50_000] * 30)
    shown = labels(at)
    assert shown["Everyday spending you can afford"][0] == "No safe amount"
    assert not {"Possible shortfall", "Possible shortfall from",
                "Below your buffer at the lowest"} & set(shown)  # fmt: skip
    text = "\n".join(str(m.value) for m in at.markdown)
    assert "in the next 30 days" in text and "shortfall figures" not in text
    assert "At least 80 of every 100" not in text  # that note is about a safe amount


def test_a_dip_from_above_shows_one_day_the_middle_futures() -> None:
    p50 = [50_000] * 10 + [19_000] * 5 + [12_000] + [15_000] * 14
    at = card(no_safe(income=DAY + timedelta(days=7)), p50)
    shown = labels(at)
    assert shown["Possible shortfall from"][0] == "Oct 12"
    assert shown["Below your buffer at the lowest"] == (
        "$80.00",
        "the middle future: $120.00 on Oct 17, the Forecast page's lowest expected balance",
    )
    text = "\n".join(str(m.value) for m in at.markdown)
    assert "before your next expected income on Oct 9" in text  # the window, named
    assert "Oct 22" not in text and "Oct 23" not in text  # no no-spending day of its own


def test_a_low_on_the_last_day_is_still_falling() -> None:
    at = card(no_safe(), [50_000] * 10 + [19_000 - 100 * k for k in range(20)])
    delta = labels(at)["Below your buffer at the lowest"][1]
    assert delta.startswith("the middle future: $171.00 on Oct 31, the last day of the forecast, "
                            "and still falling")  # fmt: skip


def test_starting_below_the_buffer_says_below_your_buffer_now() -> None:
    at = card(no_safe(start=15_000), [15_000, 14_000, 25_000] + [30_000] * 27)
    shown = labels(at)
    assert shown["Possible shortfall"] == (
        "Below your buffer now",
        "the forecast starts under your $200 buffer",
    )
    assert "Possible shortfall from" not in shown
    text = "\n".join(str(m.value) for m in at.markdown)
    assert "already below your &#36;200 buffer" in text
