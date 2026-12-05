# Polish audit, 2026-11-28

An audit of the app as it is (forecaster v3), before any polishing. Nothing was changed. All examples use the synthetic demo personas (synthetic-A and synthetic-C); the merchant names in them come from that made-up data.

**How I did it.**
- **Browser.** I opened all 12 pages in a headless Chromium browser, loading each page and then reloading it, at 1280×900 (desktop) and 390×844 (phone). I did this on a local demo (a fresh demo database, demo mode on) and on the hosted demo (https://lookahead.streamlit.app, already on v3). On each page I recorded error boxes, console errors, sideways overflow, tap targets under 32 px, chart titles and axis labels, and the timings. I also took phone screenshots of the wide tables and walked the Forecast page with the Tab key.
- **Edge cases.** I ran all 12 pages with Streamlit's AppTest on four made-up databases: empty, 3 days of history, 21 days of history, and an account with no recurring payments.
- **Ask.** I asked the questions below end to end on synthetic-A and synthetic-C.
- **Numbers across pages.** I compared them in code on synthetic-A and synthetic-C.
- Synthetic data only.

**Severity:** broken (does not work), wrong (shows something untrue), confusing, slow, cosmetic.
**Effort:** S (under 1 hour), M (1 to 3 hours), L (over 3 hours).

## Ranked list

| # | Severity | Page | What happens | Suggested fix | Effort |
|---|---|---|---|---|---|
| 1 | wrong | Home | "Needs a look" reads only alerts already *recorded*, and they are recorded only when the Forecast page opens. On a fresh visit (and after an import, until Forecast is opened), Home says "Nothing needs a look: no alert is open". Yet its own Safe to spend card says "No safe amount: a dip below your $200 buffer is likely" (synthetic-C), and Forecast shows a 95% possible shortfall (synthetic-C). This was a known open note ("Home's shortfall line can be stale"), and it shows on every first visit to the demo. | Run the alert rule on Home from the forecast Home already builds for Safe to spend (or record the run there), so Home and Forecast always agree. | M |
| 2 | broken | Transactions (phone) | At 390 px the table is 571 px wide inside a clipped card, so the Amount and Balance columns are cut off and cannot be scrolled to. The page itself does not scroll sideways, so they are simply hidden. Recurring's evidence table (480 px) and two Model report tables have the same problem. | Let wide tables scroll sideways inside their card, or give phones their own layout (date and amount on one line, merchant under it). | M |
| 3 | wrong | Ask | "How much did I spend at Metro last month?" on synthetic-A, which has no Metro merchant, silently answers "You spent $66.05 (in Transport, last month)" (synthetic-A). "metro" matches the Transport category alias (the subway). The answer does name the category, but the question named a merchant. | When a question names a merchant ("at X") that is not in the data, ask back or refuse ("No merchant called Metro in your data") instead of falling back to a category alias. Add the case to the Ask tests. | S |
| 4 | wrong | Ask | French "Combien j'ai dépensé ces 3 derniers mois ?" is refused ("I can't answer that yet"). "… dans les 3 derniers mois ?" builds a plan with "3 derniers" as a merchant name. The English "last 3 months" works. | Add "ces/les N derniers mois" (and jours/semaines) to the period words, and never read a number + period phrase as a merchant. | S |
| 5 | wrong | Scenario vs Forecast | The Scenario calculator's daily spend is $46.64 (synthetic-C: $4,197.60 over 90 days), against the Forecast's everyday spending of $23.42 (synthetic-C). The calculator leaves out only *confirmed* recurring payments, so detected but unconfirmed series count as daily spending: a $820/month e-Transfer (synthetic-C), a phone bill and a streaming subscription. The page also says "No confirmed recurring payments yet: confirm them on the Recurring page", but not that they are inside the daily spend. | Leave detected series (not just confirmed ones) out of the calculator's daily spend and list them as recurring lines, the way the forecast does. At least say plainly that unconfirmed series are inside the daily spend. | M |
| 6 | confusing | Label review (demo, and any new user) | Demo visitors see a developer instruction: "Freeze the evaluation splits once … `python -m lookahead.labels freeze-splits --db <a server temp path>`". | Hide Label review in demo mode (it is an evaluation tool), or explain it in plain words with a button. Never show server paths. | S |
| 7 | confusing | Transactions, To check, Budgets, Ask, Time machine (own data) | With no categories, these pages show command lines (`python -m lookahead.categorize --db …`, `python -m lookahead.timemachine_snapshots`). Ask says "run the categorizer (Transactions page)", but the Transactions page has no button for it. An empty database says only "This database has no transactions yet", with no pointer to how to import. | One plain "Get started" panel: what to import and how, plus a "Categorize now" button where categories are missing. | M |
| 8 | wrong | Model report | It says "10 held out for one final test that has not been run"; that test ran once on 2026-11-20. The page also shows demo visitors local commands ("Run `python -m eval.backtest_real` locally", "`python -m eval.calibrate apply`"). | Update the held-out sentence and link the result. Hide the run-locally lines in demo mode. | S |
| 9 | wrong | Time machine | The alert tag says "rule chosen 2026-11-19", but the saved steps were rebuilt with v3 (threshold 40%, chosen 2026-11-28). The snapshots' saved settings also do not record the threshold, so a change to the threshold alone would not be caught. | Read the tag from `alerts`, as the Model report now does, and add the threshold to the snapshots' saved settings. | S |
| 10 | wrong | Forecast, Ask | "…dips below your $200 buffer around Oct 31" (synthetic-C) and "Your lowest balance up to Oct 31 is … on Oct 31" (synthetic-C), when the lowest day is simply the last forecast day because the balance is still falling. "Around Oct 31" reads as a dip that recovers. | When the low is on the last day, say "and still falling on Oct 31, the end of the forecast". | S |
| 11 | confusing | Forecast | The page opens with a "New planned item" button above the warning. Every card leans on "middle future", "80% of futures", "irregular deposits" and "weekday average". The "Big one-time events" section is open by default, with a long paragraph ("85 to 115 percent … numbered pass-through"). "Planned items (money in or out that I enter)" says "I" where the rest of the page says "you". | Put the warning first and the planned-item button inside Planned items. Add one short glossary line ("middle future: the typical outcome of 500 simulated months"). Close Big one-time events by default and cut its text to two sentences. Write "you enter". | M |
| 12 | confusing | Ask | The intro says "Ask about … a what-if", but the offline parser refuses every what-if ("What happens if I buy a laptop for $900 next week?", a test question asked on synthetic-A, gets no plan), and none of the examples is a what-if. "A >99% chance your balance goes below…" (synthetic-A) reads oddly. | Drop "a what-if" from the intro (Ask is offline-only), or point what-ifs to the Forecast page. Write ">99%" as "almost certain (498 of 500 futures)". | S |
| 13 | confusing | Safe to spend (Home, Forecast, Budgets) | Under v3, "No safe amount" appears more often: at 105 of 800 development origins, against 83 under v1. At 15 of those 105 the balance in fact stayed above the buffer, against 2 of 83 under v1. On the demo, synthetic-A and synthetic-C both show "No safe amount", so the headline card is mostly a refusal. | Keep the rule, which holds up near the edge (89%, 31 of 35 origins). When there is no safe amount, show what would help instead (the shortfall day and how much is missing), so the card still says something useful. | M |
| 14 | confusing | Scenario | The page is titled "What if", the same as the Forecast page's simulated "What if…" box, but it is a different model: a plain calculator to a chosen end date. "How we got here (my scenario)" says "my". It says the balance drops "below your buffer on Oct 26" (synthetic-C), while Forecast says around Oct 31 for the same account. | Call it "Plan calculator" (or similar) and say in one line how it differs from the forecast. Write "your scenario". | S |
| 15 | slow | Hosted demo (all pages) | The app's first load takes about 7 s. Each page takes 3.3 to 5.1 s on the hosted demo (Forecast is slowest at 5.0 to 5.1 s), against about 1 to 1.5 s locally. Safe to spend now runs 3 simulations per check instead of 2, and both Home and Forecast run it. | Cache Safe to spend per data version (Home already uses `cached_safe_to_spend`; Forecast and Budgets could too), and time it. Consider a lighter Home. | M |
| 16 | cosmetic | Phone, every page | The demo banner stays pinned and takes four lines, about 20% of a 390×844 screen, on every page. | One short line on phones ("Demo · made-up data"); the full text on Home only. | S |
| 17 | wrong | Transactions (demo) | A merchant shows as "Caf? Quorvel" (synthetic-C): an accent lost in the synthetic export. "Last import Nov 28, 2026" uses the real clock, while the demo's "today" is Oct 2, 2026. | Fix the generator's encoding (é), and show the demo's own import date. | S |
| 18 | confusing | Transactions | Refunded pairs, for example a ride for −$19.97 and its refund of +$19.97 (synthetic-C), show "—" as the category with no explanation. "Balances check out" appears twice (as a tag and as a sentence), and "reconciliation OK (70 anchors checked)" is jargon. | Label them "refunded pair". Keep one "Balances check out" line, without "anchors". | S |
| 19 | confusing | Recurring | "Add one I pay" appears twice. The main series is named "e-Transfers of one amount" ($820 a month, synthetic-C). Categories show as "Transfers (estimate)". | One add button. Name e-Transfer series by pattern ("Monthly e-Transfer, $820" for synthetic-C). Put "(estimate)" in a tooltip. | S |
| 20 | confusing | To check (own data) | The Smarter categories question appears on the first visit, before anything else. It names the model (the app's opt-in Claude Haiku 4.5 feature) and what is sent, but not what you gain (86.3% against 75.8% on new merchants, n = 600). Without a key it shows an .env instruction. | Lead with the benefit in one line, then say what is sent. Move the key instruction behind a "How to turn on" link. | S |
| 21 | wrong | Budgets | In a 31-day month seen from its 1st, the budgets build 31-day walk windows, so their "as things are now" can differ from the Forecast page's lowest balance. In 30-day months the two agree: in October, −$72.98 (synthetic-A) and −$237.64 (synthetic-C) on both pages. An account with exactly 20 thirty-day windows has walk futures on Forecast but none in that budget month. In walk futures, category spending comes from the drawn weeks while the balance is the walk path. | Already disclosed in DECISIONS. Optionally, show "as things are now" from the Forecast page's own 30-day forecast. | M |
| 22 | confusing | Forecast, alerts | The alert card's tag "chosen on development data" and the line "Alerts follow the weekday average" are jargon. The alert threshold (40%) and the chance shown on the cards are never connected. | Next to the chance card: "We warn when more than 40 in 100 futures dip below your buffer". | S |
| 23 | cosmetic | Model report | Cards marked "Shelved: not used by the app" (calibration, the calibrated threshold curve) take about half the page. The categorizer card's text is internal ("Holdout protocol (step 7b), run 1, final… Test B, all is inflated"). | Fold the shelved cards into one closed "Experiments that did not ship" section. Rewrite the categorizer card in plain words. | M |
| 24 | cosmetic | All pages | Keyboard focus is visible (a green ring) on every control I tried. But Tab also stops on every heading's hidden "Link to heading" anchor, so reaching a page's first control takes many presses. Several tap targets are under 32 px: heading anchors (16×16), Scenario's checkboxes (13×13), "Show what really happened next" (13×13), and the Transactions "Open" button (32×22). | Turn off heading anchors (`anchor=False`). Make the checkbox hit areas bigger. | S |
| 25 | cosmetic | Charts | The Forecast and Time machine charts have no axis titles, so the money axis is unlabelled. The Transactions balance chart has neither a title nor axis titles. Scenario's chart has both. | Add "Balance ($)" to the money axis and a short title. | S |
| 26 | cosmetic | Console | Two 404s on every page load: Streamlit's own health probes on deep links. These are known, and the smoke test ignores them. | None needed; note only. | — |

## Known open items folded in

- **Ask parser faults:**
  - "at Metro": #3.
  - "ces 3 derniers mois": #4.
  - "How much can I spend a day without dipping below my buffer?" now parses to Safe to spend and answers correctly on both demo personas. Not reproduced.
- **Safe to spend withholding more often under v3:** #13.
- **Time Machine not recording the alert threshold:** #9.
- **Smarter categories first-run screen:** #20.
- **Open review notes:**
  - Budgets and walk windows: #21.
  - Safe to spend runs 3 simulations: #15.
  - The fresh set's `SPENT` constant is unused, and "spent" is enforced only by the docstring. Wording only.
  - The `planned|` prefix is written in two places. A code tidy, S.
  - The three fresh-ledger lines share one time. Historical; leave as is.
  - The owner's 4-button toolbar is unchecked by the smoke test, and so are widths under 390 px on Cloud.
  - Home says "Confirmed recurring: None found yet". An open decision.
  - "100% chance" for 499 of 500 futures is now ">99%" (#12).
  - Sharing a link shares the visit copy. Documented.

## Weak or duplicated features (candidates; nothing removed)

- **Two what-if tools.** The Forecast's simulated "What if…" box and the Scenario calculator answer similar questions with different models and different numbers (#5, #14). Candidate: keep both, rename Scenario as a plan calculator, and link each to the other.
- **Safe to spend appears three times** (Home, Forecast, Budgets) with the same text. Candidate: the full card on Home only, and a one-line summary with a link elsewhere.
- **Label review** is an evaluation tool, not a user feature. Candidate: hide it in demo mode and move it under How it works.
- **Model report's shelved cards** (#23). Candidate: one closed section.
- **Since last time** shows "Nothing to compare yet" on every demo visit, because the demo has no second import. Candidate: hide it in demo mode, or seed a "Got it" mark one week back.

## Speed (seconds: page load / reload)

| | Local demo, desktop | Local, phone | Hosted, desktop | Hosted, phone |
|---|---|---|---|---|
| App first load | 2.3 | 1.5 | 7.2 | 7.1 |
| Home | 1.3 / 1.3 | 1.3 / 1.3 | 4.5 / 4.6 | 4.5 / 4.7 |
| Forecast | 1.5 / 1.2 | 1.5 / 1.1 | 5.1 / 3.8 | 5.0 / 4.0 |
| Budgets | 1.1 / 1.1 | 1.1 / 1.1 | 4.1 / 3.8 | 3.8 / 3.9 |
| Other pages | 1.0 to 1.4 | 1.0 to 1.4 | 3.3 to 4.2 | 3.2 to 4.3 |

No page showed an error box or a Python exception, at either width, locally or hosted. All 48 edge-case runs (12 pages × 4 databases) finished without an exception.

## Corrections and status after polish batch 1

- **#2 was wrong in this audit.** The wide tables do scroll sideways inside their card on a phone (Transactions: 571 px of table in a 306 px window). A phone just shows no scrollbar, so nothing hints that Amount and Balance are there. Severity: confusing, not broken. How to fix it is a layout choice, still open.
- **#17, first half, is not a bug.** "Caf? Quorvel" is deliberate: the generator writes pure ASCII and turns accents into "?", as the bank's own export files do. The second half (the demo's "last import" date) is fixed.
- **Fixed in batch 1:** #1, #3, #4, #5, #8, #9, #10 and #17 (the import date).
  - #5 now leaves out the same recurring-payment rows as the forecast. The two daily spends still differ by their window (90 days against 8 weeks by weekday): synthetic-C now shows $26.46 against $23.42, where it was $46.64.
  - #8 also rewords two Model report lines in general terms.
- **#21** stays as disclosed. Its optional change is an open choice.
- **#3 changed in polish batch 1c (2026-12-05).** "at Metro" on an account with no Metro merchant no longer says "not found": it answers for Transport with the note "No merchant called metro; showing Transport instead.", as "at metro" does. Letter case no longer changes the path (DECISIONS, 2026-12-05).
