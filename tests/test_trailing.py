"""BG1 開合跳逾時的說法、BG2 結束時離開鏡頭的那一下。"""

import json
import time
from html import unescape
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.app.explain_text import card, describe
from coach.app.session import drop_trailing
from coach.engine.explain import explain
from coach.engine.fsm import RepResult
from coach.eval.counting import live_attempted
from coach.recording import insights
from coach.web import coach_analysis as ca
from coach.web.app import create_app


@pytest.fixture(autouse=True)
def zh():
    i18n.set_lang("zh_TW")
    yield
    i18n.set_lang("zh_TW")


# ─────────────── BG1 ───────────────
@pytest.mark.parametrize("signal,said", [("jack_standard", "雙腳併攏、雙手放下"), ("jack_step", "雙腳併攏、雙手放下"),
                                         ("jack_cross", "雙腳交叉"), ("knee_angle", "超過 10.0 秒")])
def test_jack_timeout_says_what_to_do(signal, said):
    r = RepResult(1, False, ("TIMEOUT",), 0., 10.1, 5., 30., 170., 1., 1., 1.)
    e = explain(r, NS(signal=signal, max_rep_s=10.0, bottom_enter=60., top_enter=160.))
    assert r.reasons == ("TIMEOUT",) and e.findings[0].code == "TIMEOUT"          # 原因碼不變
    assert said in describe(e.findings[0]) and said in card(e.as_dict())["text"]
    i18n.set_lang("en")
    assert ("start position" in describe(e.findings[0])) == signal.startswith("jack")


def test_short_name_only_changes_for_jacks():
    assert i18n.reason("TIMEOUT", "jack") == "沒有收回到起始姿勢"
    assert i18n.reason("TIMEOUT", "squat") == i18n.reason("TIMEOUT") == "逾時"
    s = dict(exercise="jack", reps_valid=0, reps_attempted=1, invalid_reasons={"TIMEOUT": 1})
    assert ca.report(s, [])[1][0]["evidence"].startswith("沒有收回到起始姿勢")


# ─────────────── BG2 ───────────────
def rep(i, *reasons, t_end):
    return dict(index=i, valid=not reasons, reasons=list(reasons), t_start=t_end - 2, t_end=t_end, rom_min=80., rom_max=170., ecc_s=1.)


def summ(*reps):
    counts = {}
    for r in reps:
        for x in r["reasons"]:
            counts[x] = counts.get(x, 0) + 1
    return dict(exercise="squat", source="camera", reps=list(reps), reps_valid=sum(r["valid"] for r in reps),
                reps_attempted=len(reps), invalid_reasons=counts)


def test_last_lost_tracking_is_not_an_attempt():
    s = summ(rep(1, t_end=5), rep(2, "LOST_TRACKING", t_end=9), rep(3, "LOST_TRACKING", t_end=14))
    drop_trailing(s, 16.0, 3.0)
    assert (s["reps_valid"], s["reps_attempted"], s["trailing"]) == (1, 2, 3)
    assert s["invalid_reasons"] == {"LOST_TRACKING": 1}                           # 中間那一下照算
    assert [r.get("trailing") for r in s["reps"]] == [None, None, True]
    assert live_attempted(s) == 3                                                 # 重播仍然是 3
    facts, tips = ca.report(s | {"reps": [{**r, "trailing": None} for r in s["reps"]]}, [])
    assert "做了 2 下" in facts[0] and "1 下無效" in tips[0]["evidence"]


@pytest.mark.parametrize("last,t,within", [
    (rep(2, "LOST_TRACKING", t_end=9), 12.5, 3.0),       # 太久以前
    (rep(2, "HALF_REP", t_end=9), 10.0, 3.0), (rep(2, t_end=9), 10.0, 3.0),
    (rep(2, "LOST_TRACKING", t_end=9), 10.0, 0.0)])      # 關閉
def test_other_last_reps_stay(last, t, within):
    s = summ(rep(1, t_end=5), last)
    before = json.dumps(s)
    drop_trailing(s, t, within)
    assert json.dumps(s) == before
    drop_trailing(summ(), t, within)


@pytest.mark.parametrize("target", [None, 5])
def test_stop_button_marks_it_in_the_page_but_not_in_the_log(tmp_path, monkeypatch, target):
    from coach.app.session import SetSession
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False, cli=["web.synthetic_seconds=300"])
    # 真的跑一組，在第三下途中把訊號拿掉，等引擎自己判定追蹤中斷，再按結束
    step, seen = SetSession.step, {}

    def leaving(self, st, *args):
        if self.state == "counting" and self.fsm.reps_attempted >= 2 and self.fsm.phase.value in ("BOTTOM", "ASCEND"):
            seen["gone"] = True
        if seen.get("gone"):
            st.features.clear()
            time.sleep(.02)
        tick = step(self, st, *args)
        if any(e.kind == "rep" and "LOST_TRACKING" in e.rep.reasons for e in tick.events):
            seen["lost"] = True
            svc._stop.set()
        return tick
    monkeypatch.setattr(SetSession, "step", leaving)
    extra = ["session.side_only_squat=true", "recording.enabled=true", "recording.save_video=false"]
    svc.start("sq_std", source="synthetic", extra_cli=[*extra, *([f"session.target_reps={target}"] if target else [])])
    s = svc.wait(20) or svc.stop()
    assert seen.get("lost"), svc.last_error
    logged = [json.loads(x) for x in (svc.data_dir / "sessions" / svc.current_id / "events.jsonl").read_text("utf-8").splitlines()]
    reps = [e["rep"] for e in logged if e["kind"] == "rep"]
    assert reps[-1]["reasons"] == ["LOST_TRACKING"] and "trailing" not in reps[-1]
    page = unescape(TestClient(create_app(svc), base_url="http://127.0.0.1").get("/summary/" + svc.current_id).text)
    if target:                                           # 課表的組：照原本的算法
        assert "trailing" not in s and s["reps_attempted"] == len(reps) and "結束時離開" not in page
        return
    assert s["trailing"] == reps[-1]["index"] and s["reps_attempted"] == len(reps) - 1 and "LOST_TRACKING" not in s["invalid_reasons"]
    assert 'id="trailing"' in page and "<td>結束時離開</td>" in page
    out = insights.analyze(svc.data_dir / "sessions", svc.current_id)
    assert len(out["reps"]) == len(reps) and not any("in frame" in a for a in out["advice"])
