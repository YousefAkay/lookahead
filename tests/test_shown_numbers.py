"""Polish batch 2-5 made Home faster (Safe to spend in one pass, one forecast shared on Home,
cached counts); nothing shown may change. tests/fixtures/shown_numbers_before_2-5.json holds every
figure Home, Forecast and Budgets showed for synthetic A, B and C on main at 99a37a9, the commit
before the change (tests/shown_numbers.py, run against that commit's code; 431 figures). This
test runs the same collection on this code and compares. Synthetic data only, in a temporary
folder.

Polish batch 2-6 changed what is shown on purpose (the Safe to spend card on Home only, the
dip figures when there is no safe amount): tests/fixtures/shown_numbers_after_2-6.json is the
record after it (422 figures), and the change from the 2-5 record is pinned below figure by
figure, so nothing else moved.

Polish batch 2-6b changed the card's wording on purpose (one day for a dip, "Below your buffer
now", the window named in the sentence): tests/fixtures/shown_numbers_after_2-6b.json is the
record after it (426 figures), and its change from the 2-6 record is pinned the same way.

Polish batch 2-8 reordered the Forecast page and reworded it (audit item 11):
tests/fixtures/shown_numbers_after_2-8.json is the record after it (432 figures), its change from
the 2-6b record pinned the same way.

The 2026-12-07 clean-up moved the Forecast page's Planned items to the top of its folded sections:
tests/fixtures/shown_numbers_after_planned_move.json is the record after it (432 figures); only the
section's "7" (days) changed place."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BEFORE = ROOT / "tests" / "fixtures" / "shown_numbers_before_2-5.json"
AFTER_2_6 = ROOT / "tests" / "fixtures" / "shown_numbers_after_2-6.json"
AFTER_2_6B = ROOT / "tests" / "fixtures" / "shown_numbers_after_2-6b.json"
AFTER_2_8 = ROOT / "tests" / "fixtures" / "shown_numbers_after_2-8.json"
AFTER_MOVE = ROOT / "tests" / "fixtures" / "shown_numbers_after_planned_move.json"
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
# Batch 2-6b, every figure it changed: on synthetic-A (starts below the buffer) "Possible
# shortfall from Oct 2" becomes "Below your buffer now" (the forecast starts under the $200
# buffer); on synthetic-C the sentence's no-spending day (Oct 31) becomes its window ("more than 1
# in 5 ... in the next 30 days"), on Home and in the Forecast and Budgets lines. With no safe
# amount, Home's note no longer says "80 of every 100" and names the 30 forecast days instead.
CHANGED_2_6B = {
    "Home|synthetic-A": (["80", "100", "Oct 2"], ["30", "$200"]),
    "Home|synthetic-C": (["Oct 31", "80", "100"], ["1", "5", "30", "30"]),
    "5_Forecast|synthetic-C": (["Oct 31"], ["1", "5", "30"]),
    "10_Budgets|synthetic-C": (["Oct 31"], ["1", "5", "30"]),
}
# Batch 2-8, every figure it changed: on the Forecast page the Big one-time events note no longer
# gives the pass-through's "85 to 115 percent", and the new glossary line names the 500 simulated
# futures and the "80% of futures" band (the middle 8 in 10). Nothing else moves.
GLOSSARY = (["85", "115"], ["500", "80%", "8", "10"])
CHANGED_2_8 = {f"5_Forecast|synthetic-{name}": GLOSSARY for name in "ABC"}
# The Planned items move: its "within 7 days" comes earlier on the Forecast page; nothing else.
MOVED = {f"5_Forecast|synthetic-{name}": (["7"], ["7"]) for name in "ABC"}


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
    before = json.loads(AFTER_MOVE.read_text())
    after = json.loads(out.read_text())
    assert sorted(after) == sorted(before)
    for page in before:
        assert after[page] == before[page], page
    assert sum(len(v) for v in before.values()) == 432


def test_batch_2_6_changed_only_the_safe_to_spend_figures() -> None:
    """The 2-6 record is the 2-5 record with exactly the figures listed in CHANGED_2_6 taken out
    and put in (each in place, the rest in the same order)."""
    assert changes(BEFORE, AFTER_2_6) == CHANGED_2_6
    assert sum(len(v) for v in json.loads(BEFORE.read_text()).values()) == 431


def test_batch_2_6b_changed_only_the_card_wording_figures() -> None:
    assert changes(AFTER_2_6, AFTER_2_6B) == CHANGED_2_6B
    assert sum(len(v) for v in json.loads(AFTER_2_6.read_text()).values()) == 422


def test_batch_2_8_changed_only_the_forecast_pages_wording_figures() -> None:
    assert changes(AFTER_2_6B, AFTER_2_8) == CHANGED_2_8
    assert sum(len(v) for v in json.loads(AFTER_2_6B.read_text()).values()) == 426


def test_the_planned_items_move_changed_only_the_order_of_its_own_figure() -> None:
    assert changes(AFTER_2_8, AFTER_MOVE) == MOVED
    assert sorted(json.loads(AFTER_2_8.read_text())["5_Forecast|synthetic-A"]) == sorted(
        json.loads(AFTER_MOVE.read_text())["5_Forecast|synthetic-A"]
    )


def changes(before: Path, after: Path) -> dict[str, tuple[list[str], list[str]]]:
    """Per page, the figures taken out of `before` and put into `after` (each in place)."""
    import difflib

    old = json.loads(before.read_text())
    new = json.loads(after.read_text())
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
    return changed
