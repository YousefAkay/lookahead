"""Home's "Needs a look" card: the alerts already recorded, plus the shortfall alert as the
Forecast page would show it now.

It reads the stored alert episodes only (lookahead/recurring_alerts.py for recurring payments,
lookahead/alerts.py for a possible shortfall, lookahead/budget_alerts.py for a possible
overspend). The Recurring, Forecast and Budgets pages keep the episodes up to date.

The shortfall alert is the exception (polish audit item 1): it is recorded only when the
Forecast page looks at the forecast, so Home would miss a new one until that page is opened.
`shortfall_as_forecast_shows` makes the Forecast page's own look on an in-memory copy of the
database and reads the alert from the copy: the same answer, with nothing written.
"""

import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta

from lookahead.alerts import Episode, active_alert, episodes, record_run
from lookahead.budget_alerts import BudgetEpisode, open_budget_alerts
from lookahead.budgets import month_key
from lookahead.forecast.path import Forecast, build_forecast
from lookahead.recurring_alerts import open_alerts


@dataclass(frozen=True)
class NeedsALook:
    recurring: int  # recurring alerts open and not dismissed
    shortfall: Episode | None  # the open shortfall alert, if any
    budgets: tuple[BudgetEpisode, ...] = ()  # budget alerts open and not dismissed

    @property
    def anything(self) -> bool:
        return self.recurring > 0 or self.shortfall is not None or bool(self.budgets)


def needs_a_look(conn: sqlite3.Connection, account: str) -> NeedsALook:
    """What is open for an account. A database from before an alert's tables existed (opened
    read-only, as Home does) has nothing open of that kind."""
    try:
        recurring = len(open_alerts(conn, account))
    except sqlite3.OperationalError:
        recurring = 0
    try:
        shortfall = active_alert(conn, account)
    except sqlite3.OperationalError:
        shortfall = None
    return NeedsALook(recurring, shortfall, current_budget_alerts(conn, account))


def current_budget_alerts(conn: sqlite3.Connection, account: str) -> tuple[BudgetEpisode, ...]:
    """Open budget alerts of the current budget month only: the month of the day after the last
    posted row, as on the Budgets tab. An earlier month's alert ends only when the tab next looks,
    so after an import Home would otherwise still list it."""
    try:
        row = conn.execute("SELECT MAX(posted_date) FROM transactions WHERE account = ?",
                           (account,)).fetchone()  # fmt: skip
    except sqlite3.OperationalError:  # an old read-only database: nothing to list
        return ()
    if not row or not row[0]:
        return ()
    current = month_key(date.fromisoformat(row[0]) + timedelta(days=1))
    return tuple(e for e in open_budget_alerts(conn, account) if e.month >= current)


def shortfall_as_forecast_shows(
    conn: sqlite3.Connection, account: str, key: bytes | None, forecast: Forecast | None = None
) -> Episode | None:  # fmt: skip
    """The shortfall episode the Forecast page would show now (open or dismissed; None: no
    alert): its look at the default forecast is made on an in-memory copy, so `conn` (which may
    be read-only) is never written. `forecast`: that default forecast, already built from `conn`
    (Home shares one with Safe to spend); None builds it here."""
    copy = sqlite3.connect(":memory:")
    copy.row_factory = sqlite3.Row  # rows by column name, as the Forecast page reads them
    try:
        conn.backup(copy)
        if not copy.execute("SELECT 1 FROM sqlite_master WHERE name = 'alert_episodes'").fetchone():
            return None  # a database from before the alert tables: nothing to show (review N4)
        if forecast is None:
            forecast = build_forecast(copy, account, "weekday", None, key)  # the Forecast page's
        if forecast is None:
            return None
        record_run(copy, account, forecast)
        return next((e for e in episodes(copy, account) if e.closed_on is None), None)
    finally:
        copy.close()
