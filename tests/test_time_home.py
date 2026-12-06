"""tools/time_home.py prints counts only: two times and two yes/no answers, never anything from
the database. Run on a made-up database in a temporary folder."""

import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.slow
def test_it_prints_two_times_and_two_yes_no_answers_only(tmp_path: Path) -> None:
    from lookahead.db import connect
    from lookahead.ingest.scotiabank import parse_export
    from lookahead.ingest.store import store_exports

    db = tmp_path / "made-up.db"
    conn = connect(db)
    export = ROOT / "data" / "synthetic" / "persona_B.csv"
    store_exports(conn, "synthetic-B", [(export.name, parse_export(export))],
                  datetime(2026, 10, 1))  # fmt: skip
    conn.close()
    env = {k: v for k, v in os.environ.items() if k != "LOOKAHEAD_DEMO"}
    done = subprocess.run(
        [sys.executable, "-m", "tools.time_home", "--db", str(db)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=600, check=False,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    lines = done.stdout.splitlines()
    assert len(lines) == 4
    assert re.fullmatch(r"Home first load: \d+\.\d s", lines[0])
    assert re.fullmatch(r"Home reload: \d+\.\d s", lines[1])
    assert lines[2:] == ["page raised an error: no", "error box shown: no"]  # a real load
    assert "synthetic" not in done.stdout and "$" not in done.stdout


def test_a_missing_database_is_said_plainly(tmp_path: Path) -> None:
    done = subprocess.run([sys.executable, "-m", "tools.time_home", "--db",
                           str(tmp_path / "none.db")], cwd=ROOT, capture_output=True, text=True,
                          timeout=120, check=False)  # fmt: skip
    assert done.returncode == 1 and done.stdout.strip() == "no database at that path"
