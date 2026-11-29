"""Count-only check of the Forecast page's walk stretches ("N stretches here").

Recomputes, read-only, what the Forecast page computes: the daily closing series, the forecast's
walk windows, and the same windows worked out directly. Prints numbers and yes/no only: never
account ids, dates, names or amounts. Accounts are numbered 1, 2, ... in sorted order.

    .venv/bin/python -m tools.walk_check --db data/private/db/lookahead.db

How to read it: both stretch counts at 336 with a closing series of about the span in days means
the code is fine on that file (if the page shows less, it reads another file or runs from another
folder); a closing series much shorter than the span means the series is cut when loaded; the two
stretch counts differing means something between loading and the walk windows.
"""

import argparse
import os
import sqlite3
import sys
from datetime import date
from pathlib import Path

import lookahead
from lookahead.forecast.path import DEFAULT_OPTIONS, build_forecast
from lookahead.forecast.v2 import closing_balances, walk_windows

FUTURES = 20  # the stretches do not depend on the number of futures; fewer is quicker


def _iso(text: str) -> bool:
    return len(text) == 10 and text[4] == "-" and text[7] == "-"


def report(conn: sqlite3.Connection) -> list[str]:
    """The lines to print: numbers and yes/no only."""
    accounts = sorted(r[0] for r in conn.execute("SELECT DISTINCT account FROM transactions"))
    here = Path(lookahead.__file__).resolve().parents[1] == Path.cwd().resolve()
    lines = [
        f"code from this folder: {'yes' if here else 'no'}",
        f"LOOKAHEAD_PRIVATE_DB set: {'yes' if 'LOOKAHEAD_PRIVATE_DB' in os.environ else 'no'}",
        f"options: walk_share {DEFAULT_OPTIONS.walk_share}, "
        f"walk_any_history {'yes' if DEFAULT_OPTIONS.walk_any_history else 'no'}",
        f"accounts: {len(accounts)}",
    ]
    for n, account in enumerate(accounts, start=1):
        dates = [r[0] for r in conn.execute(
            "SELECT posted_date FROM transactions WHERE account = ?", (account,))]  # fmt: skip
        parsed = [date.fromisoformat(d) for d in dates if _iso(d)]
        span = (max(parsed) - min(parsed)).days + 1 if parsed else 0
        f = build_forecast(conn, account, "weekday", None, None, futures=FUTURES)
        if f is None or f.inputs is None or not parsed:
            lines.append(f"account {n}: no forecast")
            continue
        end = f.start.data_last_updated
        closing = closing_balances(conn, account, end)
        horizon = len(f.days)
        direct = walk_windows(closing, horizon, len(closing), year_required=False)
        lines.append(
            f"account {n}: rows {len(dates)}, posting days {len(set(dates))}, "
            f"dates not YYYY-MM-DD {len(dates) - len(parsed)}, span days {span}, "
            f"days from last posting to forecast data end {(end - max(parsed)).days}, "
            f"closing series {len(closing)}, horizon {horizon}, "
            f"stretches in forecast {len(f.inputs.walk_paths)}, stretches direct {len(direct)}"
        )
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.walk_check",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--db", type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.db.exists():
        print("no database at that path")
        return 1
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)  # read-only: writes nothing
    try:
        for line in report(conn):
            print(line)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
