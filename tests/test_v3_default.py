"""Forecaster v3 as the app's default (adopted 2026-11-28, DECISIONS.md): the default is the
frozen F + d at w = 0.4; with no what-if and no planned item every number is the frozen v3
exactly; under a what-if (Scenario, Safe to spend, the budgets' cuts) and with planned items, the
walk futures move by the change, so no part of the futures ignores it. Synthetic personas A
and C only."""

import json
import random
import sqlite3
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from eval import v3_dev
from eval.baselines import balance_series, random_walk_paths
from lookahead.alerts import V1_THRESHOLD, V3_THRESHOLD, threshold_for
from lookahead.db import connect
from lookahead.forecast.path import (
    DEFAULT_OPTIONS,
    V1_OPTIONS,
    V3_OPTIONS,
    Forecast,
    build_forecast,
)
from lookahead.forecast.scenario import ExtraItem, Scenario, run_scenario
from lookahead.forecast.schedule import ScheduledItem
from lookahead.forecast.simulate import SpendingCut, run
from lookahead.forecast.v2 import walk_shift
from lookahead.ingest.scotiabank import parse_export
from lookahead.ingest.store import store_exports
from lookahead.planned import add_planned
from lookahead.safe_to_spend import dipping, window_forecast

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = "synthetic-A"
AS_OF = date(2026, 8, 14)
FUTURES = 100
WALKS = 40  # round(0.4 x 100): the first 40 futures are walk futures


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    c = connect(tmp_path / "v3.db")
    for name in "AC":  # C has irregular deposits
        export = ROOT / "data" / "synthetic" / f"persona_{name}.csv"
        store_exports(c, f"synthetic-{name}", [(export.name, parse_export(export))],
                      datetime(2026, 10, 1))  # fmt: skip
    return c


def _forecast(conn: sqlite3.Connection, account: str = ACCOUNT, **kw: object) -> Forecast:
    f = build_forecast(conn, account, "weekday", AS_OF, None, futures=FUTURES, keep_paths=True,
                       **kw)  # type: ignore[arg-type]  # fmt: skip
    assert f is not None and f.inputs is not None and f.simulation is not None
    assert len(f.inputs.walk_paths) >= 20 or f.inputs.walk_share == 0  # the walk exists here
    return f


def _paths(sim: object) -> np.ndarray:
    return np.asarray(sim.paths, dtype=np.int64)  # type: ignore[attr-defined]


# --- the default is the frozen v3 ---


def test_the_default_is_the_frozen_v3_and_v1_stays_reachable() -> None:
    frozen = json.loads((ROOT / "lookahead" / "forecast" / "v3_frozen.json").read_text())
    assert DEFAULT_OPTIONS == V3_OPTIONS
    fields = ("fee_dates", "own_rate", "walk_share", "walk_any_history")
    assert {k: getattr(V3_OPTIONS, k) for k in fields} == {k: frozen[k] for k in fields}
    assert V3_OPTIONS.stretch == () and not V3_OPTIONS.lump_arrivals
    assert V1_OPTIONS == replace(V3_OPTIONS, fee_dates=False, walk_share=0.0,
                                 walk_any_history=False)  # fmt: skip
    assert (threshold_for(DEFAULT_OPTIONS), threshold_for(V1_OPTIONS)) == (0.40, 0.35)
    assert (V3_THRESHOLD, V1_THRESHOLD) == (0.40, 0.35)


def test_with_no_what_if_every_number_is_the_frozen_v3_construction(
    conn: sqlite3.Connection,
) -> None:
    """The app's default futures equal the fresh harness's construction: F's futures with the
    first round(0.4 x futures) replaced by the baseline walk's windows (seed 0)."""
    app = _forecast(conn)  # the default
    f_only = _forecast(conn, options=replace(V1_OPTIONS, fee_dates=True))
    walk = random_walk_paths(balance_series(conn, ACCOUNT, AS_OF))
    assert walk is not None
    o = {"raw": {"F": _paths(f_only.simulation)}, "walk": np.rint(walk).astype(np.int64)}
    assert np.array_equal(v3_dev.futures_of(o, "F+d", 0.4), _paths(app.simulation))
    assert run(app.inputs, keep_paths=True) == app.simulation  # type: ignore[arg-type]


def test_an_empty_what_if_changes_nothing(conn: sqlite3.Connection) -> None:
    f = _forecast(conn)
    assert f.inputs is not None
    plain = run(f.inputs, keep_paths=True)
    assert run(f.inputs, keep_paths=True, base=f.inputs) == plain
    zeros = [[0] * len(f.days) for _ in range(FUTURES)]
    assert run(f.inputs, keep_paths=True, future_cuts=zeros) == plain
    result = run_scenario(f, Scenario())
    assert result.modified == result.original


# --- under a what-if the walk futures move too ---


def test_an_added_payment_lowers_every_future_walk_futures_included(
    conn: sqlite3.Connection,
) -> None:
    f = _forecast(conn)
    assert f.inputs is not None
    day = f.start.first_day + timedelta(days=9)
    extra = ExtraItem(day, -50000, "a laptop")
    result = run_scenario(f, Scenario(extras=(extra,)))
    assert result.modified.shortfall_probability >= result.original.shortfall_probability
    # the same change, futures kept: every future, walk or drawn, is $500 lower from that day
    item = ScheduledItem(day, -50000, "extra|test", "a laptop", "entered", "test")
    changed = replace(f.inputs, items=(*f.inputs.items, item))
    before = _paths(run(f.inputs, keep_paths=True))
    after = _paths(run(changed, keep_paths=True, base=f.inputs))
    k = (day - f.start.first_day).days
    assert np.all(after[:, :k] == before[:, :k])
    assert np.all(after[:, k:] == before[:, k:] - 50000)


def test_a_spending_cut_moves_each_walk_future_by_the_average_change(
    conn: sqlite3.Connection,
) -> None:
    f = _forecast(conn)
    assert f.inputs is not None
    cut = SpendingCut(f.start.first_day, f.start.last_day, percent=50)
    before = _paths(run(f.inputs, keep_paths=True))
    after = _paths(run(f.inputs, cut, keep_paths=True))
    f_only = replace(f.inputs, walk_share=0.0)  # the drawn futures, with and without the cut
    drawn_before = _paths(run(f_only, keep_paths=True))
    drawn_after = _paths(run(f_only, cut, keep_paths=True))
    shift = np.asarray(walk_shift(drawn_after.tolist(), drawn_before.tolist()))
    assert shift[-1] > 0  # spending less raises the balance
    assert np.array_equal(after[:WALKS], before[:WALKS] + shift)  # walk futures: the average
    assert np.array_equal(after[WALKS:], drawn_after[WALKS:])  # drawn futures: their own change


def test_no_other_money_takes_the_average_deposit_per_day_off_the_walk_futures(
    conn: sqlite3.Connection,
) -> None:
    """An approximation (real deposits come in lumps), as the code and docs say."""
    f = _forecast(conn, "synthetic-C")
    assert f.inputs is not None
    off = replace(f.inputs, deposits_daily={}, arrivals_in_rate=0.0, lump_rate=0.0)
    before = _paths(run(f.inputs, keep_paths=True))
    after = _paths(run(off, keep_paths=True, base=f.inputs))
    drawn_before = _paths(run(replace(f.inputs, walk_share=0.0), keep_paths=True))
    drawn_after = _paths(run(replace(off, walk_share=0.0), keep_paths=True))
    average_deposits = np.asarray(walk_shift(drawn_after.tolist(), drawn_before.tolist()))
    assert average_deposits[-1] < 0  # deposits really came in, on average
    assert np.array_equal(after[:WALKS], before[:WALKS] + average_deposits)
    result = run_scenario(f, Scenario(no_other_money=True))
    assert result.modified.p50 != result.original.p50


def test_safe_to_spend_spending_moves_every_future(conn: sqlite3.Connection) -> None:
    """A daily spend far above the balance makes all futures dip, walk futures included (if walk
    futures ignored it, at most the drawn 60 percent could)."""
    f = _forecast(conn)
    window = window_forecast(f, f.start.first_day + timedelta(days=13))
    assert dipping(window, 10_000_000) == FUTURES
    assert dipping(window, 0) <= dipping(window, 5_000)  # more spending never dips fewer


def test_the_budgets_cuts_move_the_walk_futures_by_their_average(
    conn: sqlite3.Connection,
) -> None:
    f = _forecast(conn)
    assert f.inputs is not None
    horizon = len(f.days)
    cuts = [[(n + k) % 3 * 100 for k in range(horizon)] for n in range(FUTURES)]
    before = _paths(run(f.inputs, keep_paths=True))
    after = _paths(run(f.inputs, keep_paths=True, future_cuts=cuts))
    running = np.cumsum(np.asarray(cuts), axis=1)
    assert np.array_equal(after[WALKS:], before[WALKS:] + running[WALKS:])  # drawn: own cut
    average = np.asarray([round(x) for x in running.mean(axis=0)])
    assert np.array_equal(after[:WALKS], before[:WALKS] + average)  # walk: the average cut


# --- planned items reach the walk futures too ---


def test_a_planned_deposit_raises_every_future_walk_futures_included(
    conn: sqlite3.Connection,
) -> None:
    before = _forecast(conn)
    day = before.start.first_day + timedelta(days=5)
    add_planned(conn, ACCOUNT, day, 2_000_000, "Family, for the term", date(2026, 8, 1))
    after = _forecast(conn)
    k = (day - before.start.first_day).days
    a, b = _paths(after.simulation), _paths(before.simulation)
    assert np.all(a[:, :k] == b[:, :k])
    assert np.all(a[:, k:] == b[:, k:] + 2_000_000)


def test_the_budgets_rows_are_v1s_and_the_extra_everyday_spending_is_fees_only(
    conn: sqlite3.Connection,
) -> None:
    """Under v3, F puts the fees it draws with their week into the everyday spending; the budget
    rows (spending_rows) stay v1's, so no budget category gains or loses a cent."""
    for as_of in (date(2026, 6, 30), date(2026, 9, 1)):
        v1 = build_forecast(conn, "synthetic-C", "weekday", as_of, None, futures=0,
                            options=V1_OPTIONS)  # fmt: skip
        v3 = build_forecast(conn, "synthetic-C", "weekday", as_of, None, futures=0)
        assert v1 is not None and v3 is not None
        assert v3.spending_rows == v1.spending_rows
        f_only = build_forecast(conn, "synthetic-C", "weekday", as_of, None, futures=20,
                                options=replace(V1_OPTIONS, fee_dates=True))  # fmt: skip
        v1_sim = build_forecast(conn, "synthetic-C", "weekday", as_of, None, futures=20,
                                options=V1_OPTIONS)  # fmt: skip
        assert f_only is not None and f_only.inputs is not None
        assert v1_sim is not None and v1_sim.inputs is not None
        extra = {
            d: f_only.inputs.spending_daily.get(d, 0) - v1_sim.inputs.spending_daily.get(d, 0)
            for d in {*f_only.inputs.spending_daily, *v1_sim.inputs.spending_daily}
        }
        assert all(cents >= 0 for cents in extra.values())  # fees only add spending


def test_a_planned_deposit_with_no_other_money_is_counted_once_in_the_walk_futures(
    conn: sqlite3.Connection,
) -> None:
    """Planned items come from the forecast as things are now; the what-if adds only its average
    change, which holds the planned deposit on both sides, so nothing is counted twice."""
    day = AS_OF + timedelta(days=6)
    add_planned(conn, "synthetic-C", day, 2_000_000, "Family, for the term", date(2026, 8, 1))
    f = _forecast(conn, "synthetic-C")
    assert f.inputs is not None
    off = replace(f.inputs, deposits_daily={}, arrivals_in_rate=0.0, lump_rate=0.0)
    after = _paths(run(off, keep_paths=True, base=f.inputs))
    drawn_before = _paths(run(replace(f.inputs, walk_share=0.0), keep_paths=True))
    drawn_after = _paths(run(replace(off, walk_share=0.0), keep_paths=True))
    average = np.asarray(walk_shift(drawn_after.tolist(), drawn_before.tolist()))
    k = (day - f.start.first_day).days
    planned = np.asarray([0] * k + [2_000_000] * (len(f.days) - k))
    for n in range(WALKS):  # each walk future: its window + the deposit - the average deposit
        stream = random.Random(f"0|{n}|walk")  # mix_walk's own draw, seed 0
        window = np.asarray(f.inputs.walk_paths[stream.randrange(len(f.inputs.walk_paths))])
        assert np.array_equal(after[n], window[: len(f.days)] + planned + average)
