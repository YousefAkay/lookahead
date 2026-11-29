"""Home shows the shortfall alert the Forecast page would show, without that page having been
opened and without writing anything (polish audit item 1). Synthetic persona C, whose forecast
at the end of its data has a possible shortfall."""

import shutil
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pytest

from lookahead.alerts import dismiss, record_run
from lookahead.db import connect, connect_readonly
from lookahead.forecast.path import build_forecast
from lookahead.ingest.scotiabank import parse_export
from lookahead.ingest.store import store_exports
from lookahead.needs_a_look import needs_a_look, shortfall_as_forecast_shows

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT = "synthetic-C"


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "c.db"
    conn = connect(path)
    export = ROOT / "data" / "synthetic" / "persona_C.csv"
    store_exports(conn, ACCOUNT, [(export.name, parse_export(export))], datetime(2026, 10, 1))
    conn.close()
    return path


def _alert_rows(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM alert_episodes").fetchone()[0]


def test_home_sees_the_alert_before_the_forecast_page_was_opened(db: Path) -> None:
    ro = connect_readonly(db)
    assert needs_a_look(ro, ACCOUNT).shortfall is None  # nothing recorded yet
    shown = shortfall_as_forecast_shows(ro, ACCOUNT, None)
    assert shown is not None and shown.status == "open"
    assert _alert_rows(ro) == 0  # nothing was written
    ro.close()
    # the same as the Forecast page records and then shows
    conn = connect(db)
    forecast = build_forecast(conn, ACCOUNT, "weekday", None, None)
    assert forecast is not None
    record_run(conn, ACCOUNT, forecast)
    recorded = needs_a_look(conn, ACCOUNT).shortfall
    assert recorded is not None
    assert (shown.low_day, shown.low_cents, shown.probability, shown.status) == (
        recorded.low_day, recorded.low_cents, recorded.probability, recorded.status)  # fmt: skip


def test_a_dismissed_alert_stays_dismissed_on_home(db: Path) -> None:
    conn = connect(db)
    forecast = build_forecast(conn, ACCOUNT, "weekday", None, None)
    assert forecast is not None
    record_run(conn, ACCOUNT, forecast)
    episode = needs_a_look(conn, ACCOUNT).shortfall
    assert episode is not None
    dismiss(conn, ACCOUNT, episode.episode_id, date(2026, 10, 2))
    conn.close()
    ro = connect_readonly(db)
    shown = shortfall_as_forecast_shows(ro, ACCOUNT, None)
    assert shown is not None and shown.status == "dismissed"


def test_no_alert_when_the_forecast_page_would_show_none(db: Path) -> None:
    conn = connect(db)
    conn.execute("UPDATE transactions SET balance_after_cents = balance_after_cents + 5000000")
    conn.commit()
    conn.close()
    ro = connect_readonly(db)
    assert shortfall_as_forecast_shows(ro, ACCOUNT, None) is None


@pytest.mark.slow
def test_the_home_page_shows_the_alert_on_a_first_visit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Demo mode, synthetic-C, the Forecast page never opened: Home's "Needs a look" names the
    possible shortfall instead of "Nothing needs a look"."""
    from streamlit.testing.v1 import AppTest

    from lookahead.demo import build_demo_db

    shutil.copytree(ROOT / "data" / "synthetic", tmp_path / "synthetic")
    build_demo_db(tmp_path / "demo.db", tmp_path / "synthetic")
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    monkeypatch.setenv("LOOKAHEAD_SYNTHETIC_DIR", str(tmp_path / "synthetic"))
    monkeypatch.setenv("LOOKAHEAD_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(tmp_path / "private" / "missing.db"))
    at = AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=300).run()
    assert not at.exception, at.exception
    text = " ".join(str(m.value) for m in at.markdown)
    assert "synthetic-C" in text
    assert "Possible shortfall" in text
    assert "Nothing needs a look" not in text


def test_a_database_from_before_the_alert_tables_shows_no_alert_and_does_not_crash(
    db: Path,
) -> None:
    """Review N4: as `needs_a_look`, an older database simply has nothing to show."""
    conn = connect(db)
    conn.execute("DROP TABLE alert_events")
    conn.execute("DROP TABLE alert_episodes")
    conn.commit()
    conn.close()
    ro = connect_readonly(db)
    assert shortfall_as_forecast_shows(ro, ACCOUNT, None) is None
