"""The forecaster v3 fresh-run harness, on made-up data only: nothing here opens a fresh unit."""

import json
from datetime import date
from pathlib import Path

import pytest

from eval import v3_dev, v3_fresh
from tests.test_forecast_v2 import ACCOUNT, account

# --- the open attempt ---


def _ledger(root: Path, *statuses: str, attempt: str = "a1") -> None:
    path = root / v3_fresh.LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"attempt": attempt, "status": s}) + "\n"
                            for s in statuses))  # fmt: skip


def test_the_fresh_set_opens_only_after_this_attempts_dry_run_passed(tmp_path: Path) -> None:
    att = (str(tmp_path), "a1")
    for setup in ((), ("started",), ("started", "dry run passed", "completed")):
        _ledger(tmp_path, *setup)
        with pytest.raises(ValueError):
            v3_fresh.check_open(att)
    with pytest.raises(ValueError):
        v3_fresh.check_open(None)
    _ledger(tmp_path, "started", "dry run passed")
    v3_fresh.check_open(att)  # open
    with pytest.raises(ValueError):
        v3_fresh.check_open((str(tmp_path), "another"))


def test_fresh_ids_and_fresh_workers_refuse_without_an_open_attempt() -> None:
    gate = "opens only inside"
    with pytest.raises(ValueError, match=gate):
        v3_fresh.fresh_ids(None)
    frozen = {"variant": "F+d", "walk_share": 0.3, "own_rate": False}
    with pytest.raises(ValueError, match=gate):
        v3_fresh._synthetic_job(("v3-SAL-04", "12", frozen, None, True))
    with pytest.raises(ValueError, match=gate):
        v3_fresh._berka_job((1, None, frozen, None, True))


# --- one unit: the equivalence test and the saved-futures check ---


def test_a_units_mixed_futures_equal_the_forecasters_own_with_the_frozen_options(
    tmp_path: Path,
) -> None:
    conn = account(tmp_path, [])
    days = [date(2026, 5, 4), date(2026, 8, 3)]  # under and over a year of history
    for frozen in ({"variant": "F+d", "walk_share": 0.4, "own_rate": False},
                   {"variant": "F+a+d", "walk_share": 0.2, "own_rate": True}):  # fmt: skip
        out = v3_fresh._unit(conn, ACCOUNT, days, "SAL", frozen, None, True)
        assert out["equivalent"] is True and out["walk_checked"] is True
        assert out["futures_ok"] is True
        assert len(out["v1"]) == len(out["winner"]) == 2
        assert all(r["held_out"] is True and r["unit"] == ACCOUNT for r in out["v1"])
        assert out["winner"][0]["crps_forecast"] != out["v1"][0]["crps_forecast"]


def test_the_dry_run_compares_every_unit_with_its_saved_development_futures(
    tmp_path: Path,
) -> None:
    from eval import v2_dev

    conn = account(tmp_path, [])
    days = [date(2026, 5, 4), date(2026, 6, 1)]
    frozen = {"variant": "F+d", "walk_share": 0.3, "own_rate": False}
    saved = tmp_path / "saved.npz"
    recs, raws, walks = [], {k: [] for k in v2_dev.RAW}, []
    for d in days:
        rec, paths, walk = v2_dev._origin(conn, ACCOUNT, d, "SAL")
        recs.append(rec)
        walks.append(walk)
        for k in v2_dev.RAW:
            raws[k].append(paths[k])
    v2_dev._save(saved, recs, raws, walks, "test")
    assert v3_fresh._unit(conn, ACCOUNT, days, "SAL", frozen, saved, False)["matches_saved"]
    other = tmp_path / "other.npz"
    raws["F"][1] = raws["F"][1] + 1
    v2_dev._save(other, recs, raws, walks, "test")
    assert not v3_fresh._unit(conn, ACCOUNT, days, "SAL", frozen, other, False)["matches_saved"]
    missing = tmp_path / "none.npz"
    assert not v3_fresh._unit(conn, ACCOUNT, days, "SAL", frozen, missing, False)["matches_saved"]


# --- the numbers and the adopt rule ---


def _set(v1_cov: float, w_cov: float, v1_30: float, w_30: float, skill: float) -> dict:
    winner = {"coverage_all": w_cov, "coverage30": w_30, "skill_vs_v1": skill}
    return {"v1": {"coverage_all": v1_cov, "coverage30": v1_30}, "winner": winner}


def _pool(caught: float, precision: float) -> dict:
    return {"caught_rate": caught, "precision": precision}


def test_the_adopt_rule_and_its_boundaries() -> None:
    ok = {"12": _set(0.59, 0.75, 0.49, 0.60, 0.03)}
    assert v3_fresh.conditions(ok, _pool(0.9, 0.7), _pool(0.9, 0.7))["adopted"]
    cases = [
        ({"12": _set(0.59, 0.63, 0.49, 0.60, 0.03)}, "a"),  # 4 points closer, under 75
        ({"12": _set(0.59, 0.86, 0.49, 0.60, 0.03)}, "a"),  # above 85
        ({"12": _set(0.59, 0.75, 0.49, 0.48, 0.03)}, "b"),  # day 30 lower
        ({"12": _set(0.59, 0.75, 0.49, 0.60, 0.0099)}, "c"),  # under +1.0
    ]
    for per_set, cond in cases:
        out = v3_fresh.conditions(per_set, _pool(0.9, 0.7), _pool(0.9, 0.7))
        assert not out[cond]["12"] and not out["adopted"]
    # (a) also holds inside 75-85 and no further from 80 than v1 (v1 already near 80)
    near = {"12": _set(0.78, 0.81, 0.70, 0.70, 0.010)}  # (b) tie passes, (c) 0.010 passes
    out = v3_fresh.conditions(near, _pool(0.9, 0.7), _pool(0.9, 0.7))
    assert out["a"]["12"] and out["b"]["12"] and out["c"]["12"] and out["adopted"]
    # (d): at most 3 points below, pooled
    assert v3_fresh.conditions(ok, _pool(0.9, 0.7), _pool(0.87, 0.67))["adopted"]
    out = v3_fresh.conditions(ok, _pool(0.9, 0.7), _pool(0.869, 0.7))
    assert not out["d"]["caught"] and not out["adopted"]
    out = v3_fresh.conditions(ok, _pool(0.9, 0.7), _pool(0.9, 0.669))
    assert not out["d"]["precision"] and not out["adopted"]


def test_alerts_are_pooled_by_adding_counts_then_one_rate() -> None:
    parts = [{"shortfall_episodes": 52, "caught_on": 47, "caught": 25, "alert_episodes": 29,
              "false_alerts": 7},
             {"shortfall_episodes": 283, "caught_on": 238, "caught": 174, "alert_episodes": 579,
              "false_alerts": 380}]  # fmt: skip
    p = v3_fresh.pooled(parts)
    assert p["caught_on"] == 285 and p["shortfall_episodes"] == 335
    assert p["caught_rate"] == pytest.approx(285 / 335)
    assert p["precision"] == pytest.approx((608 - 387) / 608)


def _rec(unit: str, k: int, logic: int = 3, futures: int = 500) -> dict:
    return {"unit": unit, "persona": unit, "origin": f"o{k}", "futures": futures, "logic": logic,
            "crps_forecast": [1.0] * 30, "crps_stays": [1.0] * 30, "p10": [0] * 30,
            "p50": [0] * 30, "p90": [0] * 30, "realized": [0] * 30,
            "shortfall_probability": 0.0, "median_lowest_cents": 0, "walk": None}  # fmt: skip


def _units(n: int, origins: int = 40, **kw: object) -> list[dict]:
    return [{"unit": f"u{i}", "v1": [_rec(f"u{i}", k, **kw) for k in range(origins)],  # type: ignore[arg-type]
             "winner": [_rec(f"u{i}", k, **kw) for k in range(origins)],  # type: ignore[arg-type]
             "equivalent": True, "fingerprint_ok": True, "futures_ok": True}
            for i in range(n)]  # fmt: skip


def test_void_rules_name_counts_only() -> None:
    good = {"12": _units(10), "long": _units(10), "berka": _units(200)}
    assert v3_fresh.void_problems(good, "c", "c") == []
    assert v3_fresh.void_problems(good, "c", "d")  # code changed
    assert v3_fresh.void_problems(good, "c", "c", berka_locked=False)
    for change in ({"12": _units(9)}, {"long": _units(10, origins=39)},
                   {"berka": _units(200, logic=2)}, {"12": _units(10, futures=499)}):  # fmt: skip
        assert v3_fresh.void_problems({**good, **change}, "c", "c")
    nan = _units(10)
    nan[0]["winner"][0]["crps_forecast"] = [float("nan")] * 30
    assert v3_fresh.void_problems({**good, "12": nan}, "c", "c")
    for key in ("equivalent", "fingerprint_ok"):
        bad = _units(10)
        bad[0][key] = False
        assert v3_fresh.void_problems({**good, "long": bad}, "c", "c")


# --- readiness: the frozen winner and its threshold ---


def _dev_ledger(root: Path, *entries: dict) -> None:
    path = root / v3_dev.LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in entries))


def _git(root: Path, *args: str) -> None:
    import subprocess

    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def _repo(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")


def test_the_frozen_winner_and_threshold_must_match_the_development_ledger(
    tmp_path: Path,
) -> None:
    _repo(tmp_path)
    assert v3_fresh.frozen_and_threshold(tmp_path)[2] == ["no frozen winner"]
    frozen = {"variant": "F+d", "walk_share": 0.4, "own_rate": False, "prereg": v3_dev.PREREG}
    scored = [{"stage": "development, cross-fitted", "variant": v, "winner": "F+d"}
              for v in ("F+d", "F+a+d")]  # fmt: skip
    path = tmp_path / v3_dev.FROZEN
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(frozen))
    _dev_ledger(tmp_path, *scored, {"stage": "development, frozen", **frozen})
    assert "the frozen file is not committed" in v3_fresh.frozen_and_threshold(tmp_path)[2]
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "frozen")
    assert v3_fresh.frozen_and_threshold(tmp_path)[1] is None  # not re-picked yet
    picked = {"stage": "development, threshold re-picked", "variant": "F+d", "walk_share": 0.4,
              "threshold": 0.35}  # fmt: skip
    _dev_ledger(tmp_path, *scored, {"stage": "development, frozen", **frozen}, picked)
    got, threshold, reasons = v3_fresh.frozen_and_threshold(tmp_path)
    assert got == frozen and threshold == 0.35 and reasons == []
    other = [{**e, "winner": "F+a+d"} for e in scored]
    _dev_ledger(tmp_path, *other, {"stage": "development, frozen", **frozen}, picked)
    assert (
        "the frozen variant is not the development stage's winner"
        in (v3_fresh.frozen_and_threshold(tmp_path)[2])
    )
    _dev_ledger(tmp_path, *scored, {"stage": "development, frozen", **frozen}, picked)
    path.write_text(json.dumps({**frozen, "walk_share": 0.3}))
    assert v3_fresh.frozen_and_threshold(tmp_path)[2]  # edited after freezing


def test_a_completed_run_in_the_ledgers_history_or_an_uncommitted_ledger_is_refused(
    tmp_path: Path,
) -> None:
    _repo(tmp_path)
    ledger = tmp_path / v3_fresh.LEDGER
    ledger.parent.mkdir(parents=True)
    ledger.write_text(json.dumps({"status": "started"}) + "\n")
    assert "the ledger is not committed: commit every attempt before the next" in (
        v3_fresh.refusals(tmp_path)
    )
    ledger.write_text(json.dumps({"status": "completed"}) + "\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "done")
    ledger.write_text("")
    _git(tmp_path, "commit", "-q", "-am", "emptied")
    assert v3_fresh.completed_in_history(tmp_path)
    assert "a completed run is in the ledger's history: the fresh set is used" in (
        v3_fresh.refusals(tmp_path)
    )


def test_a_score_that_is_not_a_number_is_void() -> None:
    num = {"n_origins": 1, "coverage_all": 0.5}
    res = {"per_set": {"12": {"v1": num, "winner": {**num, "coverage_all": float("nan")}}},
           "pooled_v1": {"caught_rate": 0.9, "precision": 0.7},
           "pooled_winner": {"caught_rate": None, "precision": 0.7}}  # fmt: skip
    problems = v3_fresh.numbers_problems(res)
    assert problems == ["12: winner's coverage_all is not a number"]  # pooled None: (d) fails


def test_short_futures_and_changes_during_the_run_are_void() -> None:
    good = {"12": _units(10), "long": _units(10), "berka": _units(200)}
    assert v3_fresh.void_problems(good, "c", "c") == []
    assert v3_fresh.void_problems(good, "c", "c", clean=False)
    good["berka"][3]["futures_ok"] = False
    assert v3_fresh.void_problems(good, "c", "c")


def test_the_result_file_shows_two_decimals_so_a_near_miss_is_visible() -> None:
    num = {"n_origins": 400, "n_units": 10, "coverage_all": 0.7, "coverage30": 0.6,
           "skill_vs_walk": 0.1, "skill_vs_stays": 0.3}  # fmt: skip
    per = {s: {"v1": num, "winner": {**num, "skill_vs_v1": 0.0099}} for s in v3_fresh.SETS}
    al = {"shortfall_episodes": 10, "caught_on": 9, "caught": 5, "alert_episodes": 10,
          "false_alerts": 3}  # fmt: skip
    pool = {**al, "caught_rate": 0.9, "precision": 0.7}
    cond = {"a": dict.fromkeys(v3_fresh.SETS, True), "b": dict.fromkeys(v3_fresh.SETS, True),
            "c": dict.fromkeys(v3_fresh.SETS, False),
            "d": {"caught": True, "precision": True}, "adopted": False}  # fmt: skip
    entry = {"time": "2026-11-29T00:00:00", "code_commit": "abc1234", "prereg_commit": "def5678",
             "counted_variants": 7, "threshold": 0.4,
             "frozen": {"variant": "F+d", "walk_share": 0.4},
             "fresh": {"per_set": per, "alerts_v1": dict.fromkeys(v3_fresh.SETS, al),
                       "alerts_winner": dict.fromkeys(v3_fresh.SETS, al), "pooled_v1": pool,
                       "pooled_winner": pool, "conditions": cond}}  # fmt: skip
    text = v3_fresh.result_text(entry)
    assert "+0.99" in text and "FAIL" in text and "Not adopted" in text
    assert "precision | 70.0% (7/10)" in text and "+30.00" in text


# --- the run: ledger first, nothing fresh before the dry run passes ---


def _fake_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dry_problems: list[str],
              void: list[str]) -> list[str]:  # fmt: skip
    calls: list[str] = []
    frozen = {"variant": "F+d", "walk_share": 0.4, "own_rate": False}
    monkeypatch.setattr(v3_fresh, "refusals", lambda root: [])
    monkeypatch.setattr(v3_fresh, "frozen_and_threshold", lambda root: (frozen, 0.35, []))
    monkeypatch.setattr(v3_fresh, "context", lambda root: {"time": "2026-11-28T00:00:00+00:00",
                        "code_commit": "abc1234", "prereg_commit": "def5678",
                        "counted_variants": 7})  # fmt: skip
    monkeypatch.setattr(v3_fresh, "dev_ids", lambda: {"12": [], "long": [], "berka": []})

    def fresh_ids(attempt: object) -> dict:
        v3_fresh.check_open(attempt)  # type: ignore[arg-type]
        calls.append("fresh ids")
        return {"12": [], "long": [], "berka": []}

    monkeypatch.setattr(v3_fresh, "fresh_ids", fresh_ids)
    monkeypatch.setattr(v3_fresh, "compute", lambda ids, b, j, f, a, fresh: {})
    monkeypatch.setattr(v3_fresh, "dry_run_problems", lambda pools: dry_problems)
    monkeypatch.setattr(v3_fresh, "void_problems", lambda *a, **k: void)
    monkeypatch.setattr(v3_fresh, "berka_list_locked", lambda: True)
    monkeypatch.setattr(v3_fresh, "_code", lambda root: "abc1234")
    pool = {"caught_rate": 0.9, "precision": 0.7}
    result = {"per_set": {}, "pooled_v1": pool, "pooled_winner": pool,
              "conditions": {"adopted": False}}  # fmt: skip
    monkeypatch.setattr(v3_fresh, "results", lambda pools, t: result)
    monkeypatch.setattr(v3_fresh, "result_text", lambda entry: "RESULT\n")
    seen: list[int] = []

    def watch(*args: object, **kwargs: object) -> None:
        path = tmp_path / v3_fresh.LEDGER
        seen.append(len(path.read_text().splitlines()) if path.exists() else 0)

    monkeypatch.setattr("builtins.print", watch)
    v3_fresh.run(tmp_path, Path("berka"), 1)
    calls.append(f"prints after {seen}")
    return calls


def _statuses(root: Path) -> list[str]:
    return [json.loads(x)["status"] for x in (root / v3_fresh.LEDGER).read_text().splitlines()]


def test_a_completed_run_is_in_the_ledger_before_anything_is_shown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_run(tmp_path, monkeypatch, [], [])
    assert _statuses(tmp_path) == ["started", "dry run passed", "completed"]
    assert calls[0] == "fresh ids"
    assert (tmp_path / v3_fresh.RESULT).read_text() == "RESULT\n"
    first_print_lines = json.loads(calls[-1].removeprefix("prints after "))
    assert first_print_lines[-2] == 3  # the result is printed with the completed entry written


def test_a_dry_run_that_differs_stops_before_any_fresh_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _fake_run(tmp_path, monkeypatch, ["12: 1 units differ"], [])
    assert _statuses(tmp_path) == ["started", "stopped: the dry run differs"]
    assert "fresh ids" not in calls


def test_a_void_attempt_shows_no_number(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _fake_run(tmp_path, monkeypatch, [], ["12: 9 units, expected 10"])
    assert _statuses(tmp_path) == ["started", "dry run passed", "void"]
    assert not (tmp_path / v3_fresh.RESULT).exists()
    entry = json.loads((tmp_path / v3_fresh.LEDGER).read_text().splitlines()[-1])
    assert "fresh" not in entry


def test_a_crash_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(pools: object, t: float) -> dict:
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        _fake_run_with(tmp_path, monkeypatch, boom)
    assert _statuses(tmp_path)[-1] == "crashed"


def _fake_run_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, results: object) -> None:
    original = v3_fresh.run

    def run_with_results(root: Path, berka: Path, jobs: int) -> int:
        monkeypatch.setattr(v3_fresh, "results", results)
        return original(root, berka, jobs)

    monkeypatch.setattr(v3_fresh, "run", run_with_results)
    _fake_run(tmp_path, monkeypatch, [], [])


def test_a_refused_run_is_recorded_and_opens_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(v3_fresh, "refusals", lambda root: ["no frozen winner"])
    monkeypatch.setattr(v3_fresh, "context", lambda root: {"time": "t"})
    monkeypatch.setattr(v3_fresh, "compute", lambda *a: pytest.fail("nothing may run"))
    assert v3_fresh.run(tmp_path, Path("berka"), 1) == 2
    assert _statuses(tmp_path) == ["refused"]


def test_the_harness_refuses_an_uncommitted_or_unapproved_rule_in_a_real_repository(
    tmp_path: Path,
) -> None:
    import subprocess

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    reasons = v3_fresh.refusals(tmp_path)
    assert "the pre-registration is not committed" in reasons
    spec = tmp_path / v3_fresh.PREREG_FILE
    spec.parent.mkdir(parents=True)
    spec.write_text("# Forecaster v3: pre-registration (draft)\n")
    git("add", ".")
    git("commit", "-q", "-m", "spec")
    assert "the pre-registration is not approved" in v3_fresh.refusals(tmp_path)
    spec.write_text("# Forecaster v3: pre-registration (approved)\n")
    reasons = v3_fresh.refusals(tmp_path)
    assert "the pre-registration has changed since its commit" in reasons
    assert "tracked files have uncommitted changes" in reasons
    assert "no frozen winner" in reasons


def test_the_dry_run_problems_name_saved_differences_and_v1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(v3_fresh, "V1_DEV", {"12": (1, 0.0, 0.0)})
    units = [{"unit": "u", "v1": [], "winner": [], "equivalent": True, "matches_saved": False}]
    monkeypatch.setattr(v3_fresh, "summary_core",
                        lambda recs: {"n": 1, "coverage30": 0.0, "coverage_all": 0.0})  # fmt: skip
    problems = v3_fresh.dry_run_problems({"12": units})
    assert problems == ["12: 1 units differ from the saved development futures"]
    monkeypatch.setattr(v3_fresh, "summary_core",
                        lambda recs: {"n": 2, "coverage30": 0.0, "coverage_all": 0.0})  # fmt: skip
    units[0]["matches_saved"] = True
    assert v3_fresh.dry_run_problems({"12": units}) == [
        "12: v1 does not reproduce its development numbers"
    ]


def test_berka_accounts_are_matched_as_numbers_whether_listed_as_text_or_not() -> None:
    assert v3_fresh.berka_accounts({"berka": ["30", 4512]}) == [30, 4512]


def test_the_runs_own_ledger_lines_are_not_a_change_but_other_files_are(tmp_path: Path) -> None:
    _repo(tmp_path)
    ledger = tmp_path / v3_fresh.LEDGER
    ledger.parent.mkdir(parents=True)
    ledger.write_text(json.dumps({"status": "refused"}) + "\n")
    (tmp_path / "code.py").write_text("x = 1\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "first attempt committed")
    with ledger.open("a") as f:  # the next attempt appends as it runs
        f.write(json.dumps({"status": "started"}) + "\n")
    assert v3_fresh._clean(tmp_path)
    (tmp_path / "code.py").write_text("x = 2\n")
    assert not v3_fresh._clean(tmp_path)


def test_slice_is_refused_with_run_and_must_be_positive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(v3_fresh, "run", lambda *a: pytest.fail("run must not start"))
    monkeypatch.setattr(v3_fresh, "dry_run", lambda *a: pytest.fail("dry run must not start"))
    for argv in (["run", "--slice", "2", "2", "--berka", "b"],
                 ["dry-run", "--slice", "0", "3", "--berka", "b"],
                 ["run"]):  # fmt: skip
        with pytest.raises(SystemExit):
            v3_fresh.main(argv)


def test_check_prints_the_refusals_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(v3_fresh, "refusals", lambda root: ["no frozen winner"])
    assert v3_fresh.main(["check"]) == 2
    monkeypatch.setattr(v3_fresh, "refusals", lambda root: [])
    assert v3_fresh.main(["check"]) == 0
    assert not (tmp_path / v3_fresh.LEDGER).exists()


def test_a_slice_dry_run_never_reads_fresh_ids_nor_writes_the_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frozen = {"variant": "F+d", "walk_share": 0.4, "own_rate": False}
    monkeypatch.setattr(v3_fresh, "frozen_and_threshold", lambda root: (frozen, 0.4, []))
    monkeypatch.setattr(v3_fresh, "dev_ids", lambda: {"12": ["a", "b", "c"],
                        "long": ["d", "e", "f"], "berka": ["1", "2", "3"]})  # fmt: skip
    seen: list[dict] = []

    def compute(ids: dict, b: Path, j: int, f: dict, attempt: object, fresh: bool) -> dict:
        assert attempt is None and fresh is False
        seen.append(ids)
        units = {s: [{**u, "matches_saved": True} for u in _units(len(ids[s]))] for s in ids}
        return units

    monkeypatch.setattr(v3_fresh, "compute", compute)
    monkeypatch.setattr(v3_fresh, "fresh_ids", lambda a: pytest.fail("no fresh id"))
    monkeypatch.setattr(v3_fresh, "append", lambda *a: pytest.fail("no ledger line"))
    monkeypatch.setattr(v3_fresh, "_code", lambda root: "c")
    monkeypatch.setattr(v3_fresh, "_clean", lambda root: True)
    pool = {"caught_rate": 0.9, "precision": 0.7}
    monkeypatch.setattr(v3_fresh, "results", lambda pools, t: {
        "per_set": {}, "pooled_v1": pool, "pooled_winner": pool, "conditions": {}})  # fmt: skip
    monkeypatch.setattr(v3_fresh, "result_text", lambda entry: "x\n")
    monkeypatch.setattr(v3_fresh, "summary_core", lambda recs: {
        "n": 0, "coverage30": 0.0, "coverage_all": 0.0})  # fmt: skip
    assert v3_fresh.dry_run(tmp_path, Path("b"), 1, (2, 1)) == 0
    assert seen == [{"12": ["a", "b"], "long": ["d", "e"], "berka": ["1"]}]
    assert not (tmp_path / v3_fresh.LEDGER).exists()


def test_the_pre_registration_must_be_the_approved_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    _repo(tmp_path)
    spec = tmp_path / v3_fresh.PREREG_FILE
    spec.parent.mkdir(parents=True)
    spec.write_text("# Forecaster v3: pre-registration (approved, 2026-11-28)\r\nrule\r\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "approved")
    approved = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"],
                              capture_output=True, text=True).stdout.strip()  # fmt: skip
    monkeypatch.setattr(v3_fresh, "APPROVED", approved)
    pin = f"the pre-registration is not the version approved in {approved}"
    assert pin not in v3_fresh.refusals(tmp_path)
    spec.write_text("# Forecaster v3: pre-registration (approved, 2026-11-28)\r\nlooser\r\n")
    _git(tmp_path, "commit", "-q", "-am", "relaxed later")
    assert pin in v3_fresh.refusals(tmp_path)


def test_no_dips_or_no_alerts_pooled_is_not_void() -> None:
    num = {"n_origins": 1, "coverage_all": 0.5}
    res = {"per_set": {"12": {"v1": num, "winner": num}},
           "pooled_v1": {"caught_rate": None, "precision": None},
           "pooled_winner": {"caught_rate": float("nan"), "precision": None}}  # fmt: skip
    assert v3_fresh.numbers_problems(res) == ["pooled_winner's caught_rate is not a number"]
