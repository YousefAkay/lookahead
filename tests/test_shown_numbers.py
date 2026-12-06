"""Polish batch 2-5 made Home faster (Safe to spend in one pass, one forecast shared on Home,
cached counts); nothing shown may change. tests/fixtures/shown_numbers_before_2-5.json holds every
figure Home, Forecast and Budgets showed for synthetic A, B and C on main at 99a37a9, the commit
before the change (tests/shown_numbers.py, run against that commit's code; 431 figures). This
test runs the same collection on this code and compares. Synthetic data only, in a temporary
folder."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "tests" / "fixtures" / "shown_numbers_before_2-5.json"


@pytest.mark.slow
def test_home_forecast_and_budgets_show_exactly_the_same_figures(tmp_path: Path) -> None:
    env = {**os.environ, "LOOKAHEAD_DEMO": "1", "LOOKAHEAD_DEMO_DB": str(tmp_path / "demo.db"),
           "PYTHONPATH": str(ROOT)}  # fmt: skip
    env.pop("LOOKAHEAD_SYNTHETIC_DIR", None)  # the committed demo personas, as on main
    out = tmp_path / "after.json"
    script = ROOT / "tests" / "shown_numbers.py"
    done = subprocess.run(
        [sys.executable, str(script), str(ROOT), str(tmp_path), str(out)],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-3000:]
    before = json.loads(BEFORE.read_text())
    after = json.loads(out.read_text())
    assert sorted(after) == sorted(before)
    for page in before:
        assert after[page] == before[page], page
    assert sum(len(v) for v in before.values()) == 431
