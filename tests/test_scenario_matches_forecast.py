"""The Scenario calculator treats recurring payments as the forecast does (polish audit item 5): a
detected series not rejected is left out of the daily spend, confirmed or not, so the two daily
spends rest on the same rows. Synthetic demo personas A, B and C, which have detected series."""

import re
import shutil
from pathlib import Path

import pytest

from lookahead.db import connect
from lookahead.demo import DEMO_ACCOUNTS, build_demo_db
from lookahead.forecast.path import build_forecast, everyday_spend_per_day
from lookahead.recurring_store import current_without_saving
from lookahead.scenario_prefill import (
    COUNTED,
    _typed,
    prefill,
    spend_buckets,
    window,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("sc_vs_fc")
    shutil.copytree(ROOT / "data" / "synthetic", tmp / "synthetic")
    build_demo_db(tmp / "demo.db", tmp / "synthetic")
    return tmp / "demo.db"


@pytest.mark.parametrize("account", DEMO_ACCOUNTS)
def test_the_calculator_leaves_out_the_same_recurring_rows_as_the_forecast(
    db: Path, account: str
) -> None:
    conn = connect(db)
    series = current_without_saving(conn, account, None)
    assert any(s.status == "detected" and s.direction == "out" for s in series)  # unconfirmed
    p = prefill(conn, account, series)
    forecast = build_forecast(conn, account, "weekday", None, None, futures=0)
    assert forecast is not None and p.data_date is not None
    kept = {row_id for row_id, _, _ in forecast.spending_rows.kept}  # the forecast's spending
    in_series = {fp for s in forecast.series if s.status != "rejected" for fp in s.evidence}
    from lookahead.views import transactions

    rows = transactions(conn, account)
    w = window(rows, _typed(conn, account, p.data_date), series, p.data_date)
    bucket = spend_buckets(w)
    id_of = dict(conn.execute("SELECT fingerprint, id FROM transactions WHERE account = ?",
                              (account,)).fetchall())  # fmt: skip
    recurring = set(w.money_out.loc[bucket == "recurring payments", "fingerprint"])
    counted = set(w.money_out.loc[bucket == COUNTED, "fingerprint"])
    assert recurring  # the persona has recurring payments in the window
    # what the calculator leaves out as recurring, the forecast leaves out of spending too
    assert not {id_of[fp] for fp in recurring} & kept
    # and no payment of a series the forecast keeps out of spending is counted as daily spend
    assert not {fp for fp in counted & in_series if id_of[fp] not in kept}


def test_the_unconfirmed_e_transfer_is_a_recurring_line_not_daily_spend(db: Path) -> None:
    """synthetic-C's monthly e-Transfer ($820, detected only): a recurring line in the calculator,
    as the forecast places it, and its window figure is no longer twice the forecast's."""
    conn = connect(db)
    series = current_without_saving(conn, "synthetic-C", None)
    p = prefill(conn, "synthetic-C", series)
    assert any(f.cents == -82_000 for f in p.flows)
    forecast = build_forecast(conn, "synthetic-C", "weekday", None, None, futures=0)
    assert forecast is not None
    everyday = sum(d.spending_cents for d in forecast.days) / len(forecast.days)
    assert p.window_spend_cents < 1.5 * everyday  # was $46.64 against $23.42 before the fix
    assert p.daily_spend_cents == round(everyday)  # the field is the forecast's own (batch 1b)


@pytest.mark.parametrize("account", DEMO_ACCOUNTS)
def test_the_counts_only_check_counts_what_the_page_counts(db: Path, account: str) -> None:
    """Review N1: lookahead.scenario_check sorts the rows exactly as the Scenario prefill does, so
    its window figure is the prefill's."""
    from lookahead.scenario_check import counted_spend

    conn = connect(db)
    series = current_without_saving(conn, account, None)
    p = prefill(conn, account, series)
    cents = counted_spend(conn, account, series)
    assert len(cents) == dict(p.spend_counts)["payments counted"]
    assert round(sum(cents) / p.window_days) == p.window_spend_cents


@pytest.mark.parametrize("account", DEMO_ACCOUNTS)
def test_the_daily_spend_is_the_forecasts_figure_on_every_demo_account(
    db: Path, account: str
) -> None:
    """Polish batch 1b: the Scenario prefill's daily spend is exactly the Forecast page's
    everyday spending a day (weekday average over 8 weeks), with or without simulated futures."""
    conn = connect(db)
    series = current_without_saving(conn, account, None)
    p = prefill(conn, account, series)
    quick = build_forecast(conn, account, "weekday", None, None, futures=0)
    full = build_forecast(conn, account, "weekday", None, None)
    assert quick is not None and full is not None
    assert p.daily_spend_cents == everyday_spend_per_day(quick) == everyday_spend_per_day(full)
    assert p.daily_spend_cents > 0


@pytest.mark.slow
def test_the_forecast_and_scenario_pages_show_the_same_daily_spend(
    db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Polish batch 1b: on the same account (the demo's first), the Forecast page's 'Everyday
    spending is about $X a day' and the Scenario page's prefilled daily spend are one number."""
    from streamlit.testing.v1 import AppTest

    shutil.copy(db, tmp_path / "demo.db")
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    monkeypatch.setenv("LOOKAHEAD_SYNTHETIC_DIR", str(ROOT / "data" / "synthetic"))
    monkeypatch.setenv("LOOKAHEAD_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(tmp_path / "private" / "missing.db"))
    pages = ROOT / "app" / "pages"
    forecast = AppTest.from_file(str(pages / "5_Forecast.py"), default_timeout=300).run()
    assert not forecast.exception, forecast.exception
    text = " ".join(str(m.value) for m in forecast.markdown)
    found = re.search(r"Everyday spending is about \$([0-9,]+\.[0-9]{2}) a day", text)
    assert found, "the Forecast page's spending sentence"
    scenario = AppTest.from_file(str(pages / "9_Scenario.py"), default_timeout=300).run()
    assert not scenario.exception, scenario.exception
    assert scenario.number_input(key="sc_spend").value == float(found.group(1).replace(",", ""))


@pytest.mark.slow
def test_the_scenario_page_lists_detected_payments_and_says_so(
    db: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review N2: the list is no longer 'confirmed or added by you'."""
    from streamlit.testing.v1 import AppTest

    shutil.copy(db, tmp_path / "demo.db")
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    monkeypatch.setenv("LOOKAHEAD_SYNTHETIC_DIR", str(ROOT / "data" / "synthetic"))
    monkeypatch.setenv("LOOKAHEAD_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(tmp_path / "private" / "missing.db"))
    at = AppTest.from_file(str(ROOT / "app" / "pages" / "9_Scenario.py"), default_timeout=300).run()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "found or added by you, as the forecast places them" in text
    assert "confirmed or added by you" not in text
    assert any("Netflix" in t.label for t in at.toggle)  # a detected series, listed
