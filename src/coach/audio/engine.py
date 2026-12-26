"""低延遲音訊播放（T3.5）：兩軌調度、冷卻、搶佔、以及延遲拆解用的時間戳。

    engine = AudioEngine(cfg.audio, data_dir, lang="zh_TW")
    engine.start()
    engine.request(cue_request)          # 主迴圈呼叫；不阻塞
    for e in engine.poll_events(): ...   # 每幀取回「真的送出去了」的紀錄 → events.jsonl

設計（每一條都對應一個延遲或體驗問題）：
* PortAudio 回呼（callback）模式 + 小 blocksize：送出時機由音訊驅動決定，不受主迴圈幀率影響
* Windows 優先 WASAPI（共享模式）：比 MME 少約 50–100 ms（T0.1 audio_latency 量過）；
  取樣率用裝置預設值（WASAPI 共享模式不接受其他取樣率），cue 在載入時就重取樣好
* 反射軌（預合成）永遠優先：會中斷認知軌（W7 的長句說明）；L0 會中斷正在播的 L1–L3
* 同一 cue 在 cooldown_s 內不重播——使用者會被念到關掉聲音
* 每一次播放記下：觸發幀時間、決策時間、request 時間、第一個樣本寫進驅動的時間、
  驅動回報的「到 DAC 還要多久」——T3.6 用它把延遲拆成「視覺 → 決策 → 音訊」

回呼在音訊執行緒執行：只做陣列複製，不配置大記憶體、不做 I/O、鎖的範圍極小。
"""

from __future__ import annotations

import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from coach.audio.bank import CueBank, cache_dir
from coach.engine.set_control import CODE as TARGET_CODE

LEVEL_RANK = {"L0": 0, "L1": 1, "L2": 2, "L3": 3}


@dataclass
class _Voice:
    data: np.ndarray
    rec: dict
    pos: int = 0


@dataclass
class DeviceInfo:
    index: int | None
    name: str
    hostapi: str
    samplerate: int
    channels: int
    extra: dict = field(default_factory=dict)


def resolve_device(sd, hostapi: str = "auto", device: int | str | None = None,
                   prefer_rate: int = 24000) -> DeviceInfo:
    """依 config 找輸出裝置。auto：Windows → WASAPI 的預設輸出；其他平台 → 系統預設。"""
    apis = sd.query_hostapis()
    devs = sd.query_devices()
    if isinstance(device, int):
        idx = device
    else:
        want = None
        if hostapi == "auto":
            if sys.platform == "win32":
                want = next((i for i, a in enumerate(apis) if "WASAPI" in a["name"]), None)
        else:
            want = next((i for i, a in enumerate(apis) if hostapi.lower() in a["name"].lower()), None)
            if want is None:
                raise RuntimeError(f"audio host API '{hostapi}' not found: {[a['name'] for a in apis]}")
        if isinstance(device, str):
            cands = [i for i, d in enumerate(devs) if d["max_output_channels"] > 0
                     and device.lower() in d["name"].lower()
                     and (want is None or d["hostapi"] == want)]
            if not cands:
                raise RuntimeError(f"no output device matching '{device}'")
            idx = cands[0]
        elif want is not None and apis[want]["default_output_device"] >= 0:
            idx = apis[want]["default_output_device"]
        else:
            idx = sd.default.device[1] if sd.default.device[1] is not None and \
                sd.default.device[1] >= 0 else None
    if idx is None or idx < 0:
        raise RuntimeError("no audio output device")
    d = sd.query_devices(idx)
    api_name = apis[d["hostapi"]]["name"]
    rate = prefer_rate
    try:
        sd.check_output_settings(device=idx, samplerate=rate, channels=1, dtype="float32")
    except Exception:
        rate = int(d["default_samplerate"])               # WASAPI 共享模式：只接受裝置的混音取樣率
    ch = 2 if d["max_output_channels"] >= 2 else 1
    return DeviceInfo(idx, d["name"], api_name, int(rate), ch)


class AudioEngine:
    def __init__(self, cfg_audio, data_dir: Path, lang: str = "zh_TW", stream_factory=None,
                 clock=time.perf_counter):
        self.cfg = cfg_audio
        self.data_dir = Path(data_dir)
        self.lang = lang
        self.clock = clock
        self.stream_factory = stream_factory
        self.muted = False
        self.device: DeviceInfo | None = None
        self.sr = int(cfg_audio.samplerate)
        self._lock = threading.Lock()
        self._reflex: _Voice | None = None
        self._reflex_next: _Voice | None = None
        self._cognitive: _Voice | None = None
        self._done: deque[dict] = deque()
        self._last: dict[str, float] = {}
        self._banks: dict[str, CueBank] = {}
        self._stream = None
        self.underflows = 0
        self.n_played = 0

    # ─────────────── 生命週期 ───────────────
    def start(self) -> AudioEngine:
        if self.cfg.backend == "null" or not self.cfg.enabled:
            self.device = DeviceInfo(None, "null", "null", self.sr, 1)
        elif self.stream_factory is not None:
            self.device = DeviceInfo(None, "fake", "fake", self.sr, 1)
            self._stream = self.stream_factory(self._callback, self.sr, self.cfg.blocksize, 1)
            self._stream.start()
        else:
            import sounddevice as sd

            self.device = resolve_device(sd, self.cfg.hostapi, self.cfg.device, self.sr)
            self.sr = self.device.samplerate
            self._stream = sd.OutputStream(
                device=self.device.index, samplerate=self.sr, blocksize=self.cfg.blocksize,
                channels=self.device.channels, dtype="float32", latency=self.cfg.latency,
                callback=self._callback)
            self._stream.start()
        self.bank(self.lang)
        return self

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            finally:
                self._stream = None

    def describe(self) -> str:
        d = self.device
        if d is None:
            return "[audio] not started"
        lat = ""
        if self._stream is not None and hasattr(self._stream, "latency"):
            lat = f" output latency {float(self._stream.latency) * 1000:.0f} ms"
        return (f"[audio] {d.hostapi} | {d.name} | {d.samplerate} Hz x{d.channels} | "
                f"blocksize {self.cfg.blocksize}{lat}")

    # ─────────────── 語言與快取 ───────────────
    def bank(self, lang: str | None = None) -> CueBank:
        lang = lang or self.lang
        if lang not in self._banks:
            c = self.cfg
            self._banks[lang] = CueBank(cache_dir(self.data_dir, c, lang), lang, self.sr,
                                        c.beep_ms, c.beep_hz, c.gain, c.missing_cue)
        return self._banks[lang]

    def set_lang(self, lang: str) -> None:
        self.lang = lang
        self.bank(lang)

    # ─────────────── 主迴圈呼叫 ───────────────
    def request(self, req, now: float | None = None) -> dict | None:
        """req：app.session.CueRequest。回傳這次播放的紀錄（冷卻中或靜音則 None）。"""
        now = self.clock() if now is None else now
        last = self._last.get(req.cue_id)
        if last is not None and now - last < self.cfg.cooldown_s:
            return None
        self._last[req.cue_id] = now
        data, full = self.bank().get(req.cue_id)
        rec = {"kind": "cue", "cue_id": req.cue_id, "code": req.code, "level": req.level,
               "lang": self.lang, "full_voice": full, "t_frame": req.t_frame,
               "t_decided": req.t_decided, "t_request": now, "t_first_write": None,
               "dac_delay_s": None, "outcome": "queued", "samplerate": self.sr,
               "blocksize": self.cfg.blocksize,
               "hostapi": self.device.hostapi if self.device else None}
        if self.muted:
            rec["outcome"] = "muted"
            self._done.append(rec)
            return rec
        if self._stream is None:                             # null backend：立即「送出」
            rec |= {"t_first_write": now, "dac_delay_s": 0.0, "outcome": "null"}
            self._done.append(rec)
            return rec
        v = _Voice(data, rec)
        rank = LEVEL_RANK.get(req.level, 3)
        with self._lock:
            self._cognitive = None                           # 反射軌一律搶佔認知軌
            cur = self._reflex
            if cur is None or rank < LEVEL_RANK.get(cur.rec["level"], 3):
                if cur is not None and cur.rec["t_first_write"] is not None:
                    cur.rec["preempted_at"] = now           # 已送出的紀錄不改 outcome，只標記被打斷
                elif cur is not None:
                    cur.rec["outcome"] = "replaced"
                    self._done.append(cur.rec)
                self._reflex = v
            elif (req.code == TARGET_CODE and self._reflex_next is not None
                  and LEVEL_RANK.get(self._reflex_next.rec["level"], 3) < rank):
                rec["outcome"] = "dropped"                   # 倒數報數不可以擠掉排隊中的安全提示
                self._done.append(rec)
            else:
                if self._reflex_next is not None:
                    self._reflex_next.rec["outcome"] = "replaced"
                    self._done.append(self._reflex_next.rec)
                self._reflex_next = v
        return rec

    @property
    def busy(self) -> bool:
        """還有聲音在播或排隊（v4 A2：等這一句播完再結束這一組）。"""
        with self._lock:
            return self._stream is not None and any((self._reflex, self._reflex_next, self._cognitive))

    def play_cognitive(self, samples: np.ndarray, tag: str = "cognitive") -> None:
        """W7：認知軌（即時合成的長句）。任何反射軌請求都會中斷它。"""
        with self._lock:
            if self._reflex is None:
                self._cognitive = _Voice(samples.astype(np.float32),
                                         {"kind": "cognitive", "tag": tag, "t_request": self.clock(),
                                          "t_first_write": None, "outcome": "queued"})

    def poll_events(self) -> list[dict]:
        out = []
        while self._done:
            out.append(self._done.popleft())
        return out

    # ─────────────── 音訊執行緒 ───────────────
    def _callback(self, outdata, frames, time_info, status) -> None:
        if status:
            self.underflows += 1
        out = np.zeros(frames, np.float32)
        filled = 0
        with self._lock:
            while filled < frames:
                v = self._reflex or self._cognitive
                if v is None:
                    break
                if v.rec["t_first_write"] is None:
                    v.rec["t_first_write"] = self.clock() + filled / self.sr
                    try:
                        v.rec["dac_delay_s"] = float(time_info.outputBufferDacTime
                                                     - time_info.currentTime) + filled / self.sr
                    except Exception:
                        v.rec["dac_delay_s"] = None
                    v.rec["outcome"] = "played"
                    self._done.append(v.rec)
                    self.n_played += 1
                n = min(frames - filled, len(v.data) - v.pos)
                out[filled:filled + n] = v.data[v.pos:v.pos + n]
                v.pos += n
                filled += n
                if v.pos >= len(v.data):
                    if v is self._reflex:
                        self._reflex, self._reflex_next = self._reflex_next, None
                    else:
                        self._cognitive = None
        if outdata.ndim == 2:
            outdata[:] = out[:, None]
        else:
            outdata[:] = out
