"""Model report: how well the categorizer and the forecast did in the backtests, with n.

Synthetic results come from saved files in docs/results (made by `python -m eval.report_data`).
Real results are read from data/private/backtest/keeps-coming-with-own (the current default
forecaster) at runtime when they exist; nothing real is
written anywhere. The held-out test ran once on 2026-11-20 (forecaster v1); its results are in the
README and docs/results/held_out_2026-11-20.md. In demo mode nothing real is looked for, so the
real columns and the run-locally lines are not shown (polish audit item 8).
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2])
)  # make `lookahead`, `app` and `eval` importable

import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from app.theme import (  # noqa: E402
    COLORS,
    apply,
    bar_slot,
    footer,
    no_settings,
    show_table,
    tag_html,
    top_bar,
)
from eval.report_data import (  # noqa: E402
    ALERT_LABELS,
    CATEGORIZER,
    FORECAST_LABELS,
    HISTORY_ORDER,
    SYNTHETIC_OUT,
    alert_values,
    breakdown_rows,
    forecast_values,
    load_json,
    real_summary,
    reliability_values,
)
from lookahead.alerts import PROBABILITY_THRESHOLD, THRESHOLD_CHOSEN  # noqa: E402
from lookahead.demo_mode import is_demo  # noqa: E402
from lookahead.ui import DISCLAIMER  # noqa: E402

apply("Model report")
no_settings()  # the gear still opens: it says there is nothing to set here
bar = bar_slot()  # the green bar, filled once the data date is known (demo: banner now)
top_bar(bar, "Model report", None, "Results", until="Saved test results")

ROOT = Path(__file__).resolve().parents[2]
synthetic = load_json(ROOT / SYNTHETIC_OUT)
categorizer = load_json(ROOT / CATEGORIZER)
try:
    real = real_summary()
    real_problem = None
except ValueError as problem:  # an older saved format, for example
    real, real_problem = None, str(problem)

RUN_LOCALLY = "run locally"
HELD_OUT_NOTE = (
    "Held-out results (the one final test of v1, 2026-11-20) are in the README and "
    "docs/results/held_out_2026-11-20.md; they are not repeated here."
)

st.markdown(
    "<h1>Model report</h1>"
    '<p class="la-sub">How the categorizer and the forecast did when tested on data they had not '
    "seen.</p>"
    '<p class="la-note">Every number has its n. Synthetic and real results are never mixed. '
    "Synthetic numbers come from made-up personas: 20 for development, 10 held out for one final "
    "test, run once on 2026-11-20 (results in the README)."
    + ("" if is_demo() else " Real numbers are one person's account (a case study) and are "
       "read from this computer only when they exist.")
    + "</p>",
    unsafe_allow_html=True,
)


def table(rows: list[str], columns: dict[str, list[str]]) -> pd.DataFrame:
    return pd.DataFrame({"": rows, **columns})


# --- How it is tested ---
with st.container(border=True, key="card-how"):
    st.markdown(
        "<h2>How it is tested</h2>"
        "<p>The forecast is replayed every Monday of a persona's year (40 dates each): it may use "
        "only the rows posted by that date, and is then compared with the 30 days that really "
        "followed. That rule (only what was known at the time) is checked by tests that rewrite "
        "the future and expect the same forecast. Settings are chosen on the 20 development "
        "personas only; the 10 held-out personas are kept for a single final test.</p>",
        unsafe_allow_html=True,
    )

# --- Categorizer ---
with st.container(border=True, key="card-categorizer"):
    st.markdown("<h2>Categorizer</h2>", unsafe_allow_html=True)
    if categorizer:
        frame = pd.DataFrame([
            {"Test set": r["set"], "Rows": r["rows"], "Merchants": r["groups"],
             "Accuracy": f"{r['hybrid_accuracy']:.1%}", "Macro-F1": f"{r['hybrid_macro_f1']:.1%}",
             "With LLM fallback": f"{r['llm_accuracy']:.1%} / {r['llm_macro_f1']:.1%}"}
            for r in categorizer["rows"]
        ])  # fmt: skip
        show_table(frame, whole=True, hint=True)
        st.markdown(
            f'<p class="la-note">{categorizer["source"]} Trained on {categorizer["trained_on"]}. '
            + " ".join(categorizer["notes"])
            + "</p>",
            unsafe_allow_html=True,
        )
    else:
        st.caption("No categorizer results file.")

# --- Forecast ---
REFRESH = ("Real: run locally; these scripts score forecaster v1, and the saved results may be "
           "from an older version.")  # fmt: skip
real_note = (
    f"Could not read the real results: {real_problem}" if real_problem
    else "Real: no results on this computer. Run <code>python -m eval.backtest_real</code> locally."
    if real is None else
    f"Real: {real['source']['origins']} origins, {real['source']['accounts']} account(s), "
    f"{real['source']['futures']} futures, read from data/private at runtime."
) + " " + REFRESH  # fmt: skip


def column(summary: dict | None, key: str, values) -> list[str]:  # type: ignore[no-untyped-def,type-arg]
    if summary is None:
        return [RUN_LOCALLY] * len(values(None))
    return values(summary[key])


SHELVED = tag_html("shelved: not used by the app", "neutral")


with st.container(border=True, key="card-forecast"):
    st.markdown(
        '<div style="display: flex; flex-wrap: wrap; align-items: center; gap: 12px">'
        f"<h2>Forecast, 30 days ahead</h2>{tag_html('development results', 'neutral')}</div>"
        '<p class="la-note">These are forecaster v1\'s results. The app now uses v3 (fees on '
        "their real dates, plus 40% of the futures from the account's own past balance changes), "
        "adopted on 2026-11-28 on a fresh test set; its results are in the README.</p>"
        '<p class="la-note">Origins not already below the buffer. Middle future = the median of '
        "500 simulated futures; the band is its 10th to 90th percentile, so it should cover the "
        "real balance 80% of the time.</p>",
        unsafe_allow_html=True,
    )
    if synthetic is None:
        st.caption("No synthetic results file: run `python -m eval.report_data`.")
    else:
        columns = {"Synthetic, development": forecast_values(synthetic["ordinary"])}
        if not is_demo():
            columns["Real"] = column(real and real["own_buffer"], "ordinary", forecast_values)
            columns["Real, buffer $0"] = column(real and real["zero_buffer"], "ordinary",
                                                forecast_values)  # fmt: skip
        show_table(table(list(FORECAST_LABELS), columns), whole=True, hint=True)
        st.markdown(f'<p class="la-note">{HELD_OUT_NOTE}</p>', unsafe_allow_html=True)
        if not is_demo():
            st.markdown(f'<p class="la-note">{real_note}</p>'.replace("$", "&#36;"),
                        unsafe_allow_html=True)  # fmt: skip

# --- Alerts ---
with st.container(border=True, key="card-alerts"):
    st.markdown(
        '<div style="display: flex; flex-wrap: wrap; align-items: center; gap: 12px">'
        f"<h2>Shortfall alerts</h2>{tag_html(f'rule chosen {THRESHOLD_CHOSEN}', 'neutral')}</div>"
        f'<p class="la-note">The rule the app uses today: alert when more than '
        f"{PROBABILITY_THRESHOLD:.0%} of futures dip below the buffer, or the middle future's "
        "lowest balance does (v3's threshold; v1's was 35%, and the results below are v1's at "
        "35%). A dip counts as caught if an alert opened in the 30 days before it.</p>",
        unsafe_allow_html=True,
    )
    if synthetic is not None:
        alert_columns = {"Synthetic, development": alert_values(synthetic["alerts"])}
        if not is_demo():
            alert_columns["Real"] = column(real and real["own_buffer"], "alerts", alert_values)
            alert_columns["Real, buffer $0"] = column(real and real["zero_buffer"], "alerts",
                                                      alert_values)  # fmt: skip
        show_table(table(list(ALERT_LABELS), alert_columns), whole=True, hint=True)

# --- Reliability ---
with st.container(border=True, key="card-reliability"):
    st.markdown(
        '<div style="display: flex; flex-wrap: wrap; align-items: center; gap: 12px">'
        f"<h2>Is the shortfall chance honest?</h2>{SHELVED}</div>"
        '<p class="la-note">Origins grouped by the chance the forecast gave. If the chance is '
        "honest, what happened matches what was said.</p>",
        unsafe_allow_html=True,
    )
    if synthetic is not None:
        bins = ["0-20%", "20-40%", "40-60%", "60-80%", "80-100%"]
        bin_columns = {
            "Synthetic, development": reliability_values(synthetic["ordinary"]),
            "Synthetic, calibrated (shelved)": reliability_values(
                synthetic["calibrated"]["ordinary"]
            ),
        }
        if not is_demo():
            bin_columns["Real"] = column(real and real["own_buffer"], "ordinary",
                                         reliability_values)  # fmt: skip
        show_table(table(bins, bin_columns), whole=True, hint=True)
        st.markdown(
            '<p class="la-note">Calibrated: futures widened by a multiplier per day ahead and the '
            f"chance mapped ({synthetic['calibrated']['variant']}), fitted on 19 personas and "
            "scored on the 20th, in turn. Shelved: it made the bands too wide to be useful, so the "
            "app does not use it.</p>",
            unsafe_allow_html=True,
        )

# --- Threshold curve ---
with st.container(border=True, key="card-threshold"):
    st.markdown(
        '<div style="display: flex; flex-wrap: wrap; align-items: center; gap: 12px">'
        f"<h2>Alert threshold on the calibrated chance</h2>{SHELVED}</div>"
        '<p class="la-note">Synthetic development personas, calibrated chances (each persona '
        "scored with a calibration fitted without it). The aim: the most dips caught with at "
        "least 70% of alerts right and at most 0.1 false alerts per 30 days.</p>",
        unsafe_allow_html=True,
    )
    if synthetic is not None:
        pts = synthetic["threshold_curve"]
        figure = go.Figure()
        xs = [p["threshold"] * 100 for p in pts]
        figure.add_scatter(
            x=xs,
            y=[(p["recall"] or 0) * 100 for p in pts],
            name="Caught (recall)",
            mode="lines+markers",
            line={"color": COLORS.green, "width": 3},
        )
        figure.add_scatter(x=xs, y=[(p["precision"] or 0) * 100 for p in pts],
                           name="Alerts that were right (precision)", mode="lines+markers",
                           line={"color": COLORS.blue, "width": 2, "dash": "dash"})  # fmt: skip
        figure.add_hline(y=70, line={"color": COLORS.amber_line, "dash": "dot", "width": 1.4})
        figure.update_layout(height=300, xaxis_title="threshold (%)", yaxis_title="",
                             yaxis_range=[0, 105], margin={"t": 10})  # fmt: skip
        figure.update_yaxes(tickprefix="", ticksuffix="%", tickformat="d")  # not dollars
        figure.update_traces(hovertemplate="%{y:.0f}% at %{x:.0f}%<extra>%{fullData.name}</extra>")
        st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})
        frame = pd.DataFrame([
            {"Threshold": f"{p['threshold']:.0%}",
             "Caught": f"{p['caught']} of {p['shortfall_episodes']}",
             "Right": f"{p['alert_episodes'] - p['false_alerts']} of {p['alert_episodes']}",
             "False per 30 days": f"{p['false_per_30_days']:.3f}",
             "Lead time (days)": "-" if not p["lead_times"] else
             f"{sum(p['lead_times']) / len(p['lead_times']):.1f}"}
            for p in pts
        ])  # fmt: skip
        show_table(frame, hint=True)
        chosen = synthetic["threshold_chosen"]
        st.markdown(
            '<p class="la-note">'
            + (f"The aim is met best at {chosen:.0%}. " if chosen is not None else
               "No threshold meets the aim. ")
            + "Caught goes up with the threshold because at low thresholds one alert stays on "
            "across several dips, and a dip only counts if an alert opened before it. The app "
            "rests this curve on the shelved calibration; v1's threshold (35%) was chosen on "
            "raw chances on 2026-11-19."
            + ("" if is_demo() else " Real: run <code>python -m eval.calibrate apply</code> "
               "locally.")
            + "</p>",
            unsafe_allow_html=True,
        )  # fmt: skip

# --- Breakdowns ---
COLUMNS = ["Group", "Origins (personas)", "30-day error", "Band coverage", "Lowest-balance bias",
           "Brier"]  # fmt: skip
with st.container(border=True, key="card-breakdowns"):
    st.markdown("<h2>By kind of persona and by length of history</h2>", unsafe_allow_html=True)
    if synthetic is not None:
        st.markdown("<h3>Synthetic, by archetype</h3>", unsafe_allow_html=True)
        show_table(pd.DataFrame(breakdown_rows(synthetic["by_archetype"]), columns=COLUMNS),
                   whole=True, hint=True)  # fmt: skip
        st.markdown(
            '<p class="la-note">IFAM and ITIGHT are international students with tuition and '
            "family money; DHOME and DRENT domestic students; SAL and SEM salaried; TIGHT a tight "
            "budget; FREE a freelancer.</p>",
            unsafe_allow_html=True,
        )
        st.markdown("<h3>Synthetic, by history before the date</h3>", unsafe_allow_html=True)
        show_table(pd.DataFrame(breakdown_rows(synthetic["by_history"], HISTORY_ORDER),
                                columns=COLUMNS), whole=True, hint=True)  # fmt: skip
    if not is_demo():  # nothing real on the demo
        st.markdown("<h3>Real, by history before the date</h3>", unsafe_allow_html=True)
        if real is not None:
            show_table(pd.DataFrame(breakdown_rows(real["own_buffer"]["by_history"],
                                                   HISTORY_ORDER), columns=COLUMNS),
                       whole=True, hint=True)  # fmt: skip
        else:
            st.caption(f"{RUN_LOCALLY}: python -m eval.backtest_real")

# --- Known limitations ---
with st.container(border=True, key="card-limits"):
    st.markdown(
        "<h2>Known limitations</h2><ul>"
        "<li>The forecast does not expect tuition or other big one-time payments, and does not "
        "expect big deposits either. For students with tuition and family money the 30-day error "
        "is in the thousands of dollars.</li>"
        "<li>The forecast can be too optimistic on one kind of account and too pessimistic on "
        "another (predicting dips that do not happen): a fix that helps one can hurt the "
        "other.</li>"
        "<li>The 80% band of v1 covered the actual balance well under 80% of the time: "
        "57.0-63.1% over 30 days on the development sets (726, 717 and 7,135 origins). v3 "
        "covers 75.9-82.2% over 30 days on the fresh test set (348, 336 and 6,963 origins), "
        "but on day 30 still only 64.1% and 67.9% on its synthetic sets (348 and 336 "
        "origins).</li>"
        "<li>v1's alert threshold (35%) was chosen on development personas. The study uses 52 "
        "shortfall episodes from 8 "
        "personas; that is a small n.</li>"
        "<li>Origins within a persona overlap (30 days ahead, every 7 days), so the number of "
        "independent cases is smaller than the number of origins.</li>"
        "<li>Synthetic personas were made by me, with rules I also wrote the forecaster for. "
        "Real results are one person's account.</li>"
        "<li>The numbers on this page are development results. The held-out test ran once "
        "(2026-11-20); v3's fresh-set results are in the README.</li></ul>",
        unsafe_allow_html=True,
    )

footer(DISCLAIMER)
