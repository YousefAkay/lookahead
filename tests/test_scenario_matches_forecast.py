"""The Scenario calculator treats recurring payments as the forecast does (polish audit item 5): a
detected series not rejected is left out of the daily spend, confirmed or not, so the two daily
spends rest on the same rows. Synthetic demo personas A, B and C, which have detected series."""

import shutil
from pathlib import Path

import pytest

from lookahead.db import connect
from lookahead.demo import DEMO_ACCOUNTS, build_demo_db
from lookahead.forecast.path import build_forecast
from lookahead.recurring_store import current_without_saving
from lookahead.scenario_prefill import (
    COUNTED,
    _typed,
    prefill,
    recurring_payments,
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
    typed = _typed(conn, account, p.data_date)
    paying, _ = recurring_payments(series, typed, p.data_date)
    w = window(rows, typed, series, p.data_date, paying)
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
    as the forecast places it, and its daily spend is no longer twice the forecast's."""
    conn = connect(db)
    series = current_without_saving(conn, "synthetic-C", None)
    p = prefill(conn, "synthetic-C", series)
    assert any(f.cents == -82_000 for f in p.flows)
    forecast = build_forecast(conn, "synthetic-C", "weekday", None, None, futures=0)
    assert forecast is not None
    everyday = sum(d.spending_cents for d in forecast.days) / len(forecast.days)
    assert p.daily_spend_cents < 1.5 * everyday  # was $46.64 against $23.42 before the fix
