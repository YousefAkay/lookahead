"""Time Home's first load (cold: a fresh process, every cache empty), then a second load (warm).
Counts only: it prints seconds and whether the page raised, never anything from the database.

    .venv/bin/python -m tools.time_home --db PATH

The time is the server's work for the page (Streamlit's test runner runs the page script exactly
as a browser visit does, without the browser's own drawing time).
"""

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, type=Path)
    args = parser.parse_args()
    if not args.db.exists():
        print("no database at that path")
        return 1
    os.environ["LOOKAHEAD_PRIVATE_DB"] = str(args.db.resolve())
    os.environ.pop("LOOKAHEAD_DEMO", None)  # demo mode would time the demo, not this database
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from streamlit import config as st_config
    from streamlit.testing.v1 import AppTest

    st_config.set_option("server.address", "localhost")  # as `streamlit run` on this computer
    times = []
    raised = False
    boxes = False
    for _ in range(2):  # first load (cold), then a reload (warm caches)
        at = AppTest.from_file(str(ROOT / "app" / "Home.py"), default_timeout=300)
        at.query_params["data"] = "My data"
        start = time.perf_counter()
        at.run()
        times.append(time.perf_counter() - start)
        raised = raised or bool(at.exception)
        boxes = boxes or bool(at.error)  # e.g. the local-only refusal: not a real load
    print(f"Home first load: {times[0]:.1f} s")
    print(f"Home reload: {times[1]:.1f} s")
    print(f"page raised an error: {'yes' if raised else 'no'}")
    print(f"error box shown: {'yes' if boxes else 'no'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
