"""Safe to spend in one pass (polish batch 2-5, DECISIONS.md 2026-12-06): `largest_safe` reads the
answer from one run with no everyday spending and checks it, instead of searching. It must give
exactly what the search gave, on every case. Synthetic demo personas only, temporary databases."""

import shutil
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

import lookahead.safe_to_spend as sts
from lookahead.db import connect
from lookahead.forecast.path import V1_OPTIONS, V3_OPTIONS, build_forecast
from lookahead.ingest.scotiabank import parse_export
from lookahead.ingest.store import store_exports

SYNTHETIC = Path(__file__).resolve().parents[1] / "data" / "synthetic"
FUTURES = 120  # fewer than the app's 500 (the golden test covers 500): the same method, faster
AS_OF = (date(2026, 6, 30), date(2026, 8, 14), None)
BUFFERS = (None, -200_000, 0, 50_000, 300_000)


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("one_pass") / "demo.db"
    conn = connect(db)
    for name in "ABC":
        export = SYNTHETIC / f"persona_{name}.csv"
        store_exports(conn, f"synthetic-{name}", [(export.name, parse_export(export))],
                      datetime(2026, 10, 1))  # fmt: skip
    conn.close()
    return db


@pytest.fixture
def conn(demo_db: Path, tmp_path: Path) -> sqlite3.Connection:
    copy = tmp_path / "copy.db"
    shutil.copy(demo_db, copy)
    return connect(copy)


def windows(conn: sqlite3.Connection, options):  # type: ignore[no-untyped-def]
    """Every case: each persona, data date and buffer, over Safe to spend's own window."""
    for name in "ABC":
        for as_of in AS_OF:
            f = build_forecast(conn, f"synthetic-{name}", "weekday", as_of, None,
                               futures=FUTURES, options=options)  # fmt: skip
            assert f is not None and f.inputs is not None
            income = sts.next_income_day(f)
            last = f.start.last_day if income is None else income - sts.timedelta(days=1)
            for buffer in BUFFERS:
                yield (name, as_of, buffer), sts.window_forecast(f, last, buffer)


@pytest.mark.slow
@pytest.mark.parametrize("options", [V1_OPTIONS, V3_OPTIONS], ids=["v1", "v3"])
def test_one_pass_gives_exactly_the_searchs_answer(conn: sqlite3.Connection, options) -> None:  # type: ignore[no-untyped-def]
    seen = {"amount": 0, "none": 0}
    for case, window in windows(conn, options):
        got = sts.largest_safe(window)
        assert got == sts.search(window), case
        seen["none" if got[0] is None else "amount"] += 1
    assert seen["amount"] >= 10 and seen["none"] >= 5  # both kinds of answer were compared


def test_a_wrong_candidate_falls_back_to_the_search(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the one-pass candidate is off (as a walk future's rounding could make it), the check
    fails and the search decides."""
    f = build_forecast(conn, "synthetic-B", "weekday", None, None, futures=FUTURES)
    assert f is not None
    window = sts.window_forecast(f, f.start.last_day, -200_000)  # an amount exists
    expected = sts.search(window)
    assert expected[0] is not None and not expected[1]
    real = sts.own_levels
    calls: list[object] = []
    monkeypatch.setattr(sts, "search", lambda w: calls.append(w) or expected)
    for off in (-1, 1):

        def shifted(paths, buffer, off=off):  # type: ignore[no-untyped-def]
            return [x + off for x in real(paths, buffer)]

        monkeypatch.setattr(sts, "own_levels", shifted)
        calls.clear()
        assert sts.largest_safe(window) == expected and len(calls) == 1


def test_one_pass_runs_three_simulations_not_dozens(
    conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The point of the change: the zero run, then the two checks (the search ran about 19
    what-ifs, each with the original futures run again)."""
    f = build_forecast(conn, "synthetic-B", "weekday", None, None, futures=FUTURES)
    assert f is not None
    window = sts.window_forecast(f, f.start.last_day, -200_000)
    runs = []
    real = sts.run_changed
    monkeypatch.setattr(sts, "run_changed", lambda *a, **k: runs.append(1) or real(*a, **k))
    cents, capped = sts.largest_safe(window)
    assert cents is not None and not capped and len(runs) == 3


def test_each_futures_own_level_is_the_largest_it_can_afford() -> None:
    # a buffer of 0: day 1 allows 1,000 // 1 = 1,000 a day, day 2 allows 1,500 // 2 = 750 a day
    # (750 a day for 2 days leaves exactly 0, not below); the future's level is the smaller, 750
    assert sts.own_levels(((1_000, 1_500),), 0) == [750]
    assert sts.own_levels(((1_000, 1_501),), 0) == [750]  # whole cents, rounded down
    assert sts.own_levels(((-1, 5_000),), 0) == [-1]  # below on day 1 even with no spending
    # a buffer of 100: (300, 300) allows min(200, 100) = 100; (100, 900) allows min(0, 400) = 0
    assert sts.own_levels(((300, 300), (100, 900)), 100) == [0, 100]  # sorted


def test_the_cap_gives_the_searchs_answer(conn: sqlite3.Connection,
                                          monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    """Reviewer N1: when the candidate is at or above the cap, both say (cap, capped)."""
    f = build_forecast(conn, "synthetic-B", "weekday", None, None, futures=FUTURES)
    assert f is not None
    window = sts.window_forecast(f, f.start.last_day, -200_000)
    monkeypatch.setattr(sts, "MAX_CENTS", 1_000)  # $10 a day: far below this window's answer
    assert sts.largest_safe(window) == sts.search(window) == (1_000, True)


def test_home_never_changes_the_forecast_it_shares(conn: sqlite3.Connection) -> None:
    """Reviewer N6: Home keeps one forecast object for every visit (st.cache_resource, not a
    copy), so Safe to spend and the shortfall line must only read it."""
    from lookahead.needs_a_look import shortfall_as_forecast_shows

    f = build_forecast(conn, "synthetic-C", "weekday", None, None, futures=FUTURES)
    assert f is not None
    before = repr(f)
    sts.safe_to_spend_from(f)
    shortfall_as_forecast_shows(conn, "synthetic-C", None, f)
    assert repr(f) == before
