"""Forecaster v3, development stage only (pre-registration
docs/specs/2026-11-28-forecaster-v3-preregistration.md, commit 592f324).

    python -m eval.v3_dev status                 # one line: saved development futures per set
    python -m eval.v3_dev score                  # F+d and F+a+d, cross-fitted; ledger first
    python -m eval.v3_dev freeze                 # the winner's final w, all development data
    python -m eval.v3_dev threshold              # the winner's alert threshold, re-picked

v3's two variants are F and F+a with a share w of the futures replaced from day 1 by random-walk
paths, whenever the random-walk baseline exists (no 365-day rule). They are built from the
futures `eval.v2_dev simulate` saved: its F and F+a futures are the forecaster's with those
options, and its saved walk windows are `eval.baselines.random_walk_paths` at every origin (the
365-day rule was applied only later, when v2's d was scored). `mix_walk` is the forecaster's
own function (lookahead/forecast/v2.py), so a mixed future here is the future the app draws
with `walk_any_history` on. Nothing is simulated again.

`score` cross-fits w: each set is split into 5 groups by unit (sorted ids, every fifth); for
each group w is chosen on the other four groups of all three sets (each set weighted equally)
and the variant is scored on the group. Every number goes to the ledger before any is printed.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from eval import v2_dev
from eval.metrics import alert_metrics
from eval.thresholds_raw import choose, curve, leave_one_out, stop_conditions
from lookahead.forecast.v2 import mix_walk

LEDGER = Path("docs/results/v3_dev_ledger.jsonl")
FROZEN = Path("lookahead/forecast/v3_frozen.json")
REPORT = Path("docs/results/v3_dev_2026-11-28.md")
PREREG = "592f324"
VARIANTS = ("F+d", "F+a+d")
BASE = {"F+d": "F", "F+a+d": "Fa"}
PARTS = {"F+d": 2, "F+a+d": 3}
SHARES = (0.1, 0.2, 0.3, 0.4, 0.5)
COUNTED = 7  # v2's five and v3's two (pre-registration, section 2)
TIE = 0.001  # 0.1 percentage point of pooled skill
OLD_THRESHOLD = 0.35
# v1's average coverage at 2026-11-19 (docs/results/v2_dev_ledger.jsonl, v1 reference), checked
# with v2_dev.V1_EXPECTED's origins and day-30 coverage before anything is scored.
V1_AVERAGE = {"12": 0.589, "long": 0.631, "berka": 0.570}


def futures_of(o: dict, variant: str, w: float) -> np.ndarray:
    """The variant's 500 futures at one origin: the saved F or F+a futures with the first
    round(w x 500) replaced by walk paths, drawn from every saved baseline window."""
    windows = [tuple(int(x) for x in row) for row in o["walk"]]
    paths = mix_walk(o["raw"][BASE[variant]].tolist(), windows, w, 0)
    return np.asarray(paths, dtype=np.int64)


def records(rows: list[dict], variant: str, w: float) -> list[dict]:
    return [v2_dev.record_of(o, futures_of(o, variant, w)) for o in rows]


def pooled_skill(sets: dict[str, list[dict]], variant: str, w: float) -> float:
    """Mean over the sets (each weighted equally) of CRPS skill against v1, records paired by
    unit and origin."""
    vals = [v2_dev.crps_skill_vs_v1(records(rows, variant, w), v2_dev.v1_records(rows))
            for rows in sets.values() if rows]  # fmt: skip
    return float(np.mean(vals))


def choose_w(sets: dict[str, list[dict]], variant: str) -> float:
    """The share with the highest pooled skill against v1 on `sets` (scored origins only); an
    exact tie goes to the smaller share."""
    fit_rows = {s: [o for o in rows if v2_dev.scored(o)] for s, rows in sets.items()}
    skills = {w: pooled_skill(fit_rows, variant, w) for w in SHARES}
    return max(SHARES, key=lambda w: (skills[w], -w))


def cross_fitted(all_sets: dict[str, list[dict]], variant: str) -> tuple[dict, list]:
    """Each set's records of the variant, every origin scored with w chosen without its group;
    and the five folds' chosen w."""
    groups = {s: v2_dev.group_of(s) for s in all_sets}
    out: dict[str, list[dict]] = {s: [] for s in all_sets}
    fitted = []
    for g in range(v2_dev.FOLDS):
        train = {s: [o for o in rows if groups[s][o["unit"]] != g] for s, rows in all_sets.items()}
        w = choose_w(train, variant)
        fitted.append({"fold": g, "w": w})
        for s, rows in all_sets.items():
            out[s] += records([o for o in rows if groups[s][o["unit"]] == g], variant, w)
    return out, fitted


def eligible(per_set: dict[str, dict], v1: dict[str, dict]) -> bool:
    """On every set: average coverage closer to 80 percent than v1's and not above 85 percent,
    and CRPS skill against v1 above 0 (pre-registration, section 3)."""
    return all(
        abs(m["coverage_all"] - 0.8) < abs(v1[s]["coverage_all"] - 0.8)
        and m["coverage_all"] <= 0.85
        and m["skill_vs_v1"] > 0
        for s, m in per_set.items()
    )


def winner_of(ok: list[str], pooled: dict[str, float]) -> str | None:
    """The higher pooled skill against v1; within 0.1 percentage point, fewer parts (F+d)."""
    if not ok:
        return None
    best = max(pooled[v] for v in ok)
    close = [v for v in ok if best - pooled[v] <= TIE]
    return min(close, key=lambda v: (PARTS[v], -pooled[v]))


def _ledger_write(entry: dict) -> None:
    """Every v3 ledger line carries the pre-registration and the counted variants."""
    entry = {**entry, "prereg": PREREG, "counted_variants": COUNTED}
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def _entries() -> list[dict]:
    if not LEDGER.exists():
        return []
    return [json.loads(x) for x in LEDGER.read_text(encoding="utf-8").splitlines() if x]


def _scored_before() -> bool:
    return any(e.get("stage") == "development, cross-fitted" and e.get("prereg") == PREREG
               for e in _entries())  # fmt: skip


def score() -> int:
    code = v2_dev._code()
    if _scored_before():
        print("the development stage is already scored in the ledger: no second run")
        return 1
    codes: set[str] = set()
    all_sets = {s: v2_dev.load_set(s, codes) for s in v2_dev.SETS}
    if len(codes) != 1:
        _ledger_write({"stage": "development, score refused", "code": code, "prereg": PREREG,
                       "reason": f"futures from {len(codes)} commits"})  # fmt: skip
        print(f"the saved futures come from {len(codes)} different commits: nothing scored")
        return 1
    v1 = {s: v2_dev.v1_records(rows) for s, rows in all_sets.items()}
    v1_numbers = {s: v2_dev.numbers(v1[s], v1[s]) for s in v2_dev.SETS}
    for s, (n, cov30) in v2_dev.V1_EXPECTED.items():
        m = v1_numbers[s]
        cov_all = V1_AVERAGE.get(s)
        if (m["n_origins"] != n or round(m["coverage30"], 3) != cov30
                or (cov_all is not None and round(m["coverage_all"], 3) != cov_all)):  # fmt: skip
            why = f"v1 does not reproduce on {s}"
            _ledger_write({"stage": "development, score refused", "code": code,
                           "prereg": PREREG, "reason": why})  # fmt: skip
            print(f"v1 does not reproduce 2026-11-19 on {s}: nothing scored")
            return 1
    results, entries = {}, []
    for variant in VARIANTS:
        recs, fitted = cross_fitted(all_sets, variant)
        per_set = {s: v2_dev.numbers(recs[s], v1[s]) for s in v2_dev.SETS}
        results[variant] = per_set
        entries.append({"stage": "development, cross-fitted", "variant": variant, "code": code,
                        "futures_code": next(iter(codes)), "prereg": PREREG,
                        "counted_variants": COUNTED, "per_set": per_set,
                        "eligible": eligible(per_set, v1_numbers), "folds": fitted})  # fmt: skip
    pooled = {v: float(np.mean([results[v][s]["skill_vs_v1"] for s in v2_dev.SETS]))
              for v in VARIANTS}  # fmt: skip
    ok = [v for v in VARIANTS if eligible(results[v], v1_numbers)]
    winner = winner_of(ok, pooled)
    for e in entries:  # every variant recorded before anything is shown
        e["pooled_skill_vs_v1"] = pooled[e["variant"]]
        e["winner"] = winner
        _ledger_write(e)
    _ledger_write({"stage": "development, v1 reference", "code": code, "prereg": PREREG,
                   "counted_variants": COUNTED, "per_set": v1_numbers})  # fmt: skip
    text = report(results, v1_numbers, pooled, ok, winner, code)
    REPORT.write_text(text, encoding="utf-8")
    print(text)
    return 0


def report(results: dict, v1: dict, pooled: dict, ok: list, winner: str | None, code: str) -> str:
    names = {"12": "12-month", "long": "24-month", "berka": "Berka"}
    lines = [
        f"# Forecaster v3, development stage, cross-fitted (code {code}, pre-registration "
        f"{PREREG})",
        "",
        "Coverage is the 80% band; skills are CRPS skill, mean of 30 days, in points, against v1 "
        "with records paired by unit and origin; n is the scored origins (units). w is "
        "cross-fitted: 5 groups per set, chosen on the other four groups of all three sets. "
        f"Counted forecaster variants so far: {COUNTED} (v2's five and these two).",
        "",
        "| variant | set | n (units) | average coverage | day-30 coverage | vs v1 | vs walk | "
        "vs stays |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for v, per_set in (("v1", v1), *((v, results[v]) for v in VARIANTS)):
        for s in v2_dev.SETS:
            m = per_set[s]
            lines.append(
                f"| {v} | {names[s]} | {m['n_origins']} ({m['n_units']}) | "
                f"{100 * m['coverage_all']:.1f}% | {100 * m['coverage30']:.1f}% | "
                f"{100 * m['skill_vs_v1']:+.1f} | {100 * m['skill_vs_walk']:+.1f} | "
                f"{100 * m['skill_vs_stays']:+.1f} |"
            )
    lines += [
        "",
        "Pooled CRPS skill against v1 (mean of the three sets): "
        + ", ".join(f"{v} {100 * pooled[v]:+.2f}" for v in VARIANTS),
        "",
        f"Eligible: {', '.join(ok) if ok else 'none'}. Winner: {winner or 'none (v1 stays)'}.",
    ]
    return "\n".join(lines) + "\n"


def freeze() -> int:
    """The winner's final w, chosen on all development data, written to FROZEN and the ledger."""
    if FROZEN.exists():
        print(f"{FROZEN} exists: the winner is already frozen; nothing done")
        return 1
    scored_entries = [e for e in _entries() if e.get("stage") == "development, cross-fitted"
                      and e.get("prereg") == PREREG]  # fmt: skip
    if not scored_entries:
        print("nothing scored yet: nothing to freeze")
        return 1
    winner = scored_entries[-1]["winner"]
    if winner is None:
        print("no winner: nothing to freeze")
        return 1
    code = v2_dev._code()
    codes: set[str] = set()
    all_sets = {s: v2_dev.load_set(s, codes) for s in v2_dev.SETS}
    if len(codes) != 1:
        _ledger_write({"stage": "development, freeze refused", "code": code,
                       "reason": f"futures from {len(codes)} commits"})  # fmt: skip
        print(f"the saved futures come from {len(codes)} different commits: nothing frozen")
        return 1
    w = choose_w(all_sets, winner)
    frozen = {"variant": winner, "prereg": PREREG, "code": code, "walk_share": w,
              "walk_any_history": True, "fee_dates": True,
              "own_rate": winner == "F+a+d"}  # fmt: skip
    _ledger_write({"stage": "development, frozen", **frozen})
    FROZEN.write_text(json.dumps(frozen, indent=1) + "\n", encoding="utf-8")
    print(f"frozen {winner}: w = {w}")
    return 0


def threshold() -> int:
    """The winner's alert threshold, re-picked by the 43cc156 procedure on the 12-month
    development set; no qualifying threshold (or a stop): 0.35, as v1 (pre-registration 4d)."""
    if not FROZEN.exists():
        print(f"{FROZEN} does not exist: freeze the winner first")
        return 1
    if any(e.get("stage") == "development, threshold re-picked" for e in _entries()):
        print("the threshold is already re-picked in the ledger: nothing done")
        return 1
    frozen = json.loads(FROZEN.read_text(encoding="utf-8"))
    ledger_frozen = [e for e in _entries() if e.get("stage") == "development, frozen"]
    if (
        frozen.get("prereg") != PREREG
        or not ledger_frozen
        or any(ledger_frozen[-1].get(k) != frozen.get(k) for k in ("variant", "walk_share"))
    ):
        print(f"{FROZEN} is not the frozen winner of this pre-registration's ledger: nothing done")
        return 1
    variant, w = frozen["variant"], frozen["walk_share"]
    code = v2_dev._code()
    codes: set[str] = set()
    sets = {which: v2_dev.load_set(which, codes) for which in v2_dev.SETS}
    if len(codes) != 1:
        _ledger_write({"stage": "development, threshold refused", "code": code,
                       "reason": f"futures from {len(codes)} commits"})  # fmt: skip
        print(f"the saved futures come from {len(codes)} different commits: nothing done")
        return 1
    rows = sets["12"]
    recs = records(rows, variant, w)
    for r in recs:
        r["dataset"] = "synthetic"
    points = curve(recs)
    loo, folds = leave_one_out(recs)
    stops = stop_conditions(points, folds)
    pick = None if stops else choose(points)
    t = OLD_THRESHOLD if pick is None else pick["threshold"]
    out = {"variant": variant, "walk_share": w, "threshold": t, "fallback": pick is None,
           "stop_conditions": stops,
           "leave_one_out": {"recall_on": loo["recall_on"], "precision": loo["precision"],
                             "caught_on": loo["caught_on"], "episodes": loo["shortfall_episodes"],
                             "false_per_30_days": loo["false_per_30_days"]},
           "fold_thresholds": sorted({v for v in folds.values() if v is not None})}  # fmt: skip
    per_set = {}
    for which in v2_dev.SETS:
        set_recs = recs if which == "12" else records(sets[which], variant, w)
        m = alert_metrics(set_recs, t, median_rule=False)
        per_set[which] = {"caught_on": m["caught_on"], "caught": m["caught"],
                          "episodes": m["shortfall_episodes"], "precision": m["precision"],
                          "alert_episodes": m["alert_episodes"],
                          "false_alerts": m["false_alerts"]}  # fmt: skip
    out["dev_at_threshold"] = per_set
    _ledger_write({"stage": "development, threshold re-picked", "code": code, **out})
    print(json.dumps(out, indent=1))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m eval.v3_dev",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("status", "score", "freeze", "threshold"):
        sub.add_parser(name)
    args = parser.parse_args(argv)
    return {
        "status": v2_dev.status,
        "score": score,
        "freeze": freeze,
        "threshold": threshold,
    }[args.command]()


if __name__ == "__main__":
    sys.exit(main())
