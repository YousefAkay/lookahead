"""Forecaster v3 (pre-registration docs/specs/2026-11-28-forecaster-v3-preregistration.md): the
walk futures wherever the baseline walk exists, and the development harness."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import numpy as np
import pytest

from eval import v2_dev, v3_dev
from eval.baselines import random_walk_paths
from lookahead.forecast.path import DEFAULT_OPTIONS, build_forecast, forecaster_settings
from lookahead.forecast.v2 import closing_balances, walk_windows
from tests.test_forecast_v2 import ACCOUNT, _fake_sets, account, insert

# --- the forecaster: walk futures with the baseline's own rule ---


def test_without_the_year_rule_the_walk_is_the_baselines_on_a_short_history() -> None:
    rng = np.random.default_rng(5)
    closing = list(np.cumsum(rng.integers(-500, 500, 200)) + 100000)
    assert walk_windows(closing, 30, history_days=200) == ()  # v2: under a year, none
    ours = np.asarray(walk_windows(closing, 30, history_days=200, year_required=False))
    theirs = random_walk_paths(closing)
    assert theirs is not None and np.array_equal(ours, theirs)


def test_without_the_year_rule_too_few_windows_still_give_no_walk() -> None:
    closing = list(range(49))  # 19 windows of 30 days, under the baseline's 20
    assert random_walk_paths(closing) is None
    assert walk_windows(closing, 30, history_days=49, year_required=False) == ()
    assert len(walk_windows(list(range(50)), 30, 50, year_required=False)) == 20


def _short(conn, as_of: date, **changes: object):  # type: ignore[no-untyped-def]
    opts = replace(DEFAULT_OPTIONS, walk_share=0.5, **changes)
    f = build_forecast(conn, ACCOUNT, "weekday", as_of, None, 30, 100, keep_paths=True,
                       options=opts)  # fmt: skip
    assert f is not None and f.inputs is not None and f.simulation is not None
    return f


def test_walk_any_history_turns_d_on_under_a_year_and_off_it_stays_v2(tmp_path: Path) -> None:
    conn = account(tmp_path, [])  # history from 2025-09-02
    as_of = date(2026, 5, 1)  # about 240 days of history
    v2_mode = _short(conn, as_of)
    v3_mode = _short(conn, as_of, walk_any_history=True)
    assert v2_mode.inputs.walk_paths == ()
    plain = build_forecast(conn, ACCOUNT, "weekday", as_of, None, 30, 100, keep_paths=True)
    assert plain is not None and v2_mode.simulation == plain.simulation  # d off under a year
    closing = closing_balances(conn, ACCOUNT, as_of)
    expected = random_walk_paths(closing)
    assert expected is not None
    assert np.array_equal(np.asarray(v3_mode.inputs.walk_paths), expected)
    assert v3_mode.simulation != v2_mode.simulation


def test_walk_any_history_reads_nothing_after_the_forecast_date(tmp_path: Path) -> None:
    conn = account(tmp_path, [])
    as_of = date(2026, 5, 1)
    before = _short(conn, as_of, walk_any_history=True)
    insert(conn, date(2026, 5, 20), -500000, "pos purchase", "Apos Big #1 Montr", -1)
    after = _short(conn, as_of, walk_any_history=True)
    assert before.simulation == after.simulation


def test_the_settings_record_the_new_mode_only_when_it_is_on() -> None:
    assert "v2" not in forecaster_settings(DEFAULT_OPTIONS)
    v2_only = forecaster_settings(replace(DEFAULT_OPTIONS, fee_dates=True, walk_share=0.3))
    assert "walk_any_history" not in v2_only["v2"]  # v2's saved settings stay valid
    v3 = forecaster_settings(replace(DEFAULT_OPTIONS, fee_dates=True, walk_share=0.3,
                                     walk_any_history=True))  # fmt: skip
    assert v3["v2"]["walk_any_history"] is True


# --- the development harness ---


def _patch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_sets(tmp_path, monkeypatch)
    monkeypatch.setattr(v3_dev, "LEDGER", tmp_path / "v3ledger.jsonl")
    monkeypatch.setattr(v3_dev, "REPORT", tmp_path / "v3report.md")
    monkeypatch.setattr(v3_dev, "FROZEN", tmp_path / "v3frozen.json")


def _lines(tmp_path: Path) -> list[dict]:
    return [json.loads(x) for x in (tmp_path / "v3ledger.jsonl").read_text().splitlines()]


def test_the_walk_futures_ignore_the_year_rule_and_use_every_saved_window() -> None:
    raw = np.zeros((500, 30), dtype=np.int64)
    walk = np.arange(1, 31)[None, :] + np.arange(25)[:, None]
    o = {"raw": {"F": raw, "Fa": raw + 1}, "walk": walk, "record": {"history_days": 100}}
    mixed = v3_dev.futures_of(o, "F+d", 0.2)
    assert (mixed[:100, 0] > 0).all() and (mixed[100:] == 0).all()
    assert (v3_dev.futures_of(o, "F+a+d", 0.2)[100:] == 1).all()
    no_walk = {**o, "walk": np.zeros((0, 30), dtype=np.int64)}
    assert (v3_dev.futures_of(no_walk, "F+d", 0.5) == 0).all()


def test_w_is_one_of_the_five_shares_and_an_exact_tie_goes_to_the_smaller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(v3_dev, "pooled_skill", lambda sets, variant, w: 0.02)
    assert v3_dev.choose_w({"12": []}, "F+d") == 0.1
    monkeypatch.setattr(v3_dev, "pooled_skill", lambda sets, variant, w: -abs(w - 0.3))
    assert v3_dev.choose_w({"12": []}, "F+d") == 0.3
    assert v3_dev.SHARES == (0.1, 0.2, 0.3, 0.4, 0.5)


def _m(cov: float, skill: float) -> dict:
    return {"coverage_all": cov, "skill_vs_v1": skill}


def test_eligibility_needs_closer_coverage_at_most_85_and_skill_above_zero_on_every_set() -> None:
    v1 = {"12": _m(0.59, 0.0), "long": _m(0.63, 0.0)}
    assert v3_dev.eligible({"12": _m(0.75, 0.03), "long": _m(0.80, 0.02)}, v1)
    assert not v3_dev.eligible({"12": _m(0.75, 0.03), "long": _m(0.86, 0.02)}, v1)  # over 85
    assert not v3_dev.eligible({"12": _m(0.75, 0.0), "long": _m(0.80, 0.02)}, v1)  # skill 0
    assert not v3_dev.eligible({"12": _m(0.58, 0.03), "long": _m(0.80, 0.02)}, v1)  # further
    v1_high = {"12": _m(0.84, 0.0)}
    assert not v3_dev.eligible({"12": _m(0.76, 0.01)}, v1_high)  # 4 from 80 vs 4: not closer


def test_the_winner_has_the_higher_pooled_skill_and_a_tie_within_a_tenth_goes_to_f_d() -> None:
    assert v3_dev.winner_of([], {}) is None
    assert v3_dev.winner_of(["F+d", "F+a+d"], {"F+d": 0.030, "F+a+d": 0.0309}) == "F+d"
    assert v3_dev.winner_of(["F+d", "F+a+d"], {"F+d": 0.030, "F+a+d": 0.0312}) == "F+a+d"
    assert v3_dev.winner_of(["F+a+d"], {"F+d": 0.05, "F+a+d": 0.01}) == "F+a+d"


def test_score_records_both_variants_and_v1_before_showing_and_runs_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch(tmp_path, monkeypatch)
    seen: list[int] = []
    monkeypatch.setattr(
        "builtins.print",
        lambda *a, **k: seen.append(len((tmp_path / "v3ledger.jsonl").read_text().splitlines())),
    )
    assert v3_dev.score() == 0
    assert seen and min(seen) == 3  # two variants and v1 before the first print
    lines = _lines(tmp_path)
    assert [e.get("variant") for e in lines[:2]] == list(v3_dev.VARIANTS)
    for e in lines[:2]:
        assert e["counted_variants"] == 7 and e["prereg"] == v3_dev.PREREG
        assert len(e["folds"]) == 5 and all(f["w"] in v3_dev.SHARES for f in e["folds"])
        assert all(m["n_origins"] == 30 and m["n_units"] == 10 for m in e["per_set"].values())
    assert lines[2]["stage"] == "development, v1 reference"
    assert (tmp_path / "v3report.md").exists()
    assert v3_dev.score() == 1  # no second run
    assert len(_lines(tmp_path)) == 3


def test_score_refuses_futures_from_mixed_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch(tmp_path, monkeypatch)
    one = tmp_path / "v2dev" / "12" / "12-u0.npz"
    d = dict(np.load(one))
    d["code"] = np.array("other")
    np.savez_compressed(one, **d)
    assert v3_dev.score() == 1
    assert [e["stage"] for e in _lines(tmp_path)] == ["development, score refused"]


def test_freeze_needs_a_winner_and_runs_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch(tmp_path, monkeypatch)
    assert v3_dev.freeze() == 1  # nothing scored
    entry = {"stage": "development, cross-fitted", "prereg": v3_dev.PREREG, "winner": None}
    (tmp_path / "v3ledger.jsonl").write_text(json.dumps(entry) + "\n")
    assert v3_dev.freeze() == 1  # no winner
    with (tmp_path / "v3ledger.jsonl").open("a") as f:
        f.write(json.dumps({**entry, "winner": "F+d"}) + "\n")
    assert v3_dev.freeze() == 0
    frozen = json.loads((tmp_path / "v3frozen.json").read_text())
    assert frozen["variant"] == "F+d" and frozen["walk_share"] in v3_dev.SHARES
    assert frozen["walk_any_history"] is True and frozen["own_rate"] is False
    assert _lines(tmp_path)[-1]["stage"] == "development, frozen"
    assert v3_dev.freeze() == 1  # once


def test_no_qualifying_threshold_falls_back_to_v1s_0_35(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch(tmp_path, monkeypatch)
    (tmp_path / "v3frozen.json").write_text(json.dumps({"variant": "F+d", "walk_share": 0.3}))
    alerts = {"recall_on": 0.5, "precision": 0.6, "caught_on": 1, "caught": 1,
              "shortfall_episodes": 2, "false_per_30_days": 0.1, "alert_episodes": 2,
              "false_alerts": 1}  # fmt: skip
    monkeypatch.setattr(v3_dev, "curve", lambda recs: [])
    monkeypatch.setattr(v3_dev, "leave_one_out", lambda recs: (alerts, {}))
    monkeypatch.setattr(v3_dev, "alert_metrics", lambda recs, t, median_rule: alerts)
    monkeypatch.setattr(v3_dev, "choose", lambda points: None)
    monkeypatch.setattr(v3_dev, "stop_conditions", lambda points, folds: [])
    assert v3_dev.threshold() == 0
    last = _lines(tmp_path)[-1]
    assert last["stage"] == "development, threshold re-picked"
    assert last["threshold"] == 0.35 and last["fallback"] is True
    monkeypatch.setattr(v3_dev, "choose", lambda points: {"threshold": 0.6})
    assert v3_dev.threshold() == 0
    last = _lines(tmp_path)[-1]
    assert last["threshold"] == 0.6 and last["fallback"] is False
    monkeypatch.setattr(v3_dev, "stop_conditions", lambda points, folds: ["a stop"])
    assert v3_dev.threshold() == 0  # a stop: no threshold chosen, so 0.35 as well
    last = _lines(tmp_path)[-1]
    assert last["threshold"] == 0.35 and last["fallback"] is True


def test_v1_must_reproduce_before_scoring(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(tmp_path, monkeypatch)
    monkeypatch.setattr(v2_dev, "V1_EXPECTED", {"12": (999, 0.5)})
    assert v3_dev.score() == 1
    assert [e["stage"] for e in _lines(tmp_path)] == ["development, score refused"]


def test_the_harness_futures_are_the_apps_futures_with_the_new_mode_on(tmp_path: Path) -> None:
    """As eval.v2_dev simulate saves them: F's futures and the baseline's windows; mixed here,
    they equal the forecaster's own F+d futures with walk_any_history on."""
    from eval.baselines import balance_series

    conn = account(tmp_path, [])
    as_of = date(2026, 5, 1)  # under a year of history
    plain_f = build_forecast(conn, ACCOUNT, "weekday", as_of, None, 30, 100, keep_paths=True,
                             options=replace(DEFAULT_OPTIONS, fee_dates=True))  # fmt: skip
    app = build_forecast(conn, ACCOUNT, "weekday", as_of, None, 30, 100, keep_paths=True,
                         options=replace(DEFAULT_OPTIONS, fee_dates=True, walk_share=0.3,
                                         walk_any_history=True))  # fmt: skip
    assert plain_f is not None and plain_f.simulation is not None
    assert app is not None and app.simulation is not None
    walk = random_walk_paths(balance_series(conn, ACCOUNT, as_of))
    assert walk is not None
    o = {"raw": {"F": np.asarray(plain_f.simulation.paths, dtype=np.int64)},
         "walk": np.rint(walk).astype(np.int64), "record": {"history_days": 240}}  # fmt: skip
    ours = v3_dev.futures_of(o, "F+d", 0.3)
    assert np.array_equal(ours, np.asarray(app.simulation.paths, dtype=np.int64))
