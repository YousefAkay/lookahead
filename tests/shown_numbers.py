"""Every number Home, Forecast and Budgets show, for the synthetic demo accounts A, B and C: the
before/after check of polish batch 2-5 (speed only, so nothing shown may change).

    python tests/shown_numbers.py ROOT WORK OUT.json

runs ROOT's app code (start it with cwd ROOT and PYTHONPATH ROOT) in demo mode, so "today" is the
day after the made-up data and nothing depends on the real calendar. One session per account
opens Home, then Forecast, then Budgets, as a visitor would, so the pages share their caches. The
numbers are the money amounts, percentages, dates and other figures in every element's text
(HTML tags removed). Synthetic data only; WORK is a temporary folder for the demo database.
"""

import json
import os
import re
import sys
from pathlib import Path

PAGES = ("pages/5_Forecast.py", "pages/10_Budgets.py")
ACCOUNTS = ("synthetic-A", "synthetic-B", "synthetic-C")
MONTHS = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
NUMBER = re.compile(
    rf"[−-]?\$[\d,]+(?:\.\d+)?|[<>]?\d+(?:\.\d+)?%|(?:{MONTHS})[a-z]* \d{{1,2}}(?:, \d{{4}})?"
    r"|\d[\d,]*(?:\.\d+)?"
)
STYLE = re.compile(r"<style>.*?</style>", re.S)  # the app's CSS: sizes, not figures
TAG = re.compile(r"<[^>]*>")


def numbers_of(at) -> list[str]:  # type: ignore[no-untyped-def]
    """The figures in the page's text, in page order."""
    texts = [str(m.value) for m in at.markdown]
    texts += [f"{m.label} {m.value} {m.delta}" for m in at.metric]
    for kind in ("caption", "info", "warning", "success", "error"):
        texts += [str(e.value) for e in getattr(at, kind)]
    return [n for t in texts for n in NUMBER.findall(TAG.sub(" ", STYLE.sub(" ", t)))]


def collect(root: Path, work: Path) -> dict[str, list[str]]:
    from streamlit import config as st_config
    from streamlit.testing.v1 import AppTest

    st_config.set_option("server.address", "localhost")
    out: dict[str, list[str]] = {}
    for account in ACCOUNTS:
        at = AppTest.from_file(str(root / "app" / "Home.py"), default_timeout=600)
        at.query_params["account"] = account
        at.run()
        assert not at.exception, at.exception
        out[f"Home|{account}"] = numbers_of(at)
        for page in PAGES:
            at.switch_page(page).run()  # the test runner drops the address on a switch,
            box = next(b for b in at.selectbox if b.label == "Account")  # so pick it again
            if box.value != account:
                box.set_value(account).run()
            assert not at.exception, at.exception
            assert next(b for b in at.selectbox if b.label == "Account").value == account
            out[f"{Path(page).stem}|{account}"] = numbers_of(at)
    return out


def main() -> None:
    root, work, target = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    assert os.environ.get("LOOKAHEAD_DEMO") == "1" and os.environ.get("LOOKAHEAD_DEMO_DB")
    work.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(collect(root, work), indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
