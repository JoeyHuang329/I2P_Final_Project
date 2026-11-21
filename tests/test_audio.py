"""音訊（T3.4–T3.5）：預合成快取驗證、兩軌調度、冷卻、搶佔、延遲時間戳。不需要音效卡。"""

import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from coach import i18n
from coach.app.session import CueRequest
from coach.audio.bank import CueBank, verify
from coach.audio.engine import AudioEngine
from coach.audio.wav import beep, finish, read_wav, resample, trim_silence, write_wav
from coach.core.config import AudioCfg

sys.path.insert(0, str(i18n.REPO_ROOT / "tools"))
import synth_cues  # noqa: E402


@pytest.fixture
def cache(tmp_path):
    rc = synth_cues.main(["--engine", "tone", "--lang", "all", "--out", str(tmp_path)])
    assert rc == 0
    return tmp_path


def test_wav_roundtrip_and_trim(tmp_path):
    sr = 24000
    x = np.concatenate([np.zeros(sr // 4), beep(sr, 200), np.zeros(sr // 4)]).astype(np.float32)
    y = finish(x, sr)
    assert len(y) < len(x) * 0.5                    # 頭尾靜音被去掉（延遲的每一毫秒都算）
    assert np.max(np.abs(y)) == pytest.approx(10 ** (-3 / 20), rel=1e-3)
    write_wav(tmp_path / "a.wav", y, sr)
    z, sr2 = read_wav(tmp_path / "a.wav")
    assert sr2 == sr and np.allclose(z, y, atol=1e-4)
    assert len(resample(y, 24000, 48000)) == 2 * len(y)
    assert trim_silence(np.zeros(100, np.float32), sr).size == 0


def test_synth_tone_creates_complete_bank(cache):
    for lang in ("zh_TW", "en"):
        rep = verify(cache / lang, lang)
        assert rep.problems == 0 and len(rep.ok) == len(i18n.reflex_cue_ids(lang))
        man = json.loads((cache / lang / "manifest.json").read_text("utf-8"))
        assert man["engine"] == "tone" and man["samplerate"] == 24000


def test_bank_detects_stale_and_corrupt(cache):
    d = cache / "zh_TW"
    man = json.loads((d / "manifest.json").read_text("utf-8"))
    man["cues"]["cue_pl_sag"]["text_sha256"] = "0" * 16          # 模擬「cue 文字改了但沒重新合成」
    (d / "manifest.json").write_text(json.dumps(man), "utf-8")
    (d / "cue_pu_flare.wav").write_bytes(b"RIFF....")            # 模擬檔案損毀
    (d / "cue_sq_valgus.wav").unlink()
    rep = verify(d, "zh_TW")
    assert "cue_pl_sag" in rep.stale and "cue_pu_flare" in rep.corrupt
    assert "cue_sq_valgus" in rep.missing


def test_bank_prefixes_beep_and_falls_back(cache):
    bank = CueBank(cache / "en", "en", 24000, beep_ms=80)
    s, full = bank.get("cue_pl_sag")
    assert full and len(s) > int(0.08 * 24000)
    assert np.allclose(s[: int(0.08 * 24000)], beep(24000, 80, 880, 0.5))
    s, full = bank.get("cue_does_not_exist")
    assert not full and len(s) == int(0.08 * 24000)


class FakeStream:
    def __init__(self, cb, sr, bs, ch):
        self.cb, self.sr, self.bs = cb, sr, bs
        self.t = 0.0

    def start(self):
        pass

    def stop(self):
        pass

    def close(self):
        pass

    def pump(self, n_blocks=1):
        outs = []
        for _ in range(n_blocks):
            out = np.zeros((self.bs, 1), np.float32)
            self.cb(out, self.bs, SimpleNamespace(currentTime=self.t, outputBufferDacTime=self.t + 0.012),
                    None)
            self.t += self.bs / self.sr
            outs.append(out[:, 0].copy())
        return np.concatenate(outs)


def make_engine(cache, clock):
    holder = {}

    def factory(cb, sr, bs, ch):
        holder["s"] = FakeStream(cb, sr, bs, ch)
        return holder["s"]

    cfg = AudioCfg(cache_dir=".", blocksize=256)
    eng = AudioEngine(cfg, cache, "zh_TW", stream_factory=factory, clock=clock).start()
    return eng, holder["s"]


def req(cue="cue_pl_sag", level="L0", code="PL_SAG", t=1.0):
    return CueRequest(cue, level, code, t, t + 0.01)


def test_engine_plays_and_timestamps(cache):
    clock = SimpleNamespace(t=10.0)
    eng, s = make_engine(cache, lambda: clock.t)
    rec = eng.request(req())
    assert rec["outcome"] == "queued"
    clock.t = 10.004
    y = s.pump(1)
    assert np.any(y != 0)
    ev = eng.poll_events()
    assert len(ev) == 1 and ev[0]["outcome"] == "played"
    assert ev[0]["t_first_write"] == pytest.approx(10.004)
    assert ev[0]["dac_delay_s"] == pytest.approx(0.012)
    assert ev[0]["t_request"] == pytest.approx(10.0) and ev[0]["lang"] == "zh_TW"


def test_cooldown(cache):
    clock = SimpleNamespace(t=0.0)
    eng, _ = make_engine(cache, lambda: clock.t)
    assert eng.request(req()) is not None
    clock.t = 3.9
    assert eng.request(req()) is None
    clock.t = 4.1
    assert eng.request(req()) is not None


def test_l0_preempts_lower_level_and_queues_otherwise(cache):
    clock = SimpleNamespace(t=0.0)
    eng, s = make_engine(cache, lambda: clock.t)
    eng.request(req("cue_raise_hands_more", "L3", "VERIFY"))
    s.pump(2)
    eng.request(req("cue_pl_sag", "L0"))              # 搶佔正在播的 L3
    s.pump(1)
    played = [e["cue_id"] for e in eng.poll_events() if e["outcome"] == "played"]
    assert played == ["cue_raise_hands_more", "cue_pl_sag"]
    eng.request(req("cue_hips_up", "L3", "VERIFY"))   # L0 播放中 → 排隊，不搶佔
    s.pump(1)
    assert all(e["cue_id"] != "cue_hips_up" for e in eng.poll_events())
    s.pump(200)                                       # 播完 L0 後輪到它
    assert [e["cue_id"] for e in eng.poll_events()] == ["cue_hips_up"]


def test_reflex_preempts_cognitive(cache):
    clock = SimpleNamespace(t=0.0)
    eng, s = make_engine(cache, lambda: clock.t)
    eng.play_cognitive(np.ones(24000 * 3, np.float32) * 0.1, "explain")
    s.pump(1)
    eng.request(req())
    y = s.pump(1)
    assert not np.allclose(y, 0.1)                    # 已改播反射軌


def test_null_backend_and_mute(cache):
    eng = AudioEngine(AudioCfg(backend="null", cache_dir="."), cache, "en").start()
    rec = eng.request(req())
    assert rec["outcome"] == "null" and rec["t_first_write"] == rec["t_request"]
    eng.muted = True
    assert eng.request(req("cue_hips_up", "L3"))["outcome"] == "muted"


def test_language_switch_loads_other_bank(cache):
    eng = AudioEngine(AudioCfg(backend="null", cache_dir="."), cache, "zh_TW").start()
    eng.set_lang("en")
    assert eng.request(req())["lang"] == "en"
    assert eng.bank("en").report.problems == 0


def test_resolve_device_prefers_wasapi_on_windows(monkeypatch):
    from coach.audio import engine as eng_mod

    monkeypatch.setattr(eng_mod.sys, "platform", "win32")
    apis = [{"name": "MME", "default_output_device": 3},
            {"name": "Windows WASAPI", "default_output_device": 7}]
    devs = [{"name": f"dev{i}", "hostapi": 0 if i < 5 else 1, "max_output_channels": 2,
             "default_samplerate": 48000.0} for i in range(9)]

    class SD:
        default = SimpleNamespace(device=(None, 3))

        @staticmethod
        def query_hostapis():
            return apis

        @staticmethod
        def query_devices(i=None):
            return devs if i is None else devs[i]

        @staticmethod
        def check_output_settings(**kw):
            raise ValueError("WASAPI shared mode: invalid sample rate")

    info = eng_mod.resolve_device(SD, "auto", None, 24000)
    assert info.index == 7 and info.hostapi == "Windows WASAPI"
    assert info.samplerate == 48000 and info.channels == 2


def test_v1_cognitive_cues_are_loaded_when_synthesized(tmp_path):
    """v1：開場／轉身指示（認知軌）若已合成就播語音；沒合成不算 problem（只響警示音）。"""
    import json

    from coach.audio.bank import CueBank
    from coach.audio.wav import sha256, text_sha

    d = tmp_path / "zh_TW"
    d.mkdir()
    sr = 24000
    data = write_wav(d / "cue_turn_lateral.wav", np.zeros(sr // 10, np.float32), sr)
    man = {"engine": "test", "cues": {"cue_turn_lateral": {
        "sha256": sha256(data), "text_sha256": text_sha("x"), "duration_s": 0.1}}}
    (d / "manifest.json").write_text(json.dumps(man), "utf-8")
    bank = CueBank(d, "zh_TW", sr)
    assert bank.cognitive_loaded == 1
    assert bank.get("cue_turn_lateral")[1] is True
    assert bank.get("cue_sq_chair")[1] is False          # 沒合成 → 警示音
    assert "cue_sq_chair" not in bank.report.missing     # 認知軌缺檔不列為問題
