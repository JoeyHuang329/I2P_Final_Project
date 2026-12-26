"""v4 A2：一組的目標。只看有效下數、達標一次、等語音播完再結束；沒設目標時什麼都不變。"""

import json
import time

import numpy as np
import pytest

from coach import i18n
from coach.app.engine_service import EngineService
from coach.app.pipeline import Tier1Pipeline
from coach.app.session import CueRequest, SetSession
from coach.audio.engine import AudioEngine
from coach.core.config import ConfigError, load_config
from coach.engine.set_control import CODE, SetController
from coach.perception.tier1.synthetic_backend import SyntheticBackend
from coach.source.synthetic import SyntheticSource

CUES = ("cue_count_3", "cue_count_2", "cue_count_1", "cue_hold_almost", "cue_target_hit", "cue_rest_over",
        "cue_session_done")


def said(c, values):
    out = []
    for t, v in enumerate(values):
        ev, cues = c.update(float(t), v)
        out += [e.kind for e in ev] + cues
    return out


def test_countdown_and_one_target_event():
    c = SetController(5, "reps")
    assert said(c, [0, 0, 1, 2, 2, 3, 4, 5, 5, 6]) == [
        "cue_count_3", "cue_count_2", "cue_count_1", "target_reached", "cue_target_hit"]
    assert c.reached_at == 7.0 and c.as_dict() == {"value": 5, "unit": "reps", "left": 0, "reached": True}


def test_small_targets_do_not_count_down_before_the_first_rep():
    assert said(SetController(3, "reps"), [0, 1]) == ["cue_count_2"]
    assert said(SetController(1, "reps"), [0, 1]) == ["target_reached", "cue_target_hit"]


def test_hold_target_uses_effective_seconds():
    c = SetController(10, "seconds")
    assert said(c, list(np.arange(0, 10.2, 0.1))) == ["cue_hold_almost", "target_reached", "cue_target_hit"]
    assert "cue_hold_almost" not in said(SetController(8, "seconds"), list(np.arange(0, 8.2, 0.1)))


def run_set(*cli, ex="squat"):
    cfg = load_config(profile="synthetic", cli=[
        f"session.exercise={ex}", "source.synthetic.seconds=22", "source.synthetic.noise_px=0",
        "source.synthetic.squat_depths=[1.0,0.45,1.0]", "recording.enabled=false", *cli])
    pipe, s = Tier1Pipeline(cfg, SyntheticBackend()), SetSession(cfg)
    ticks = [(st.raw.ts, s.step(st)) for st in map(pipe.step, SyntheticSource(cfg.source, exercise=ex))]
    return s, ticks


def test_only_valid_reps_count_toward_the_target():
    s, ticks = run_set("session.target_reps=3")
    hit = next(e.t for _, k in ticks for e in k.events if e.kind == "target_reached")
    reps = [e.rep for _, k in ticks for e in k.events if e.kind == "rep"]
    before = [r for r in reps if r.t_end <= hit]
    assert sum(r.valid for r in before) == 3 and any(not r.valid for r in before) and before[-1].valid


def test_without_a_target_nothing_changes():
    free, a = run_set()
    goal, b = run_set("session.target_reps=2")
    assert free.control is None
    strip = lambda ticks: [[e.as_dict() for e in k.events if e.kind != "target_reached"] for _, k in ticks]   # noqa: E731
    assert strip(a) == strip(b)                                               # 計數與事件逐幀相同
    assert not {c.cue_id for _, k in a for c in k.cues} & set(CUES)


def test_wrong_kind_of_target_is_an_error():
    with pytest.raises(ValueError, match="target_reps"):
        run_set("session.target_hold_s=10")
    with pytest.raises(ValueError, match="target_hold_s"):
        run_set("session.target_reps=5", ex="plank")
    with pytest.raises(ConfigError):
        load_config(cli=["session.target_reps=0"])


# ─────────────── 引擎：什麼時候結束 ───────────────
def make(tmp_path, monkeypatch, *cli):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    return EngineService(profile="synthetic", realtime=False, audio=False,
                         cli=["web.synthetic_seconds=60", *cli])


def test_engine_stops_at_the_target_and_reports_it(tmp_path, monkeypatch):
    svc = make(tmp_path, monkeypatch)
    q = svc.subscribe()
    svc.start("pu_std", source="synthetic", extra_cli=["session.target_reps=3"])
    s = svc.wait(60)
    assert s["reps_valid"] == 3 and s["target"] == {"value": 3, "unit": "reps", "left": 0, "reached": True}
    ticks = [e for e in list(q.queue) if e["type"] == "tick"]
    assert ticks[-1]["target"]["left"] == 0 and ticks[-1]["valid"] == 3       # 最後的數字有送到頁面
    svc.start("pu_std", source="synthetic", extra_cli=["session.target_reps=90"])
    time.sleep(0.5)
    assert svc.stop()["target"]["reached"] is False


def test_no_target_leaves_no_trace_in_the_summary(tmp_path, monkeypatch):
    svc = make(tmp_path, monkeypatch, "web.synthetic_seconds=8")
    q = svc.subscribe()
    svc.start("pu_std", source="synthetic")
    assert "target" not in svc.wait(60)
    assert not [e for e in list(q.queue) if "target" in e or e["type"] == "plan"]


@pytest.mark.parametrize("speech,most", [(0.6, 3.0), (None, 0.5)])
def test_set_ends_after_the_voice_but_never_waits_forever(tmp_path, monkeypatch, speech, most):
    """speech=None：音效裝置卡住，永遠播不完 → 由上限結束。"""
    asked = {}
    real = AudioEngine.request

    def request(self, req, now=None):
        if req.cue_id == "cue_target_hit":
            asked["t"] = time.monotonic()
        return real(self, req, now)

    monkeypatch.setattr(AudioEngine, "request", request)
    monkeypatch.setattr(AudioEngine, "busy", property(
        lambda self: "t" in asked and (speech is None or time.monotonic() - asked["t"] < speech)))
    svc = make(tmp_path, monkeypatch, "web.synthetic_seconds=600")
    svc.start("pu_std", source="synthetic", extra_cli=["session.target_reps=1", f"session.finish_max_s={most}"])
    s = svc.wait(60)
    took = time.monotonic() - asked["t"]
    assert s["target"]["reached"]
    assert (speech or most) - 0.05 <= took < (speech or most) + 1.5


# ─────────────── 語音 ───────────────
def test_new_cues_are_bilingual_and_optional(tmp_path):
    for lang in ("zh_TW", "en"):
        for c in CUES:
            assert i18n.cues(lang)[c]["text"] and i18n.cues(lang)[c]["track"] == "cognitive"
    a = AudioEngine(load_config(cli=["audio.backend='null'"]).audio, tmp_path).start()       # 還沒合成
    for c in CUES:
        rec = a.request(CueRequest(c, "cognitive", CODE, 0.0, 0.0))
        assert rec["outcome"] == "null" and rec["full_voice"] is False
    assert not a.busy


class _Stream:
    def __init__(self, cb, sr, block, ch):
        self.cb, self.block = cb, block

    def start(self): ...
    def stop(self): ...
    def close(self): ...

    def pump(self, n):
        for _ in range(n):
            self.cb(np.zeros((self.block, 1), np.float32), self.block, None, None)


def test_countdown_never_pushes_out_a_queued_safety_cue(tmp_path):
    a = AudioEngine(load_config().audio, tmp_path, stream_factory=_Stream).start()
    ask = lambda c, lv, code: a.request(CueRequest(c, lv, code, 0.0, 0.0))    # noqa: E731
    ask("cue_pu_sag", "L0", "PU_SAG")
    ask("cue_sq_valgus", "L0", "SQ_VALGUS")                                    # 排隊中
    assert ask("cue_count_2", "cognitive", CODE)["outcome"] == "dropped" and a.busy
    a._stream.pump(200)
    assert [e["cue_id"] for e in a.poll_events() if e["outcome"] == "played"] == ["cue_pu_sag", "cue_sq_valgus"]
    assert not a.busy
    ask("cue_count_1", "cognitive", CODE)
    ask("cue_pl_sag", "L0", "PL_SAG")                                          # 安全提示立刻打斷報數
    assert a._reflex.rec["cue_id"] == "cue_pl_sag"
    json.dumps(a.poll_events())
