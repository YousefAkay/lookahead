# Safe-to-spend honesty check (synthetic development personas)

Made with `python -m eval.safe_to_spend_check`. Method in DECISIONS.md (2026-10-11, safe-to-spend). 12-month set, development personas only, the 40 weekly backtest origins: 800 origins, 20 personas. Stayed above = the observed closing balance was at or above the buffer on every day of the window.

Forecaster: v3 (fees on their real dates + 40% walk futures) (the app's default when the check ran).

Near the edge = a safe amount at most 2 times the usual everyday spending (DECISIONS, 2026-11-17, written before the run).

| Origins | Stayed above the buffer |
|---|---|
| a safe amount, actual everyday spending at or below it | 98% (650 of 661, 20 personas) |
| a safe amount, actual everyday spending above it | 26% (9 of 34, 9 personas) |
| no safe amount | 14% (15 of 105, 8 personas) |
| near the edge, actual everyday spending at or below it | 89% (31 of 35, 9 personas) |
| near the edge, actual everyday spending above it | 24% (8 of 33, 9 personas) |
| all | 84% (674 of 800, 20 personas) |

## By archetype (a safe amount, spending at or below it)

| Archetype | Stayed above |
|---|---|
| DHOME | 100% (117 of 117, 3 personas) |
| DRENT | 98% (82 of 84, 3 personas) |
| FREE | 100% (40 of 40, 1 personas) |
| IFAM | 100% (120 of 120, 3 personas) |
| ITIGHT | 89% (68 of 76, 3 personas) |
| SAL | 100% (120 of 120, 3 personas) |
| SEM | 100% (40 of 40, 1 personas) |
| TIGHT | 98% (63 of 64, 3 personas) |

Safe amount against the usual everyday spending (origins with both): median 11.1 times (n = 695).

Reading (rule written before the run): the 80 percent holds near the edge.

Origins overlap within a persona; the persona counts are the honest n.
