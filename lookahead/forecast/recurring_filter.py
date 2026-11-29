"""Which recurring series the forecast should not place: the rules live in
lookahead/recurring_filter.py (moved there on 2026-11-28 so the Scenario calculator can use the
same rules without importing the forecaster). This module keeps the old import path."""

from lookahead.recurring_filter import (
    DEFAULT_FIX,
    PERIOD_DAYS,
    PERIODS_BEFORE_ENDED,
    RecurringFix,
    is_possibly_ended,
    is_weekly_card,
    last_real_payment,
    possibly_ended_keys,
    weekly_card_keys,
)

__all__ = [
    "DEFAULT_FIX",
    "PERIOD_DAYS",
    "PERIODS_BEFORE_ENDED",
    "RecurringFix",
    "is_possibly_ended",
    "is_weekly_card",
    "last_real_payment",
    "possibly_ended_keys",
    "weekly_card_keys",
]
