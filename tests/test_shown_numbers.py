"""Polish batch 2-5 made Home faster (Safe to spend in one pass, one forecast shared on Home,
cached counts); nothing shown may change. tests/fixtures/shown_numbers_before_2-5.json holds every
figure Home, Forecast and Budgets showed for synthetic A, B and C on main at 99a37a9, the commit
before the change (tests/shown_numbers.py, run against that commit's code; 431 figures). This
test runs the same collection on this code and compares. Synthetic data only, in a temporary
folder.

Polish batch 2-6 changed what is shown on purpose (the Safe to spend card on Home only, the
dip figures when there is no safe amount): tests/fixtures/shown_numbers_after_2-6.json is the
record after it (422 figures), and the change from the 2-5 record is pinned below figure by
figure, so nothing else moved."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "tests" / "fixtures" / "shown_numbers_before_2-5.json"
AFTER_2_6 = ROOT / "tests" / "fixtures" / "shown_numbers_after_2-6.json"
# Batch 2-6, every figure it changed: Home gains the middle future's dip on the two accounts with
# no safe amount (the day, how far below the buffer, the lowest balance and its day); the Forecast
# page loses the card (its window, usual spending, amount and "80 of every 100" note).
CHANGED_2_6 = {
    "Home|synthetic-A": ([], ["Oct 2", "$272.98", "−$72.98", "Oct 8"]),
    "Home|synthetic-C": ([], ["Oct 12", "$437.64", "−$237.64", "Oct 31"]),
    "5_Forecast|synthetic-A": (["80", "100", "Oct 9", "$35.69", "30"], []),
    "5_Forecast|synthetic-B": (["$366", "80%", "80", "100", "Oct 15", "$43.19", "30"], []),
    "5_Forecast|synthetic-C": (["80", "100", "30", "$23.42", "30"], []),
}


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
    before = json.loads(AFTER_2_6.read_text())
    after = json.loads(out.read_text())
    assert sorted(after) == sorted(before)
    for page in before:
        assert after[page] == before[page], page
    assert sum(len(v) for v in before.values()) == 422


def test_batch_2_6_changed_only_the_safe_to_spend_figures() -> None:
    """The 2-6 record is the 2-5 record with exactly the figures listed in CHANGED_2_6 taken out
    and put in (each in place, the rest in the same order)."""
    import difflib

    old = json.loads(BEFORE.read_text())
    new = json.loads(AFTER_2_6.read_text())
    assert sorted(old) == sorted(new)
    changed = {}
    for page in old:
        gone: list[str] = []
        added: list[str] = []
        ops = difflib.SequenceMatcher(None, old[page], new[page], autojunk=False).get_opcodes()
        for op, i1, i2, j1, j2 in ops:
            if op != "equal":
                gone += old[page][i1:i2]
                added += new[page][j1:j2]
        if gone or added:
            changed[page] = (gone, added)
    assert changed == CHANGED_2_6
    assert sum(len(v) for v in old.values()) == 431
