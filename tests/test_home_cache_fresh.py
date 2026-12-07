"""Home keeps Safe to spend and its forecast until the data changes (polish batch 2-5), and must
never show an answer older than the database. The case: a late posting (an older purchase that
arrives in a later import) moves the forecast's everyday spending but not its start (the last
row) or its placed payments; Home's Safe to spend card and shortfall line must match the Forecast
page at once. Marking a card payment as going to my own account is no such case: a one-off bill
payment is not everyday spending, so the forecast does not move (checked below). Made-up data
only, in a temporary folder."""

import re
from datetime import date, datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from lookahead.db import connect
from lookahead.forecast.path import build_forecast, everyday_spend_per_day
from lookahead.ingest.scotiabank import parse_export
from lookahead.ingest.store import store_exports
from lookahead.resolve import mark_own_account

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = "synthetic-B"
INSERT = (
    "INSERT INTO transactions (account, posted_date, amount_cents, description, sub_description,"
    " balance_after_cents, fingerprint, source_file, imported_at)"
    " VALUES (?, ?, ?, ?, ?, 0, ?, 'late.csv', '2026-10-01')"
)


@pytest.fixture
def own_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    db = tmp_path / "private" / "lookahead.db"
    db.parent.mkdir()
    conn = connect(db)
    export = ROOT / "data" / "synthetic" / "persona_B.csv"
    store_exports(conn, ACCOUNT, [(export.name, parse_export(export))], datetime(2026, 10, 1))
    conn.close()
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(db))
    monkeypatch.setenv("PSEUDONYM_KEY", bytes(range(32)).hex())
    return db


def page(path: str) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app" / path), default_timeout=300)
    at.query_params["data"] = "My data"
    return at


def metric(at: AppTest, label: str) -> str:
    return next(str(m.value) for m in at.metric if m.label == label)


def card(at: AppTest) -> tuple[str, str]:
    return (metric(at, "Everyday spending you can afford"),
            metric(at, "Your usual everyday spending"))  # fmt: skip


def safe_line(at: AppTest) -> str:
    """The Forecast page's one Safe to spend line (polish batch 2-6), as written in the page."""
    text = "\n".join(str(m.value) for m in at.markdown)
    found = re.search(r'la-note">Safe to spend: (.*?) <a href', text)
    assert found is not None
    return found.group(1)


def home_card_says(at: AppTest, line: str) -> bool:
    """Home's card has the same sentence as the Forecast page's line."""
    return any(line in str(m.value) for m in at.markdown)


def shortfall_line(at: AppTest) -> str | None:
    """Home's 'Possible shortfall: X of simulated futures ...' chance, or None."""
    for m in at.markdown:
        found = re.search(r"Possible shortfall: (\S+) of simulated futures", str(m.value))
        if found:
            return found.group(1)
    return None


@pytest.mark.slow
def test_home_follows_a_late_posting_at_once(own_db: Path) -> None:
    home = page("Home.py")
    home.run()
    assert not home.exception and not home.error, (home.exception, home.error)
    before = card(home)

    conn = connect(own_db)
    start = build_forecast(conn, ACCOUNT, "weekday", None, None)
    assert start is not None
    last_row = conn.execute("SELECT MAX(posted_date) FROM transactions").fetchone()[0]
    with conn:  # a $400 purchase from three weeks before the data ends, imported late
        conn.execute(INSERT, (ACCOUNT, "2026-09-10", -40_000, "pos purchase",
                              "Apos Boutique Tardive    Montr ", "late-1"))  # fmt: skip
    after = build_forecast(conn, ACCOUNT, "weekday", None, None)
    assert after is not None
    conn.close()
    # the case: the forecast moved, its start and placed payments did not
    assert everyday_spend_per_day(after) != everyday_spend_per_day(start)
    assert after.start == start.start and after.items == start.items and last_row > "2026-09-10"

    home.run()  # the same session: Home's caches are still there
    assert not home.exception
    forecast = page("pages/5_Forecast.py")
    forecast.run()  # the same process: the Forecast page's cache is shared with Home's
    assert not forecast.exception
    assert card(home) != before
    assert home_card_says(home, safe_line(forecast))  # the Forecast page's one line
    text = "\n".join(str(m.value) for m in forecast.markdown)
    banner = re.search(r"Everyday spending is about (\$[\d,]+\.\d\d) a day", text)
    assert banner is not None and card(home)[1] == f"{banner.group(1)}/day"
    # the shortfall line: on Home exactly when the Forecast page alerts, with its chance
    chance = metric(forecast, "Chance below buffer")
    alerting = "Possible shortfall" in text
    assert shortfall_line(home) == (chance if alerting else None)


def test_a_card_payment_marked_as_my_own_account_does_not_move_the_forecast(own_db: Path) -> None:
    conn = connect(own_db)
    with conn:  # $300 to a card, inside the forecast's 13 weeks
        conn.execute(INSERT, (ACCOUNT, "2026-09-20", -30_000, "bill payment",
                              "Visa Card Payment", "card-1"))  # fmt: skip
    before = build_forecast(conn, ACCOUNT, "weekday", None, None)
    mark_own_account(conn, "Visa Card", when=date(2026, 1, 1))
    after = build_forecast(conn, ACCOUNT, "weekday", None, None)
    conn.close()
    assert before is not None and after is not None
    assert everyday_spend_per_day(after) == everyday_spend_per_day(before)
    assert after.simulation == before.simulation


@pytest.mark.slow
def test_a_write_while_home_builds_its_forecast_never_leaves_an_old_card(
    own_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reviewer B1: an import that lands while Home is building its forecast (another tab) must
    not file the old card under the new data's key; the next visit shows the new card."""
    import app.theme as theme

    real = theme.cached_home_forecast
    calls: list[int] = []
    wrote = []

    def build_then_import(*args, **kwargs):  # type: ignore[no-untyped-def]
        fc = real(*args, **kwargs)
        calls.append(1)
        # Home asks twice: for the shortfall line, then for Safe to spend; the late posting
        # lands right after the second, before the card is filed
        if len(calls) == 2 and not wrote:
            conn = connect(own_db)
            with conn:
                conn.execute(INSERT, (ACCOUNT, "2026-09-10", -40_000, "pos purchase",
                                      "Apos Boutique Tardive    Montr ", "late-1"))  # fmt: skip
            conn.close()
            wrote.append(1)
        return fc

    monkeypatch.setattr(theme, "cached_home_forecast", build_then_import)
    home = page("Home.py")
    home.run()  # builds from the old data; the posting arrives during the visit
    assert not home.exception and wrote
    home.run()  # the next visit
    assert not home.exception
    forecast = page("pages/5_Forecast.py")
    forecast.run()
    assert not forecast.exception
    # the banner is worked out from the Forecast page's own forecast of the new data, never
    # cached: Home's card (and the Forecast page's line, which shares its key) must say the same
    text = "\n".join(str(m.value) for m in forecast.markdown)
    banner = re.search(r"Everyday spending is about (\$[\d,]+\.\d\d) a day", text)
    assert banner is not None
    assert card(home)[1] == f"{banner.group(1)}/day"
    assert home_card_says(home, safe_line(forecast))  # the Forecast page's one line
