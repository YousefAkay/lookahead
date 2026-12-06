"""The forecast and safe-to-spend, byte for byte, as they were before the budgets (reviewer N7).

The budgets moved the futures' week draws into one shared function and gave the forecast a few
read-only extras; the output must not move. EXPECTED is the SHA-256 of `dump()` computed on main at
67475ca, the commit before that change (the same function, run against that commit's code), on the
synthetic demo personas A, B and C (never held-out) at five data dates each, with the app's 500
futures. A later change to the forecaster that is meant to move the output updates EXPECTED in the
same commit and says why.

Since 2026-11-28 the app's default forecaster is v3 (F + d, DECISIONS.md). The v1 digest above
stays as it was, now run with v1 selected (`V1_OPTIONS`): v1 must stay byte-identical.
EXPECTED_V3 is the same dump with the default (v3), computed when v3 became the default
(forecaster-v3-dev); a change meant to move it updates it in the same commit and says why.

Polish batch 2-1 (2026-12-06) changed only what safe-to-spend shows as the usual spending (the
Forecast page's figure) and kept the old window average in `window_usual_cents_per_day`. `old_repr`
writes the result as it was written before, from that kept average, so both digests stay as they
were: the forecast, the futures and the safe amount did not move.
"""

import hashlib
import tempfile
from datetime import date, datetime
from pathlib import Path

import pytest

SYNTHETIC = Path(__file__).resolve().parents[1] / "data" / "synthetic"
AS_OF = (date(2026, 6, 30), date(2026, 7, 31), date(2026, 8, 14), date(2026, 9, 1), None)
EXPECTED = "1a2f6cf0e917abd99852d094779b3e1a9656ea960dcc9a499832fdf10c03c821"
EXPECTED_V3 = "c7b4894cde96730ba40703f8c6bf575529f55e270cd148a695c4a807935fe580"


def old_repr(s) -> str:  # type: ignore[no-untyped-def]
    """Safe-to-spend written as before polish batch 2-1: the usual spending averaged over the
    window, and no field for it."""
    from dataclasses import replace

    text = repr(replace(s, usual_cents_per_day=s.window_usual_cents_per_day))
    tail = f", window_usual_cents_per_day={s.window_usual_cents_per_day})"
    assert text.endswith(tail)
    return text[: -len(tail)] + ")"


def dump(v1: bool = True) -> str:
    """Every forecast day, the whole simulation and safe-to-spend, as text: v1's (V1_OPTIONS) or
    the default forecaster's."""
    from lookahead.db import connect
    from lookahead.forecast.path import DEFAULT_OPTIONS, V1_OPTIONS, build_forecast
    from lookahead.ingest.scotiabank import parse_export
    from lookahead.ingest.store import store_exports
    from lookahead.safe_to_spend import safe_to_spend_from

    with tempfile.TemporaryDirectory() as tmp:
        conn = connect(Path(tmp) / "golden.db")
        for name in "ABC":
            export = SYNTHETIC / f"persona_{name}.csv"
            store_exports(conn, f"synthetic-{name}", [(export.name, parse_export(export))],
                          datetime(2026, 10, 1))  # fmt: skip
        out = []
        for name in "ABC":
            for as_of in AS_OF:
                f = build_forecast(conn, f"synthetic-{name}", "weekday", as_of, None,
                                   options=V1_OPTIONS if v1 else DEFAULT_OPTIONS)  # fmt: skip
                assert f is not None
                days = [(d.day, d.balance_cents, d.spending_cents) for d in f.days]
                out.append(repr((name, as_of, days, f.simulation)))
                out.append(old_repr(safe_to_spend_from(f)))
        conn.close()
    return "\n".join(out)


def digest(v1: bool = True) -> str:
    return hashlib.sha256(dump(v1).encode()).hexdigest()


@pytest.mark.slow
def test_the_forecast_and_safe_to_spend_are_unchanged_byte_for_byte() -> None:
    assert digest() == EXPECTED  # v1, selected explicitly


@pytest.mark.slow
def test_the_default_v3_forecast_and_safe_to_spend_are_unchanged_byte_for_byte() -> None:
    assert digest(v1=False) == EXPECTED_V3
