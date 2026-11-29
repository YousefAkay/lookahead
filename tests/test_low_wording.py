"""Polish audit item 10: "dips below your buffer around <date>" only for a real crossing inside the
forecast; a lowest point on the forecast's last day is said to be still falling, in plain words."""

import shutil
from datetime import date, timedelta
from pathlib import Path

import pytest

from lookahead.alerts import Snapshot, alert_message, low_when
from lookahead.db import connect
from lookahead.demo import build_demo_db

ROOT = Path(__file__).resolve().parents[1]

DATA = date(2026, 10, 1)
LAST = DATA + timedelta(days=30)  # the forecast's last day


def test_a_low_inside_the_forecast_is_around_its_day() -> None:
    assert low_when(date(2026, 10, 12), LAST) == "around Oct 12"


def test_a_low_on_the_last_day_is_still_falling() -> None:
    text = low_when(LAST, LAST)
    assert text == "on Oct 31, the last day of the forecast, and still falling"
    assert "around" not in text


def test_the_alert_sentence_says_still_falling_when_the_low_is_the_last_day() -> None:
    end = alert_message(Snapshot(DATA, LAST, -23_764, 0.95, 20_000, -23_764))
    assert "around Oct 31" not in end and "the last day of the forecast, and still falling" in end
    inside = alert_message(Snapshot(DATA, date(2026, 10, 12), -5_000, 0.6, 20_000, -5_000))
    assert "around Oct 12" in inside and "still falling" not in inside


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    tmp = tmp_path_factory.mktemp("low_wording")
    shutil.copytree(ROOT / "data" / "synthetic", tmp / "synthetic")
    build_demo_db(tmp / "demo.db", tmp / "synthetic")
    return tmp


def _demo_env(demo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    shutil.copy(demo / "demo.db", tmp_path / "demo.db")
    monkeypatch.setenv("LOOKAHEAD_DEMO", "1")
    monkeypatch.setenv("LOOKAHEAD_SYNTHETIC_DIR", str(demo / "synthetic"))
    monkeypatch.setenv("LOOKAHEAD_DEMO_DB", str(tmp_path / "demo.db"))
    monkeypatch.setenv("LOOKAHEAD_PRIVATE_DB", str(tmp_path / "private" / "missing.db"))


@pytest.mark.slow
def test_the_forecast_and_home_pages_name_the_crossing_and_say_still_falling(
    demo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """synthetic-C at the end of its data: the middle future crosses the buffer inside the
    forecast and is lowest on its last day (Oct 31)."""
    from streamlit.testing.v1 import AppTest

    _demo_env(demo, tmp_path, monkeypatch)
    for page in ("pages/5_Forecast.py", "Home.py"):
        at = AppTest.from_file(str(ROOT / "app" / page), default_timeout=300).run()
        assert not at.exception, at.exception
        text = " ".join(str(m.value) for m in at.markdown)
        assert "synthetic-C" in text
        assert "around Oct 31" not in text and "around <strong>Oct 31" not in text
        assert "still falling" in text


@pytest.mark.slow
def test_ask_says_still_falling_when_the_lowest_is_the_last_day_asked(demo: Path) -> None:
    from lookahead.ask.answer import ask_offline, headline
    from lookahead.ask.run import Context

    conn = connect(demo / "demo.db")
    asked = ask_offline("What is my lowest balance this month?",
                        Context(conn, "synthetic-C", date(2026, 10, 2), None))  # fmt: skip
    text = headline(asked)
    assert "on Oct 31, the last day asked about, and still falling then" in text


# --- the Forecast warning's timing (review B3): hand-made middle futures ---

DAYS = tuple(DATA + timedelta(days=k) for k in range(1, 31))  # Oct 2 .. Oct 31
BUFFER = 20_000


def test_never_crossing_has_no_day() -> None:
    from lookahead.alerts import dip_timing

    p50 = tuple(50_000 - 100 * k for k in range(30))  # falls, stays above the buffer
    assert dip_timing(DAYS, p50, BUFFER) == (None, DAYS[-1])  # still falling at the end
    flat_inside = tuple(30_000 if k != 10 else 25_000 for k in range(30))
    assert dip_timing(DAYS, flat_inside, BUFFER) == (None, None)


def test_a_crossing_with_the_low_inside_is_around_the_crossing_and_not_still_falling() -> None:
    from lookahead.alerts import dip_timing

    p50 = tuple(30_000 - 2_000 * k if k < 10 else 10_000 + 1_000 * (k - 10) for k in range(30))
    cross, falling = dip_timing(DAYS, p50, BUFFER)
    assert cross == DAYS[6] and falling is None  # the low (day 10) recovers before the end
    assert p50[6] < BUFFER <= p50[5]


def test_a_crossing_with_the_low_on_the_last_day_is_still_falling() -> None:
    from lookahead.alerts import dip_timing

    p50 = tuple(40_000 - 1_000 * k for k in range(30))
    cross, falling = dip_timing(DAYS, p50, BUFFER)
    assert cross == DAYS[21] and falling == DAYS[-1]
    assert p50[21] < BUFFER <= p50[20]
