# Forecaster v3: pre-registration (approved, 2026-11-28)

I chose this rule after seeing development numbers. v2's target was absolute: average 80% band
coverage between 75 and 85 percent and day-30 coverage at least 70 percent on every set. No setting
I looked at on development data meets it on the 12-month set at day 30 (the best is 66.4 percent).
v3 therefore uses a relative target: closer to 80 percent than v1, by a margin, without going over
85, and never worse at day 30. The target changed after I saw development numbers, and this file
says so here and in section 6. The fresh held-out set locked for v2 (DECISIONS 2026-11-27,
`docs/fresh_set.json`) has never been opened. v3 uses it once, by the rules below. Nothing in
sections 2 to 5 has been run on it.

## 1. Why

**The v2 result (DECISIONS 2026-11-28).** None of the five v2 variants (F, F+a, F+b, F+a+b,
F+a+b+d) met v2's coverage band on development data. Cross-fitted average coverage (day 30 in
brackets), 12-month / 24-month / Berka: v1 58.9% (49.0) / 63.1% (58.7) / 57.0% (75.3). F, fees on
their real dates, fixed Berka's early days (57.0% to 74.9% average) and did little on the synthetic
sets. A stretch fitted across all three sets could not fit both data sources: once wide enough for
the synthetic personas, Berka went over 85%. The report's skill-against-v1 column had a pairing bug,
which is corrected in the report and the ledger. Corrected, F and F+a are level with v1. F+b and F+a+b
are worse on Berka (−11.9 and −11.1 points), and F+a+b+d is better on all three sets (+0.6 / +1.5 /
+1.6). n: 12-month 726 origins (20
personas), 24-month 717 (20), Berka 7,135 (200 development accounts).

**Two diagnoses on the saved development futures (2026-11-28, read-only, nothing committed).** I
looked at 22 distinct settings:

1. The ceiling of per-account widening: each unit's own best k(h), fitted in-sample on all its
   origins, on F, in 2 forms:
   - k never falling from one day to the next: over 85% average on all three sets (85.9 / 86.0 /
     89.9);
   - k free per day: 80.5 / 80.8 / 82.3 average, 80.3 / 81.2 / 84.2 at day 30.

   That is 2 settings.
2. Walk mixing without the stretch, under v2's rule (no walk futures with fewer than 365 days of
   history): F+d at w = 0.1, 0.2, 0.3, 0.4, 0.5 and F+a+d at the same shares. No 12-month origin has
   365 days, so the 12-month set stayed at F's and F+a's numbers. That is 10 settings.
3. Walk mixing with no 365-day rule: the same 2 variants × 5 shares. The walk futures are used
   whenever the random-walk baseline exists. These differ from item 2 only on the 12-month set, and
   the 24-month and Berka cells matched item 2 exactly. That is 10 settings.

I also looked at, without counting them as settings:
- the per-day and per-kind breakdown of the already-scored F+b on the 24-month set;
- how many already-resolved forecasts each origin has behind it;
- an alert check of 4 of the settings above at the old 0.35 threshold.

Development numbers of item 3, with w fixed rather than cross-fitted. Cells: average coverage /
day-30 coverage / CRPS skill vs v1 / CRPS skill vs the random walk (skills in points; skill vs v1
with records paired by unit and origin):

| variant | w | 12-month, 726 (20) | 24-month, 717 (20) | Berka, 7,135 (200) |
|---|---|---|---|---|
| F+d | 0.1 | 64.0 / 52.5 / +1.6 / +11.5 | 68.7 / 62.8 / +1.3 / +10.4 | 76.1 / 75.9 / +2.1 / +5.1 |
| F+d | 0.2 | 70.4 / 57.9 / +2.7 / +12.4 | 74.8 / 66.0 / +2.7 / +11.6 | 78.6 / 77.3 / +3.8 / +6.8 |
| F+d | 0.3 | 73.8 / 60.6 / +3.1 / +12.8 | 78.1 / 70.2 / +3.2 / +12.1 | 80.6 / 78.4 / +4.9 / +7.8 |
| F+d | 0.4 | 75.8 / 63.1 / +2.9 / +12.6 | 80.2 / 73.5 / +3.3 / +12.2 | 81.8 / 79.2 / +5.4 / +8.2 |
| F+d | 0.5 | 77.1 / 65.6 / +2.1 / +11.9 | 81.7 / 76.2 / +2.6 / +11.5 | 82.6 / 79.8 / +5.3 / +8.2 |
| F+a+d | 0.1 | 65.4 / 56.6 / +1.7 / +11.6 | 69.8 / 64.6 / +1.4 / +10.4 | 77.0 / 77.6 / +2.2 / +5.2 |
| F+a+d | 0.2 | 71.6 / 60.2 / +2.8 / +12.5 | 75.6 / 69.0 / +2.7 / +11.6 | 79.2 / 78.8 / +3.8 / +6.7 |
| F+a+d | 0.3 | 74.5 / 63.1 / +3.2 / +12.9 | 78.7 / 72.9 / +3.3 / +12.1 | 81.1 / 79.7 / +4.9 / +7.8 |
| F+a+d | 0.4 | 76.3 / 64.5 / +2.9 / +12.7 | 80.6 / 74.6 / +3.3 / +12.2 | 82.2 / 80.2 / +5.3 / +8.2 |
| F+a+d | 0.5 | 77.5 / 66.4 / +2.2 / +11.9 | 81.9 / 77.0 / +2.6 / +11.5 | 82.9 / 80.8 / +5.3 / +8.2 |

The alert check at 0.35, every origin. "On" means an alert was on in the 30 days before the dip.
"Opened" means an alert opened before the dip.

| setting | 12-month: on / opened / precision | 24-month: on / opened / precision | Berka: on / opened / precision |
|---|---|---|---|
| v1 | 47/52 / 25/52 / 76% (22/29) | 45/51 / 16/51 / 68% (15/22) | 238/283 / 174/283 / 34% (199/579) |
| F+d 0.3 | 47/52 / 19/52 / 69% (18/26) | 45/51 / 15/51 / 70% (16/23) | 241/283 / 190/283 / 38% (222/587) |
| F+d 0.4 | 47/52 / 19/52 / 65% (17/26) | 45/51 / 16/51 / 70% (16/23) | 241/283 / 190/283 / 38% (217/567) |
| F+a+d 0.3 | 47/52 / 21/52 / 68% (19/28) | 45/51 / 15/51 / 70% (16/23) | 240/283 / 187/283 / 38% (216/575) |
| F+a+d 0.4 | 47/52 / 20/52 / 67% (18/27) | 45/51 / 15/51 / 71% (15/21) | 240/283 / 187/283 / 38% (214/564) |

n: 12-month 800 origins (20 personas), 24-month 800 (20), Berka 8,000 (200 accounts).

**The 365-day rule is dropped.** v2 gave d no walk futures when an origin had fewer than 365 days
of history. That kept d off at every 12-month origin, although the random-walk baseline is defined
there. In v3, walk futures exist exactly when the baseline walk does: at least 20 windows of 30
days within the up to 365 days before the origin (`eval.baselines.random_walk_paths`). An origin
with no baseline walk is not scored, as before, and in the app it gets no walk futures. On the
12-month development set, all 726 scored origins have a walk, with a median of 172 windows (30 to
305). On the 24-month set and Berka, every scored origin has 336.

**Why the target is now relative.** Even with walk futures on every 12-month origin, no setting
reaches 70 percent at day 30 there. The best is 66.4 percent, against v1's 49.0. The 12-month
histories hold fewer and shorter windows, which my reading (not tested) says makes their walk
futures narrow at day 30. A rule that asks for a clear move towards 80 percent, and allows no loss
at day 30 and no loss in accuracy, can be met by an honest improvement on short histories. An
absolute band could not.

## 2. The two variants (the only ones counted)

- **F+d.** F (fees on their real dates, as in v2 with its section 8 readings), with a fixed share w
  of the 500 futures replaced from day 1 by random-walk paths (the account's own balance changes
  over 1 to 30 days in the up to 365 days before the origin, as `eval.baselines` builds them).
  This happens whenever the baseline walk exists, so no future switches mid-path.
- **F+a+d.** F+a (F plus an own spending rate per future, as in v2), with walk futures mixed in the
  same way.

There is no stretch (b) in either variant. As in v2, d applies to the main futures only: the band,
the dip chance, the lowest balances, Safe to spend and the scores. The "without irregular deposits"
futures stay as F or F+a draws them.

**w** is chosen from 0.1, 0.2, 0.3, 0.4 and 0.5 by cross-fitted pooled development CRPS skill
against v1, with records paired by unit and origin. An exact tie goes to the smaller w. Each
variant is a run in the ledger, with its development numbers, whatever they are.

**Counted variants.** These 2 are counted on top of v2's 5 (F, F+a, F+b, F+a+b, F+a+b+d), so 7
forecaster variants are counted in total. The ledger records that count with every v3 entry.

## 3. Choosing the winner on development data

**Cross-fitting, as v2.** Each development set (12-month, 24-month, Berka primary development) is
split into 5 groups by persona or account (sorted ids, every fifth). For each group, w is chosen on
the other 4 groups of all three sets, with each set weighted equally. The variant is then scored on
the held-back group. The five scored groups together give the variant's development numbers.
Eligibility and the winner use the cross-fitted numbers only, never numbers fitted on all the
development data. The final w is then chosen on all
the development data and frozen, in a commit, before the fresh run.

**Eligible** means that on every development set:
- the cross-fitted average 80% coverage over days 1-30 is closer to 80 percent than v1's (absolute
  distance), and not above 85 percent;
- its CRPS skill against v1 (mean of 30 days, records paired by unit and origin) is above 0.

**The winner** is the eligible variant with the higher pooled skill against v1: the mean over the
three sets, each set weighted equally. A tie within 0.1 percentage point goes to F+d, which has
fewer parts. If neither variant is eligible, nothing goes to the fresh set and v1 stays.

## 4. The adopt rule, on each fresh set

The winner and v1 are run once, by the same code, in one run, on each fresh set: Berka (200
accounts × 40 origins), 12-month (10 personas × 40 origins) and 24-month (10 personas × 40
origins). The winner is adopted only if all four conditions hold:

1. **(a)** On each of the three sets, its average 80% coverage over days 1-30 is at least 5
   percentage points closer to 80 percent than v1's (|v1 − 80| − |winner − 80| ≥ 5), and not above
   85 percent. Condition (a) also holds on a set if the winner's average coverage is between 75 and
   85 percent and no further from 80 percent than v1's (|winner − 80| ≤ |v1 − 80|).
2. **(b)** On each of the three sets, its day-30 coverage is not lower than v1's.
3. **(c)** On each of the three sets, its CRPS skill against v1 (mean of 30 days, records paired by
   unit and origin) is at least +1.0 point.
4. **(d)** Pooled over the three sets (the counts added across the sets, then one rate each), its
   dips caught and its precision are each at most 3 percentage points below v1's. "Caught" is
   counted as on 2026-11-19: an alert on in the 30 days before the dip. The winner uses an alert
   threshold re-picked on development data by the existing procedure (43cc156, as applied on
   2026-11-19: the 12-month development set, leave one persona out, the highest recall of
   shortfalls with precision of at least 70 percent and at most 0.1 false alerts per 30 days). v1
   uses 0.35. If the re-pick finds no qualifying threshold, the winner uses 0.35, the same as v1, and
   (d) is judged at that.

The results also give, for reporting only (not conditions), for v1 and the winner on each set:
- dips caught "opened before the dip";
- the dips caught and precision per set;
- the CRPS skill against the random walk and against "balance stays".

If any condition fails, v1 stays, and I say so in DECISIONS and the README with every number and
its n.

## 5. Running it once

The same rules as v2, which follow the 2026-11-19 protocol:
- One command, with a dry run on development data first.
- Every attempt goes in a tracked ledger, committed before the next one.
- Results are written to the ledger before any number is shown, and there is no second run once a
  number is shown.

**Void rules.** The run is void, and shows nothing, if any of these happens:
- a set lacks its units × 40 origins;
- an origin lacks 500 futures;
- a score is NaN;
- the forecaster's logic version is not the one committed for v3;
- the futures were made by more than one commit;
- v1 does not reproduce its recorded development numbers (checked on the development dry run).

A fix may change only the harness. It is committed and disclosed, and the whole command runs
again.

## 6. Disclosures

As in v2:
- **The generator was tuned on development data.** The synthetic generator was tuned while looking
  at development balances. The fresh personas reuse the recorded specs of the held-out slots (their
  generated balances were seen on 2026-10-08/09, and their held-out results are known since
  2026-11-20); only the drawn parameters and transactions are new.
- **The fresh Berka accounts were not chosen blind to every count.** They were chosen by a
  count-only pass over every account, and the 2026-10-17 Berka gate report pooled dip events over a
  group that includes them.
- **w is fitted on development data.** The development numbers that choose the winner are
  cross-fitted (section 3), and the frozen final w is chosen on all of the development data.
- **The winner's alert threshold** is re-picked on development data before the fresh run. If the
  re-pick finds no threshold that qualifies, the winner uses v1's 0.35. On development data, these
  settings had 65-69 percent precision at 0.35 on the 12-month set, under the procedure's 70, so this
  fallback may well be the one used.

New in v3:
- **The relative target was chosen after the absolute one proved out of reach on development
  data**, after I had seen v2's result and the 22 settings listed in section 1.
- **Both variants and the dropped 365-day rule were chosen after I saw their development numbers**
  at every candidate share (section 1, item 3). The cross-fitted development stage therefore has a
  nearly known outcome: in the fixed-w table every cell is closer to 80 percent than v1, at most 85
  percent, and above 0 against v1. The fresh set is the only clean test.
- **On development data, 12-month alerts opened later** with walk futures: at 0.35, an alert opened
  before the dip for 19 to 21 of 52 dips, against 25 of 52 for v1, and precision fell from 76% to
  65-69%. Condition (d) uses "on", which did not change there (47 of 52). "Opened" is reported but
  is not a condition.
- **Development scoring reuses the v2 development futures** (commit fd3be33) and their saved
  random-walk windows, backed by the equivalence tests (tests/test_forecast_v3.py: the harness's
  F+d and F+a+d futures equal the forecaster's own with `walk_any_history` on, under and over a
  year of history).
- **Berka outweighs the synthetic sets in condition (d)**, because its counts are larger (283
  development dips against 52 and 51).

## 7. My prediction, written before any v3 run

F+d wins at w=0.4 and passes on all four conditions; the closest call is (c) on the 12-month set,
about +2-3.

## 8. Readings, recorded before any scoring

Points the text above leaves open, read by me on 2026-11-28 before any v3 development number
exists:

1. **Development data.** The saved v2 development futures (commit fd3be33) and their saved walk
   windows are used, with no re-simulation. The equivalence tests back it.
2. **Fresh run code path.** The fresh futures are built the same way as on development data:
   simulate F or F+a and the walk windows, then mix them in the harness, with the same
   equivalence test.
3. **Scored origins.** Those not already below the line and with a walk (at least 20 windows of
   30 days), the same origins for v1 and the winner.
4. **Void count.** "Units × 40 origins" counts every origin, not only scored ones.
5. **Walk mixing.** The first round(w × 500) futures are replaced, with seed 0, as the app does.
6. **All comparisons on unrounded numbers, with these boundaries.** Eligibility's "closer than
   v1" is strict; "between 75 and 85" includes both ends; "not above 85" means at most 85%; "not
   lower" lets a tie pass; "at least +1.0" means a skill of at least 0.010; "at most 3 points
   below" means at least v1 minus 0.03.
7. **Pooled skill.** Within a set, the ratio of mean errors over scored origins; then the mean of
   the three sets.
8. **Condition (d).** Counts are added across the three sets, then one rate each. "Caught" counts
   dips where an alert was on in the 30 days before; precision is correct alerts over all alerts.
   Both use the probability-only alert rule (no median test).
9. **A stop condition counts as "no qualifying threshold"**, so the winner uses 0.35.
10. **How the threshold is chosen.** On all 20 personas of the 12-month development set, every
    origin, at the frozen w. Leave-one-persona-out results are reported only.
11. **Ties.** An exact tie in w (cross-fit or freeze) goes to the smaller w.
12. **v1 reproduce check on the dry run** uses origins, day-30 coverage and average coverage: 726 /
    717 / 7,135; 49.0 / 58.7 / 75.3; 58.9 / 63.1 / 57.0.
13. **Budgets.** Adoption covers the 30-day forecast, and budgets use their horizon: the app
    builds walk windows at the forecast's own horizon, so budgets (up to 31 days ahead) use
    31-day windows, while all scores use 30-day windows.
14. **The 22 diagnostic settings** are recorded in one "diagnostic, not counted" ledger line
    before scoring, so the ledger matches the disclosure.

## 9. Known risks

- **Condition (c) is the tightest.** On development data, with w fixed, the CRPS skill against v1
  on the 12-month and 24-month sets is +1.3 to +1.6 points at w = 0.1, and about +3 at w = 0.3 to
  0.4. The bar is +1.0 on every fresh set, and each fresh synthetic set has only 10 personas (400
  origins), so a smaller margin or a few unlucky personas can put a set under it.
