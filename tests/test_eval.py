"""v1 pack C: evaluation tools on synthetic recordings (no camera, no real person)."""

import pytest
from v1_helpers import run_card

from coach.eval import counting, prescription, report, safety
from coach.eval import gt as gtm
from coach.eval.common import default_gt, sessions_root
from coach.eval.replay import replay


@pytest.fixture(scope="module")
def recs(tmp_path_factory):
    """Two synthetic recordings: pu_std with one sag rep, sq_std clean. Module-scoped (slow)."""
    import os
    d = tmp_path_factory.mktemp("eval_data")
    old = os.environ.get("COACH_DATA_DIR")
    os.environ["COACH_DATA_DIR"] = str(d)
    try:
        s1, _ = run_card("pu_std", cli=["source.synthetic.sag_events=[[6.0,2.0,18.0]]",
                                        "session.condition=sag"], seconds=14)
        s2, _ = run_card("sq_std", seconds=16)
    finally:
        if old is None:
            os.environ.pop("COACH_DATA_DIR")
        else:
            os.environ["COACH_DATA_DIR"] = old
    root = d / "sessions"
    names = sorted(p.name for p in root.iterdir())
    return root, names, (s1, s2)


def test_gt_roundtrip(tmp_path):
    p = tmp_path / "gt.csv"
    r = gtm.GTRow("x", card="pu_std", true_attempted=5, true_valid=3,
                  faults=gtm.parse_faults("2:pu_sag;4:PU_SAG"), knobs=gtm.parse_knobs("incline=22.5"))
    gtm.save(p, [r])
    back = gtm.load(p)[0]
    assert back.faults == {2: {"PU_SAG"}, 4: {"PU_SAG"}} and back.knobs == {"incline": 22.5}
    assert back.true_valid == 3 and back.has_counts


def test_template_fills_card_and_condition(recs, tmp_path):
    root, names, _ = recs
    rows = gtm.template(tmp_path / "gt.csv", root, since="2000")
    assert [r.session for r in rows] == names
    pu = next(r for r in rows if "pushup" in r.session)
    assert pu.card == "pu_std" and pu.condition == "sag" and not pu.has_counts
    gtm.template(tmp_path / "gt.csv", root)            # idempotent, never overwrites filled rows
    assert len(gtm.load(tmp_path / "gt.csv")) == 2


def test_replay_reproduces_live_with_card(recs):
    root, names, (s1, s2) = recs
    for n, live in zip(names, (s1, s2), strict=True):
        rp = replay(root / n)
        assert rp["variation"] == live["variation"]          # the card is re-applied (golden gap fixed)
        assert (rp["reps_valid"], rp["reps_attempted"]) == (live["reps_valid"], live["reps_attempted"])


def test_full_report(recs, tmp_path):
    root, names, (s1, s2) = recs
    gt = tmp_path / "gt.csv"
    gtm.template(gt, root)
    rows = gtm.load(gt)
    for r in rows:
        if "pushup" in r.session:
            r.true_attempted, r.true_valid, r.faults = 4, 3, {2: {"PU_SAG"}}
            r.knobs = {"incline": 0.0}
        else:
            r.true_attempted, r.true_valid = s2["reps_attempted"], s2["reps_valid"]
    gtm.save(gt, rows)
    out = tmp_path / "eval"
    c = counting.evaluate(rows, root, out=out)
    assert c["overall"]["n"] == 2 and c["overall"]["exact_valid"] == 1.0
    assert (out / "figs").exists() and list((out / "figs").glob("*_rom.png"))
    s = safety.evaluate(rows, root, out=out)
    assert s["by_code"]["PU_SAG"] == {"tp": 1, "fp": 0, "fn": 0, "precision": 1.0, "recall": 1.0}
    p = prescription.evaluate(rows, root, out=out)
    assert p["ready_rate"] == 1.0 and p["by_knob"]["incline"]["within_tol"] == 1.0
    md = tmp_path / "MVP_REPORT.md"
    report.build(gt, root, out=out, report=md, figures=False)
    text = md.read_text(encoding="utf-8")
    assert "## Summary against the mentor promises" in text and "⟨TBD⟩" in text    # latency/listeners blank
    assert "| Counting | exact valid count per set | ≥ 0.8 | 1.0 |" in text


def test_junit_summary(tmp_path):
    p = tmp_path / "j.xml"
    p.write_text('<testsuites><testsuite tests="5" failures="1" errors="0" skipped="2" time="1.5"/></testsuites>')
    assert report.junit_summary(p) == {"tests": 5, "failures": 1, "errors": 0, "skipped": 2, "time_s": 1.5}


def test_default_paths_follow_data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    assert default_gt().as_posix().endswith("docs/mvp/ground_truth.csv")
    assert sessions_root() == tmp_path / "sessions"


def test_cli_gt_set_and_replay(recs, tmp_path, capsys):
    import importlib.util

    from coach.core.paths import REPO_ROOT
    spec = importlib.util.spec_from_file_location("evalcli", REPO_ROOT / "tools" / "eval.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    root, names, _ = recs
    gt = tmp_path / "gt.csv"
    assert m.main(["--gt", str(gt), "--sessions", str(root), "gt-set", names[0], "--attempted", "4",
                   "--valid", "3", "--faults", "2:PU_SAG"]) == 0
    assert gtm.load(gt)[0].faults == {2: {"PU_SAG"}}
    assert m.main(["--sessions", str(root), "replay", names[0]]) == 0
    assert "replay : 3/4" in capsys.readouterr().out


def test_legacy_day2_header(tmp_path):
    p = tmp_path / "gt.csv"
    p.write_text("session,card,condition,my_count_valid,my_count_attempted,my_error_reps,note\n"
                 's1,pu_std,error:PU_SAG+K3,4,8,"3,6",demo\n'
                 "s2,sq_wide,error:K2,8,8,,\n", encoding="utf-8")
    a, b = gtm.load(p)
    assert (a.true_valid, a.true_attempted, a.notes) == (4, 8, "demo")
    assert a.faults == {3: {"PU_SAG"}, 6: {"PU_SAG"}} and b.faults == {}
    assert gtm.condition_codes("error:K1+PU_SAG") == {"PU_SAG"}
    gtm.save(p, [a, b])
    assert p.read_text(encoding="utf-8-sig").splitlines()[0] == ",".join(gtm.COLS)
