"""v4 V1：tools/validate_cards.py 在合成錄檔上（不需要鏡頭與真人）。"""

import importlib.util
import os
import shutil
import sys
from pathlib import Path

import pytest
from v1_helpers import run_card

from coach.core.paths import REPO_ROOT
from coach.eval import gt as gtm
from coach.eval.replay import replay

spec = importlib.util.spec_from_file_location("validate_cards", REPO_ROOT / "tools" / "validate_cards.py")
vc = importlib.util.module_from_spec(spec)
sys.modules["validate_cards"] = vc                      # dataclass 需要找得到自己的模組
spec.loader.exec_module(vc)

CASES = {"good": ("lr_double", [], 14), "shallow": ("lr_double", ["source.synthetic.squat_depths=[0.8]"], 14),
         "burpee": ("bu_std", ["source.synthetic.period_s=4.6"], 18), "empty": ("lr_single", [], 0.001),
         "ungraded": ("jj_std", ["source.synthetic.period_s=1.5"], 8)}


@pytest.fixture(scope="module")
def recs(tmp_path_factory):
    d = tmp_path_factory.mktemp("vrec")
    old = os.environ.get("COACH_DATA_DIR")
    os.environ["COACH_DATA_DIR"] = str(d)
    root, names, summ = d / "sessions", {}, {}
    try:
        for k, (card, cli, seconds) in CASES.items():
            before = set(root.iterdir()) if root.is_dir() else set()
            summ[k], _ = run_card(card, cli=["recording.save_video=false", *cli], seconds=seconds)
            names[k] = (set(root.iterdir()) - before).pop().name
    finally:
        if old is None:
            os.environ.pop("COACH_DATA_DIR")
        else:
            os.environ["COACH_DATA_DIR"] = old
    return root, names, summ


def truth(tmp_path, names, **kw):
    rows = [gtm.GTRow(names[k], card=CASES[k][0], condition=c, true_attempted=a, true_valid=v)
            for k, (c, a, v) in kw.items()]
    gtm.save(tmp_path / "gt.csv", rows)
    return tmp_path / "gt.csv"


def run(tmp_path, root, gt, *args):
    out = tmp_path / "report.md"
    assert vc.main(["--since", "2000", "--gt", str(gt), "--sessions", str(root), "--out", str(out), *args]) == 0
    return out.read_text("utf-8") if out.exists() else None


def test_zero_frame_recording_is_not_recorded_not_a_failure(recs, tmp_path, capsys):
    root, names, _ = recs
    gt = truth(tmp_path, names, empty=("normal", 5, 5))                      # 就算填了真值也一樣
    assert run(tmp_path, root, gt, "--status") is None                       # --status 不寫報告
    said = capsys.readouterr().out
    assert f"[沒錄到] {names['empty']}" in said
    assert f"gt-set {names['ungraded']} --attempted 5" in said and f"gt-set {names['empty']}" not in said
    md = run(tmp_path, root, gt, "--cards", "lr_single")
    assert "沒錄到（0 幀）" in md and "| `lr_single` | 還沒有 | 還沒有 | **資料不足** |" in md


def test_pass_and_fail_with_sweep(recs, tmp_path):
    root, names, summ = recs
    n, m = summ["good"]["reps_attempted"], summ["shallow"]["reps_attempted"]
    assert summ["good"]["reps_valid"] == n >= 4 and summ["shallow"]["reps_valid"] == 0 and m >= 3
    good = truth(tmp_path, names, good=("normal", n, n), shallow=("half", m, 0))
    md = run(tmp_path, root, good, "--cards", "lr_double", "--sweep")
    assert f"| `lr_double` | {n}/{n} | 0/{m} | **通過** |" in md and "門檻掃描" not in md
    assert f"（`HALF_REP`）×{m}" in md
    # 真值說「淺的那段也該算」→ 沒過；掃描要找到放寬 bottom_enter 的範圍，而且不改任何檔案
    recs2 = vc.collect(gtm.load(good), root, ["lr_double"], "2000")
    vc.score_all(recs2, root, log=lambda s: None)
    shallow = next(r for r in recs2 if r.role == "wrong")
    shallow.valid = m
    fake = vc.Rec("none", "lr_double", attempted=5, valid=0, trace=vc.Trace(
        {"reps_valid": 0, "reps_attempted": 0, "reps": []}, [], [], shallow.trace.fsm_cfg, True, (0, 1)))
    assert vc.verdict([*recs2, fake])["result"] == "未通過"
    lowest = max(p["rom_min"] for p in shallow.trace.summary["reps"])
    s = {x["name"]: x for x in vc.sweep([*recs2, fake])}
    assert 110 < lowest < 125                                                # 比門檻淺一點，在掃描範圍內
    assert s["bottom_enter"]["range"][0] >= lowest - 1 and s["bottom_enter"]["errors"] == 0
    assert not s["bottom_enter"]["keep"] and s["min_ecc_s"]["range"] is None


def test_sweep_uses_the_same_state_machine_as_replay(recs):
    root, names, _ = recs
    t = vc.trace(root / names["good"])
    again = replay(root / names["good"])
    assert (t.summary["reps_valid"], t.summary["reps_attempted"]) == (again["reps_valid"], again["reps_attempted"])
    assert vc.run_fsm(t, t.fsm_cfg) == (again["reps_valid"], again["reps_attempted"])
    assert t.phi and t.calls


def test_errors_in_two_recordings_do_not_cancel_out():
    def rec(valid, true):
        return vc.Rec("x", "lr_double", attempted=true, valid=true, trace=vc.Trace(
            {"reps_valid": valid}, [], [], None, True, (0, 1)))
    v = vc.verdict([rec(7, 5), rec(3, 5)])
    assert v["detected"] == v["true"] == 10 and v["miss"] == 4 and v["ok_correct"] is False
    assert v["result"] == "資料不足"                                          # 還沒有「做錯」的錄檔


def test_interval_prefers_the_longest_error_free_run():
    r = vc._interval([(100, 0), (101, 1), (102, 0), (103, 0), (104, 0), (107, 0)], now=90)
    assert r["range"] == (102, 104) and r["suggest"] == 103 and r["margin"] == 1 and r["keep"] is False
    assert vc._interval([], 1) == {"range": None}


def test_unusable_recordings_are_named(recs, tmp_path):
    root, names, _ = recs
    copy = tmp_path / "sessions"
    for k in ("good", "shallow"):
        shutil.copytree(root / names[k], copy / names[k])
    (copy / names["good"] / "tier1.npz").write_bytes(b"broken")
    gt = truth(tmp_path, names, good=("normal", 5, 5), burpee=("normal", 3, 3))
    got = {r.session: r.problem for r in vc.collect(gtm.load(gt), copy, ["lr_double", "bu_std"], "2000")}
    assert got == {names["good"]: vc.UNREADABLE, names["shallow"]: vc.NO_TRUTH, names["burpee"]: vc.MISSING}


def test_setup_never_passed_is_reported_separately(recs, tmp_path, monkeypatch):
    root, names, summ = recs
    real = vc.trace

    def trace(d: Path):
        t = real(d)
        t.summary["setup_passed_at"] = None
        return t

    monkeypatch.setattr(vc, "trace", trace)
    md = run(tmp_path, root, truth(tmp_path, names, burpee=("normal", 3, 3)), "--cards", "bu_std")
    assert vc.NO_SETUP in md and "**資料不足**" in md


def test_burpee_report_has_no_angle_sweep(recs, tmp_path):
    root, names, summ = recs
    n = summ["burpee"]["reps_attempted"]
    md = run(tmp_path, root, truth(tmp_path, names, burpee=("normal", n, n)), "--cards", "bu_std", "--sweep")
    assert f"{summ['burpee']['reps_valid']}/{n}" in md and "engine/burpee.py" in md


def test_unknown_card_is_an_error(tmp_path):
    for c in ("nope", "pl_std", ","):
        with pytest.raises(SystemExit):
            vc.main(["--cards", c, "--status", "--sessions", str(tmp_path)])
