"""Forecaster v3, the fresh run, once: the only route to the fresh held-out set.

Pre-registration docs/specs/2026-11-28-forecaster-v3-preregistration.md (rule 592f324, readings
16954b4). One command does everything on one code commit:

    python -m eval.v3_fresh run --berka ../lookahead-runs/data/berka --jobs 8
    python -m eval.v3_fresh dry-run --berka ../lookahead-runs/data/berka --jobs 8 [--slice 2 10]
    python -m eval.v3_fresh check                # every refusal run would give now; no data

`run`:
1. Refuses (and writes the refusal to the ledger) unless the pre-registration is committed,
   unchanged and approved, tracked files have no uncommitted changes, the ledger is committed, no
   completed run is in its history, the development winner is frozen and its threshold re-picked
   in the development ledger (the frozen file matching both), the app's alert threshold is 0.35
   and the forecaster's logic version is 3.
2. The dry run: the same code on every development unit (both synthetic sets and Berka primary
   development). Each unit's futures and walk windows must equal the saved v2 development
   futures (commit fd3be33, `eval.v2_dev simulate`) byte for byte, and v1 must reproduce its
   recorded development numbers (reading 12). If anything differs, it stops before any fresh id
   is read.
3. The fresh run: the 220 fresh units (10 + 10 personas, 200 Berka accounts), each origin
   simulated by `eval.v2_dev._origin` (v1, F and F+a futures and the random walk's windows,
   reading 2), the winner's futures mixed from them with the frozen w (`eval.v3_dev.futures_of`),
   and at each unit's first origin the forecaster's own futures with the frozen options must
   equal the mixed ones (the equivalence test). Fresh personas are generated again from their
   recorded specs and must match the locked fingerprints. Void checks (counts, futures, no NaN,
   logic version, one code commit, fingerprints, equivalence); a void attempt shows no number.
4. Everything is written to the ledger (docs/results/v3_fresh_ledger.jsonl) before any number is
   printed; then the result file is made from the ledger entry alone and printed.

`dry-run` runs step 2 alone, writes nothing to the ledger, reads no fresh id: a check of the
code path, on development data only.
"""

import argparse
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import uuid
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from eval import v2_dev, v3_dev
from eval.backtest import LOGIC, origins
from eval.berka import build_db, dip_line_cents, origin_dates
from eval.berka_gate import load as load_berka
from eval.berka_scores import summary_core
from eval.metrics import alert_metrics
from lookahead.alerts import V1_THRESHOLD as PROBABILITY_THRESHOLD  # v1 run, v1 threshold
from lookahead.forecast.path import V1_OPTIONS, build_forecast

PREREG_FILE = Path("docs/specs/2026-11-28-forecaster-v3-preregistration.md")
APPROVED = "16954b4"  # the commit that approved the pre-registration (readings recorded)
LEDGER = Path("docs/results/v3_fresh_ledger.jsonl")
RESULT = Path("docs/results/v3_fresh_result.md")
SAVED_DEV = Path("data/backtest/v2dev")  # eval.v2_dev's OUT, the saved development futures
FORECASTER_LOGIC = 3
V1_THRESHOLD = 0.35
FUTURES = v2_dev.FUTURES
ORIGINS = 40
SETS = ("12", "long", "berka")
EXPECTED_UNITS = {"12": 10, "long": 10, "berka": 200}
# Reading 12: v1's development origins, day-30 and average coverage (2026-11-19)
V1_DEV = {s: (n, c30, v3_dev.V1_AVERAGE[s]) for s, (n, c30) in v2_dev.V1_EXPECTED.items()}
NUMBER_LISTS = ("crps_forecast", "crps_stays", "p10", "p50", "p90", "realized")
Record = dict[str, Any]

# --- The open attempt: fresh data only after this attempt's dry run passed ---

Attempt = tuple[str, str]  # (repository root, attempt id), passed to every worker
STARTED, DRY_RUN_PASSED = "started", "dry run passed"


def check_open(attempt: Attempt | None) -> None:
    """Refuses unless the ledger on disk shows this attempt started, its dry run passed, and it
    has no final entry yet. Called before any fresh id is read or any fresh unit is generated, in
    the main process and again in each worker."""
    refusal = ValueError("the fresh set opens only inside a run of python -m eval.v3_fresh whose "
                         "dry run passed")  # fmt: skip
    if attempt is None:
        raise refusal
    path = Path(attempt[0]) / LEDGER
    if not path.exists():
        raise refusal
    mine = [e.get("status") for e in map(json.loads, path.read_text(encoding="utf-8").splitlines())
            if e.get("attempt") == attempt[1]]  # fmt: skip
    if mine != [STARTED, DRY_RUN_PASSED]:
        raise refusal


def fresh_ids(attempt: Attempt | None) -> dict[str, list[Any]]:
    """The fresh units of each set, only inside an open attempt."""
    check_open(attempt)
    from eval.fresh_set import fresh_berka_accounts
    from lookahead.generator.archetypes import FRESH_IDS, FRESH_LONG_IDS

    return {"12": list(FRESH_IDS), "long": list(FRESH_LONG_IDS),
            "berka": sorted(fresh_berka_accounts())}  # fmt: skip


def dev_ids() -> dict[str, list[Any]]:
    return {s: v2_dev.units(s) for s in SETS}


# --- One unit (a worker) ---


def _frozen_options(frozen: Record) -> Any:
    from dataclasses import replace

    return replace(V1_OPTIONS, fee_dates=True, own_rate=bool(frozen["own_rate"]),
                   walk_share=float(frozen["walk_share"]), walk_any_history=True)  # fmt: skip


def _unit(conn: Any, unit: str, days: Sequence[Any], archetype: str, frozen: Record,
          saved: Path | None, fresh: bool) -> Record:  # fmt: skip
    """Every origin of one unit: v1's record and the winner's, and the checks this unit adds.
    `saved` (dry run): the unit's saved development futures, which must be equal. The
    equivalence test runs at the first origin and at the first origin with a walk; a unit with
    no walk at any origin has no scored origin (reading 3), so its first origin is enough."""
    variant, w = frozen["variant"], float(frozen["walk_share"])
    v1_recs, win_recs, raws, walks = [], [], {k: [] for k in v2_dev.RAW}, []
    checks: list[bool] = []
    walk_checked = False
    futures_ok = True
    for i, origin in enumerate(days):
        rec, paths, walk = v2_dev._origin(conn, unit, origin, archetype)
        rec["held_out"] = fresh
        o = {"record": rec, "unit": unit, "raw": paths,
             "walk": np.rint(walk).astype(np.int64)}  # fmt: skip
        mixed = v3_dev.futures_of(o, variant, w)
        futures_ok = (
            futures_ok
            and mixed.shape[0] == FUTURES
            and all(np.asarray(paths[k]).shape[0] == FUTURES for k in v2_dev.RAW)
        )
        has_walk = len(o["walk"]) > 0
        # the equivalence test: the forecaster's own futures with the frozen options, at the
        # first origin and at the first origin with a walk (where the mixing is exercised)
        if i == 0 or (has_walk and not walk_checked):
            f = build_forecast(conn, unit, "weekday", origin, None, 30, FUTURES, keep_paths=True,
                               options=_frozen_options(frozen))  # fmt: skip
            checks.append(
                f is not None
                and f.simulation is not None
                and np.array_equal(np.asarray(f.simulation.paths, dtype=np.int64), mixed)
            )
            walk_checked = walk_checked or has_walk
        v1_recs.append({**rec, "unit": unit})
        win_recs.append(v2_dev.record_of(o, mixed))
        if saved is not None:
            for k in v2_dev.RAW:
                raws[k].append(paths[k])
            walks.append(o["walk"])
    out: Record = {"unit": unit, "v1": v1_recs, "winner": win_recs,
                   "equivalent": bool(checks) and all(checks), "walk_checked": walk_checked,
                   "futures_ok": futures_ok}  # fmt: skip
    if saved is not None:
        out["matches_saved"] = _matches_saved(saved, raws, walks, v1_recs)
    return out


def _matches_saved(path: Path, raws: dict, walks: list, recs: list[Record]) -> bool:
    if not path.exists():
        return False
    d = np.load(path)
    same = all(np.array_equal(d[f"paths_{k}"], np.stack(raws[k])) for k in v2_dev.RAW)
    n = d["walk_n"]
    same = same and len(n) == len(walks) and all(
        int(n[i]) == len(walks[i]) and np.array_equal(d["walk"][i, : n[i]], walks[i])
        for i in range(len(walks))
    )  # fmt: skip
    saved_recs = json.loads(str(d["records"]))
    return same and [r["origin"] for r in saved_recs] == [str(r["origin"]) for r in recs]


def _fresh_persona(pid: str, folder: Path) -> tuple[Any, Any, bool]:
    """A fresh persona generated again from its recorded spec into `folder`, imported as the
    backtest imports a persona; and whether its files match the locked fingerprints."""
    from datetime import datetime as dt

    from eval.fresh_set import TXN_SEED, _read
    from lookahead.db import connect
    from lookahead.generator.archetypes import END, build_fresh, is_long
    from lookahead.generator.writer import write_persona
    from lookahead.ingest.scotiabank import parse_export
    from lookahead.ingest.store import store_exports
    from lookahead.settings import set_safety_buffer_cents

    p = build_fresh(pid)
    export, key = write_persona(p.persona, folder, TXN_SEED, p.start, END)
    locked = _read().get("personas", {}).get("files", {})
    sub = "long" if is_long(pid) else "12"
    ok = all(locked.get(f"{sub}/{f.name}") == hashlib.sha256(f.read_bytes()).hexdigest()
             for f in (export, key))  # fmt: skip
    conn = connect(folder / "run.db")
    store_exports(conn, pid, [(export.name, parse_export(export))], dt(2026, 10, 1))
    set_safety_buffer_cents(conn, p.buffer_cents)
    return conn, p, ok


def _synthetic_job(args: tuple[str, str, Record, Attempt | None, bool]) -> Record:
    pid, which, frozen, attempt, fresh = args
    with tempfile.TemporaryDirectory() as tmp:
        if fresh:
            check_open(attempt)
            conn, p, ok = _fresh_persona(pid, Path(tmp))
            try:
                out = _unit(conn, pid, origins(), p.archetype, frozen, None, True)
            finally:
                conn.close()
            out["fingerprint_ok"] = ok
            return out
        from eval.personas_db import persona_db

        with persona_db(pid, Path(tmp)) as db:
            return _unit(db.conn, pid, origins(), db.persona.archetype, frozen,
                         SAVED_DEV / which / f"{pid}.npz", False)  # fmt: skip


def _berka_job(args: tuple[int, Any, Record, Attempt | None, bool]) -> Record:
    account, frame, frozen, attempt, fresh = args
    if fresh:
        check_open(attempt)
    else:
        v2_dev.berka_development_only([account])
    days = origin_dates(frame)
    with tempfile.TemporaryDirectory() as tmp:
        conn = build_db(frame, account, Path(tmp) / "a.db", dip_line_cents(frame, days[0]))
        try:
            saved = None if fresh else SAVED_DEV / "berka" / f"{account}.npz"
            return _unit(conn, str(account), days, "berka", frozen, saved, fresh)
        finally:
            conn.close()


def berka_accounts(ids: dict[str, list[Any]]) -> list[int]:
    """The Berka accounts as integers: the development list gives them as text, the raw table
    keys them by number (a mismatch would silently drop every account)."""
    return [int(a) for a in ids["berka"]]


def compute(ids: dict[str, list[Any]], berka_dir: Path, jobs: int, frozen: Record,
            attempt: Attempt | None, fresh: bool) -> dict[str, list[Record]]:  # fmt: skip
    """Every unit's results, development (`fresh` False) or fresh (inside an open attempt)."""
    if fresh:
        check_open(attempt)
    table = load_berka(berka_dir)
    accounts = berka_accounts(ids)
    table = table[table["account_id"].isin(set(accounts))].reset_index(drop=True)
    frames = {a: g.reset_index(drop=True) for a, g in table.groupby("account_id")}
    out: dict[str, list[Record]] = {}
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        futures = {s: [ex.submit(_synthetic_job, (pid, s, frozen, attempt, fresh))
                       for pid in ids[s]] for s in ("12", "long")}  # fmt: skip
        futures["berka"] = [ex.submit(_berka_job, (int(a), frames[a], frozen, attempt, fresh))
                            for a in accounts if a in frames]  # fmt: skip
        for s in SETS:
            out[s] = []
            for n, f in enumerate(futures[s], 1):
                out[s].append(f.result())
                print(f"  {'fresh' if fresh else 'development'} {s}: {n}/{len(futures[s])}",
                      flush=True)  # fmt: skip
    return out


# --- The numbers ---


def _records(units: list[Record], which: str) -> list[Record]:
    return [r for u in units for r in u[which]]


def numbers(units: list[Record]) -> Record:
    """v1's and the winner's scored numbers on one set (summary_core's scored origins)."""
    v1, win = _records(units, "v1"), _records(units, "winner")
    out = {}
    for name, recs in (("v1", v1), ("winner", win)):
        core = summary_core(recs)
        out[name] = {
            "n_origins": core["n"], "n_units": core["units_n"],
            "coverage_all": core["coverage_all"], "coverage30": core["coverage30"],
            "skill_vs_walk": core["skill_r"], "skill_vs_stays": core["skill_n"],
        }  # fmt: skip
    scored = [r for r in v1 if not r["in_shortfall_at_origin"] and r["walk"] is not None]
    keys = {(r["unit"], r["origin"]) for r in scored}
    win_scored = [r for r in win if (r["unit"], r["origin"]) in keys]
    out["winner"]["skill_vs_v1"] = v2_dev.crps_skill_vs_v1(win_scored, scored)
    return out


ALERT_KEYS = ("shortfall_episodes", "caught_on", "caught", "alert_episodes", "false_alerts")


def alerts(units: list[Record], which: str, threshold: float) -> Record:
    m = alert_metrics(_records(units, which), threshold, median_rule=False)
    return {k: m[k] for k in ALERT_KEYS}


def pooled(parts: list[Record]) -> Record:
    """Counts added across the sets, then one rate each (reading 8)."""
    tot = {k: sum(p[k] for p in parts) for k in ALERT_KEYS}
    caught = tot["caught_on"] / tot["shortfall_episodes"] if tot["shortfall_episodes"] else None
    precision = ((tot["alert_episodes"] - tot["false_alerts"]) / tot["alert_episodes"]
                 if tot["alert_episodes"] else None)  # fmt: skip
    return {**tot, "caught_rate": caught, "precision": precision}


def conditions(per_set: dict[str, Record], pooled_v1: Record, pooled_win: Record) -> Record:
    """The adopt rule (section 4), on unrounded numbers with reading 6's boundaries."""
    a, b, c = {}, {}, {}
    for s, m in per_set.items():
        v, w = m["v1"], m["winner"]
        dv, dw = abs(v["coverage_all"] - 0.8), abs(w["coverage_all"] - 0.8)
        margin = dv - dw >= 0.05 and w["coverage_all"] <= 0.85
        inside = 0.75 <= w["coverage_all"] <= 0.85 and dw <= dv
        a[s] = bool(margin or inside)
        b[s] = bool(w["coverage30"] >= v["coverage30"])
        c[s] = bool(w["skill_vs_v1"] >= 0.010)
    d_caught = (pooled_v1["caught_rate"] is not None and pooled_win["caught_rate"] is not None
                and pooled_win["caught_rate"] >= pooled_v1["caught_rate"] - 0.03)  # fmt: skip
    d_prec = (pooled_v1["precision"] is not None and pooled_win["precision"] is not None
              and pooled_win["precision"] >= pooled_v1["precision"] - 0.03)  # fmt: skip
    out = {"a": a, "b": b, "c": c, "d": {"caught": bool(d_caught), "precision": bool(d_prec)}}
    out["adopted"] = (all(a.values()) and all(b.values()) and all(c.values())
                      and d_caught and d_prec)  # fmt: skip
    return out


def results(pools: dict[str, list[Record]], threshold: float) -> Record:
    per_set = {s: numbers(u) for s, u in pools.items()}
    al_v1 = {s: alerts(u, "v1", V1_THRESHOLD) for s, u in pools.items()}
    al_win = {s: alerts(u, "winner", threshold) for s, u in pools.items()}
    pv1, pwin = pooled(list(al_v1.values())), pooled(list(al_win.values()))
    return {"per_set": per_set, "alerts_v1": al_v1, "alerts_winner": al_win,
            "pooled_v1": pv1, "pooled_winner": pwin,
            "conditions": conditions(per_set, pv1, pwin)}  # fmt: skip


def dry_run_problems(pools: dict[str, list[Record]]) -> list[str]:
    """What stops the attempt before any fresh id is read (counts and names only)."""
    out = []
    for s, units in pools.items():
        bad = [u["unit"] for u in units if not u.get("matches_saved")]
        if bad:
            out.append(f"{s}: {len(bad)} units differ from the saved development futures")
        if any(u["equivalent"] is not True for u in units):
            out.append(f"{s}: the equivalence test failed at a development unit")
        core = summary_core(_records(units, "v1"))
        n, c30, call = V1_DEV[s]
        if (core["n"] != n or round(core["coverage30"], 3) != c30
                or round(core["coverage_all"], 3) != call):  # fmt: skip
            out.append(f"{s}: v1 does not reproduce its development numbers")
    return out


def numbers_problems(res: Record) -> list[str]:
    """A score that is NaN or missing makes the attempt void (section 5), names only."""
    out = []
    for s, m in res["per_set"].items():
        for who in ("v1", "winner"):
            for k, v in m[who].items():
                if v is None or not math.isfinite(float(v)):
                    out.append(f"{s}: {who}'s {k} is not a number")
    for who in ("pooled_v1", "pooled_winner"):
        for k in ("caught_rate", "precision"):
            v = res[who][k]  # None (no dips or no alerts pooled): (d) fails, not void
            if v is not None and not math.isfinite(float(v)):
                out.append(f"{who}'s {k} is not a number")
    return out


def berka_list_locked() -> bool:
    """The fresh Berka list still matches its locked fingerprint (read inside an open attempt)."""
    from eval.fresh_set import _read, list_hash

    b = _read().get("berka", {})
    chosen = b.get("chosen", [])
    return len(chosen) == EXPECTED_UNITS["berka"] and list_hash(chosen) == b.get("sha256")


def void_problems(
    pools: dict[str, list[Record]], code: str, run_code: str, berka_locked: bool = True,
    clean: bool = True, expected: dict[str, int] | None = None, fingerprints: bool = True,
) -> list[str]:  # fmt: skip
    """Counts only: what makes the fresh attempt void (no score is in the message)."""
    out = []
    if not clean:
        out.append("tracked files changed during the run")
    if not berka_locked:
        out.append("berka: the fresh list does not match its locked fingerprint")
    if code != run_code:
        out.append("the code commit changed during the run")
    for s, units in pools.items():
        want = (expected or EXPECTED_UNITS)[s]
        if len(units) != want:
            out.append(f"{s}: {len(units)} units, expected {want}")
        if any(len(u["v1"]) != ORIGINS or len(u["winner"]) != ORIGINS for u in units):
            out.append(f"{s}: a unit without exactly {ORIGINS} origins")
        recs = _records(units, "v1")
        if any(r["futures"] != FUTURES for r in recs) or any(
            u.get("futures_ok") is not True for u in units
        ):
            out.append(f"{s}: an origin without {FUTURES} futures")
        if any(r.get("logic") != FORECASTER_LOGIC for r in recs):
            out.append(f"{s}: a record from another forecaster logic version")
        if any(u["equivalent"] is not True for u in units):
            out.append(f"{s}: the equivalence test failed")
        if (
            fingerprints
            and s != "berka"
            and any(u.get("fingerprint_ok") is not True for u in units)
        ):
            out.append(f"{s}: a fresh persona does not match its locked fingerprint")
        bad = 0
        for r in recs + _records(units, "winner"):
            values = [x for k in NUMBER_LISTS for x in r[k]]
            values += [r["shortfall_probability"], r["median_lowest_cents"]]
            if r["walk"] is not None:
                values += [*r["crps_walk"], r["walk"]["shortfall_probability"]]
            bad += not all(math.isfinite(float(x)) for x in values)
        if bad:
            out.append(f"{s}: {bad} origins with a NaN or infinite score")
    return out


# --- Readiness and the ledger ---


def git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def _dev_entries(root: Path) -> list[Record]:
    path = root / v3_dev.LEDGER
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x]


def frozen_and_threshold(root: Path) -> tuple[Record | None, float | None, list[str]]:
    """The frozen winner and its re-picked threshold, both checked against the development
    ledger; with the reasons they cannot be used."""
    reasons: list[str] = []
    path = root / v3_dev.FROZEN
    if not path.exists():
        return None, None, ["no frozen winner"]
    frozen = json.loads(path.read_text(encoding="utf-8"))
    entries = _dev_entries(root)
    froze = [e for e in entries if e.get("stage") == "development, frozen"]
    picked = [e for e in entries if e.get("stage") == "development, threshold re-picked"]
    if frozen.get("prereg") != v3_dev.PREREG:
        reasons.append("the frozen winner is not this pre-registration's")
    scored = [e for e in entries if e.get("stage") == "development, cross-fitted"]
    if not scored or {e.get("winner") for e in scored} != {frozen.get("variant")}:
        reasons.append("the frozen variant is not the development stage's winner")
    if not git(root, "ls-files", str(v3_dev.FROZEN)).stdout.strip():
        reasons.append("the frozen file is not committed")
    if len(froze) != 1 or any(froze[0].get(k) != frozen.get(k)
                              for k in ("variant", "walk_share", "own_rate")):  # fmt: skip
        reasons.append("the frozen file does not match the development ledger")
    if len(picked) != 1:
        reasons.append("the winner's threshold is not re-picked once in the development ledger")
        return frozen, None, reasons
    p = picked[0]
    if p.get("variant") != frozen.get("variant") or p.get("walk_share") != frozen.get("walk_share"):
        reasons.append("the re-picked threshold is not the frozen winner's")
    return frozen, float(p["threshold"]), reasons


def completed_in_history(root: Path) -> bool:
    log = git(root, "log", "--all", "-p", "--", str(LEDGER)).stdout
    return '"status": "completed"' in log


def refusals(root: Path) -> list[str]:
    """Why the command may not run now (empty: it may)."""
    out = []
    prereg = root / PREREG_FILE
    if not prereg.exists() or not git(root, "ls-files", str(PREREG_FILE)).stdout.strip():
        out.append("the pre-registration is not committed")
    else:
        if "(approved, " not in prereg.read_text(encoding="utf-8").splitlines()[0]:
            out.append("the pre-registration is not approved")
        pinned = git(root, "rev-parse", f"{APPROVED}:{PREREG_FILE.as_posix()}").stdout.strip()
        if not pinned or git(root, "hash-object", str(PREREG_FILE)).stdout.strip() != pinned:
            out.append(f"the pre-registration is not the version approved in {APPROVED}")
        if git(root, "status", "--porcelain", "--", str(PREREG_FILE)).stdout.strip():
            out.append("the pre-registration has changed since its commit")
    if git(root, "status", "--porcelain", "--untracked-files=no").stdout.strip():
        out.append("tracked files have uncommitted changes")
    ledger = root / LEDGER
    if ledger.exists() and (
        not git(root, "ls-files", str(LEDGER)).stdout.strip()
        or git(root, "status", "--porcelain", "--", str(LEDGER)).stdout.strip()
    ):  # fmt: skip
        out.append("the ledger is not committed: commit every attempt before the next")
    if completed_in_history(root):
        out.append("a completed run is in the ledger's history: the fresh set is used")
    out += frozen_and_threshold(root)[2]
    if PROBABILITY_THRESHOLD != V1_THRESHOLD:
        out.append(f"the alert threshold is {PROBABILITY_THRESHOLD}, not {V1_THRESHOLD}")
    if LOGIC != FORECASTER_LOGIC:
        out.append(f"the forecaster's logic version is {LOGIC}, not {FORECASTER_LOGIC}")
    return out


def context(root: Path) -> Record:
    prereg = root / PREREG_FILE
    return {
        "time": datetime.now(UTC).isoformat(timespec="seconds"),
        "code_commit": git(root, "rev-parse", "HEAD").stdout.strip(),
        "prereg_commit": git(root, "log", "-1", "--format=%H", "--", str(PREREG_FILE))
        .stdout.strip(),
        "prereg_sha256": hashlib.sha256(prereg.read_bytes()).hexdigest()
        if prereg.exists() else None,
        "counted_variants": v3_dev.COUNTED,
    }  # fmt: skip


def append(root: Path, entry: Record) -> None:
    path = root / LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, default=float) + "\n")


# --- The result file ---


def _pct(x: float | None) -> str:
    return "-" if x is None else f"{100 * x:.1f}%"


def _precision(a: Record) -> str:
    alerts, false = a["alert_episodes"], a["false_alerts"]
    return (
        "-" if not alerts else f"{100 * (alerts - false) / alerts:.1f}% ({alerts - false}/{alerts})"
    )


def result_text(entry: Record) -> str:
    names = {"12": "12-month", "long": "24-month", "berka": "Berka"}
    r, frozen = entry["fresh"], entry["frozen"]
    cond = r["conditions"]
    lines = [
        f"# Forecaster v3, the fresh run ({entry['time'][:10]})",
        "",
        f"Winner {frozen['variant']} at w = {frozen['walk_share']}, alert threshold "
        f"{entry['threshold']} (v1 at {V1_THRESHOLD}). Code {entry['code_commit'][:7]}, "
        f"pre-registration {entry['prereg_commit'][:7]}. Counted forecaster variants: "
        f"{entry['counted_variants']}. Skills are CRPS skill, mean of 30 days, in points.",
        "",
        "| set | n (units) | v1 average / day 30 | winner average / day 30 | winner vs v1 | "
        "v1 vs walk | winner vs walk | v1 vs stays | winner vs stays | (a) | (b) | (c) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in SETS:
        m = r["per_set"][s]
        v, w = m["v1"], m["winner"]
        lines.append(
            f"| {names[s]} | {w['n_origins']} ({w['n_units']}) | {_pct(v['coverage_all'])} / "
            f"{_pct(v['coverage30'])} | {_pct(w['coverage_all'])} / {_pct(w['coverage30'])} | "
            f"{100 * w['skill_vs_v1']:+.2f} | {100 * v['skill_vs_walk']:+.2f} | "
            f"{100 * w['skill_vs_walk']:+.2f} | {100 * v['skill_vs_stays']:+.2f} | "
            f"{100 * w['skill_vs_stays']:+.2f} | {'pass' if cond['a'][s] else 'FAIL'} | "
            f"{'pass' if cond['b'][s] else 'FAIL'} | {'pass' if cond['c'][s] else 'FAIL'} |"
        )
    pv, pw = r["pooled_v1"], r["pooled_winner"]
    lines += [
        "",
        "| alerts | v1 | winner |",
        "|---|---|---|",
        f"| pooled dips caught (on) | {pv['caught_on']}/{pv['shortfall_episodes']} "
        f"({_pct(pv['caught_rate'])}) | {pw['caught_on']}/{pw['shortfall_episodes']} "
        f"({_pct(pw['caught_rate'])}) |",
        f"| pooled precision | {_pct(pv['precision'])} ({pv['alert_episodes'] - pv['false_alerts']}"
        f"/{pv['alert_episodes']}) | {_pct(pw['precision'])} "
        f"({pw['alert_episodes'] - pw['false_alerts']}/{pw['alert_episodes']}) |",
    ]
    for s in SETS:
        av, aw = r["alerts_v1"][s], r["alerts_winner"][s]
        lines.append(f"| {names[s]}: on / opened before the dip | {av['caught_on']} / "
                     f"{av['caught']} of {av['shortfall_episodes']} | {aw['caught_on']} / "
                     f"{aw['caught']} of {aw['shortfall_episodes']} |")  # fmt: skip
        lines.append(f"| {names[s]}: precision | {_precision(av)} | {_precision(aw)} |")
    d = cond["d"]
    lines += [
        "",
        f"(d) dips caught: {'pass' if d['caught'] else 'FAIL'}; precision: "
        f"{'pass' if d['precision'] else 'FAIL'}.",
        "",
        f"**{'Adopted' if cond['adopted'] else 'Not adopted: v1 stays'}.**",
    ]
    return "\n".join(lines) + "\n"


# --- The command ---


def _code(root: Path) -> str:
    return git(root, "rev-parse", "HEAD").stdout.strip()


def _clean(root: Path) -> bool:
    """No tracked file changed, the run's own ledger aside (it appends to it as it goes)."""
    return not git(root, "status", "--porcelain", "--untracked-files=no", "--", ".",
                   f":(exclude){LEDGER.as_posix()}").stdout.strip()  # fmt: skip


def dry_run(root: Path, berka: Path, jobs: int, slice_: tuple[int, int] | None = None) -> int:
    """Step 2 alone, development data only; writes nothing to the ledger. With `slice_`
    (personas per synthetic set, Berka accounts), only the first units of each list: every step
    a fresh run takes (the saved-futures comparison, the equivalence test, the void rules, the
    numbers, the adopt rule and the result file) runs on them; v1's development numbers need
    every unit, so that one check is left out and said so."""
    import time

    frozen, threshold, reasons = frozen_and_threshold(root)
    if frozen is None or threshold is None:
        print("refused: " + "; ".join(reasons))
        return 2
    if reasons:
        print("note: `run` would be refused: " + "; ".join(reasons))
    ids = dev_ids()
    if slice_ is not None:
        ids = {"12": ids["12"][: slice_[0]], "long": ids["long"][: slice_[0]],
               "berka": ids["berka"][: slice_[1]]}  # fmt: skip
    start = time.time()
    pools = compute(ids, berka, jobs, frozen, None, False)
    seconds = time.time() - start
    problems = dry_run_problems(pools)
    if slice_ is not None:
        problems = [p for p in problems if "v1 does not reproduce" not in p]
        sizes = {s: len(ids[s]) for s in SETS}
        problems += void_problems(pools, _code(root), _code(root), True, _clean(root), sizes,
                                  fingerprints=False)  # fmt: skip
        res = results(pools, threshold)
        problems += numbers_problems(res)
        entry = {"time": "dry run", "code_commit": _code(root), "prereg_commit": APPROVED,
                 "counted_variants": v3_dev.COUNTED, "threshold": threshold, "frozen": frozen,
                 "fresh": res}  # fmt: skip
        lines = result_text(json.loads(json.dumps(entry, default=float))).count("\n")
        origins_n = sum(len(u["v1"]) for units in pools.values() for u in units)
        print(
            f"slice: {sizes}, {origins_n} origins in {seconds:.0f} s; v1's development numbers "
            f"not checked (they need every unit); result file of {lines} lines built"
        )
    print("dry run: " + ("every unit reproduced" if not problems else "\n  ".join(problems)))
    return 0 if not problems else 3


def check(root: Path) -> int:
    """Every refusal `run` would give now, printed; writes nothing, opens no data."""
    reasons = refusals(root)
    print("ready: `run` would not be refused" if not reasons
          else "`run` would be refused:\n  " + "\n  ".join(reasons))  # fmt: skip
    return 0 if not reasons else 2


def run(root: Path, berka: Path, jobs: int) -> int:
    ctx = context(root)
    reasons = refusals(root)
    if reasons:
        append(root, {**ctx, "status": "refused", "reasons": reasons})
        print("refused:\n  " + "\n  ".join(reasons))
        return 2
    frozen, threshold, _ = frozen_and_threshold(root)
    assert frozen is not None and threshold is not None
    attempt_id = uuid.uuid4().hex
    attempt: Attempt = (str(root), attempt_id)
    ctx = {**ctx, "attempt": attempt_id, "frozen": frozen, "threshold": threshold}
    append(root, {**ctx, "status": STARTED})  # first: even a hard kill leaves a ledger change
    recorded = False
    try:
        print("dry run on the development units", flush=True)
        dev_pools = compute(dev_ids(), berka, jobs, frozen, None, False)
        problems = dry_run_problems(dev_pools)
        if problems:
            append(root, {**ctx, "status": "stopped: the dry run differs", "problems": problems})
            recorded = True
            print("STOPPED: the dry run does not reproduce. Nothing fresh was opened.\n  "
                  + "\n  ".join(problems))  # fmt: skip
            return 3
        dev = results(dev_pools, threshold)
        append(root, {**ctx, "status": DRY_RUN_PASSED})
        print("dry run passed; now the fresh units", flush=True)
        pools = compute(fresh_ids(attempt), berka, jobs, frozen, attempt, True)
        problems = void_problems(pools, ctx["code_commit"], _code(root), berka_list_locked(),
                                 _clean(root))  # fmt: skip
        fresh_results = None
        if not problems:
            fresh_results = results(pools, threshold)
            problems = numbers_problems(fresh_results)
        if problems:
            append(root, {**ctx, "status": "void", "problems": problems})
            recorded = True
            print("VOID (no number shown):\n  " + "\n  ".join(problems))
            return 4
        entry = {**ctx, "status": "completed", "development": dev, "fresh": fresh_results}
        append(root, entry)
        recorded = True
    except BaseException as e:
        if not recorded:
            append(root, {**ctx, "status": "crashed", "error": f"{type(e).__name__}: {e}"[:300]})
        raise
    entry = json.loads(json.dumps(entry, default=float))
    (root / RESULT).write_text(result_text(entry), encoding="utf-8")
    print((root / RESULT).read_text(encoding="utf-8"))
    print(f"written: {LEDGER} and {RESULT}; commit both before anything else")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m eval.v3_fresh",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("command", choices=("run", "dry-run", "check"))
    parser.add_argument("--berka", type=Path, help="the Berka raw files folder")
    parser.add_argument("--jobs", type=int, default=8)
    parser.add_argument("--slice", type=int, nargs=2, metavar=("PERSONAS", "BERKA"),
                        help="dry-run only: the first PERSONAS of each synthetic set and the "
                             "first BERKA accounts")  # fmt: skip
    args = parser.parse_args(argv)
    root = Path.cwd()
    if args.command == "check":
        return check(root)
    if args.slice is not None and args.command != "dry-run":
        parser.error("--slice is for dry-run only; run always uses every fresh unit")
    if args.slice is not None and min(args.slice) < 1:
        parser.error("--slice needs at least 1 persona per set and 1 Berka account")
    if args.berka is None:
        parser.error("--berka is required")
    if args.command == "dry-run":
        return dry_run(root, args.berka, args.jobs, tuple(args.slice) if args.slice else None)
    return run(root, args.berka, args.jobs)


if __name__ == "__main__":
    sys.exit(main())
