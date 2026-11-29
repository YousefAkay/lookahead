"""tools/walk_check.py on a made-up account of 775 days: the counts the Forecast page uses, and
nothing but numbers and yes/no in the output."""

import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from lookahead.db import connect
from tests.test_forecast_v2 import ACCOUNT, insert
from tools import walk_check

FIRST, LAST = date(2024, 9, 18), date(2026, 10, 31)  # 774 days, a posting every 2 days


@pytest.fixture
def db(tmp_path: Path) -> Path:
    path = tmp_path / "w.db"
    conn = connect(path)
    balance, day, k = 300_000, FIRST, 0
    while day <= LAST:
        cents = 120_000 if day.day == 1 else -(1500 + 700 * (k % 5))
        balance += cents
        insert(conn, day, cents, "pos purchase" if cents < 0 else "payroll deposit",
               "Apos Shop" if cents < 0 else "Employer ", balance)  # fmt: skip
        day += timedelta(days=2)
        k += 1
    conn.close()
    return path


def test_a_775_day_account_has_336_stretches_both_ways(
    db: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert walk_check.main(["--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "accounts: 1" in out
    assert "dates not YYYY-MM-DD 0" in out
    assert "closing series 773" in out and "horizon 30" in out
    assert "stretches in forecast 336" in out and "stretches direct 336" in out


def test_it_prints_no_ids_dates_names_or_amounts(
    db: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    walk_check.main(["--db", str(db)])
    out = capsys.readouterr().out
    assert ACCOUNT not in out and "Apos" not in out and "Employer" not in out
    assert not re.search(r"\d{4}-\d{2}-\d{2}", out)  # no dates
    assert "$" not in out and "300000" not in out
    for line in out.splitlines():  # every value is a number, a yes/no or a fixed phrase
        assert re.fullmatch(r"[A-Za-z_ :,\-0-9.]*", line), line


def test_a_missing_database_is_refused_without_creating_it(tmp_path: Path) -> None:
    missing = tmp_path / "none.db"
    assert walk_check.main(["--db", str(missing)]) == 1
    assert not missing.exists()
