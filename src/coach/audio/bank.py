"""預合成語音快取（T3.4 的產出、T3.5 的輸入）。

    $COACH_DATA_DIR/cache/audio/<lang>/<cue_id>.wav
    $COACH_DATA_DIR/cache/audio/<lang>/manifest.json   ← tools/synth_cues.py 產生

啟動時驗證：每個反射軌 cue 都要有檔案、SHA-256 相符、而且「合成時的文字」與目前 cue 庫的文字相同
（改了 knowledge/cues/*.yaml 卻沒重新合成 → stale，會在開機時列出）。
缺檔或過期的 cue 退回「只響警示音」，產品照常運作——錄 Demo 前請把清單清空。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from coach import i18n
from coach.audio.wav import beep, read_wav, resample, sha256, text_sha

MANIFEST = "manifest.json"


@dataclass
class BankReport:
    lang: str
    dir: Path
    ok: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)          # 文字改過但沒重新合成
    corrupt: list[str] = field(default_factory=list)        # SHA-256 不符
    too_long: list[str] = field(default_factory=list)       # > 1.5 s
    engine: str | None = None

    @property
    def problems(self) -> int:
        return len(self.missing) + len(self.stale) + len(self.corrupt)

    def short(self) -> str:
        s = f"[audio] {self.lang}: {len(self.ok)} ok"
        for k in ("missing", "stale", "corrupt", "too_long"):
            v = getattr(self, k)
            if v:
                s += f", {len(v)} {k} ({', '.join(v[:4])}{'…' if len(v) > 4 else ''})"
        return s + (f"  [engine={self.engine}]" if self.engine else "")


def cache_dir(data_dir: Path, cfg_audio, lang: str) -> Path:
    return Path(data_dir) / cfg_audio.cache_dir / lang


def verify(dir_: Path, lang: str, max_s: float = 1.5) -> BankReport:
    rep = BankReport(lang, dir_)
    man = {}
    mp = dir_ / MANIFEST
    if mp.exists():
        data = json.loads(mp.read_text(encoding="utf-8"))
        man = data.get("cues", {})
        rep.engine = data.get("engine")
    for cid in i18n.reflex_cue_ids(lang):
        entry, wav = man.get(cid), dir_ / f"{cid}.wav"
        if entry is None or not wav.exists():
            rep.missing.append(cid)
            continue
        if sha256(wav.read_bytes()) != entry.get("sha256"):
            rep.corrupt.append(cid)
            continue
        if entry.get("text_sha256") != text_sha(i18n.cue_text(cid, lang)):
            rep.stale.append(cid)
            continue
        rep.ok.append(cid)
        if entry.get("duration_s", 0) > max_s:
            rep.too_long.append(cid)
    return rep


class CueBank:
    """把一個語言的反射軌 cue 全部載入記憶體，並預先接上警示音（播放時不做任何運算）。"""

    def __init__(self, dir_: Path, lang: str, samplerate: int, beep_ms: float = 80.0,
                 beep_hz: float = 880.0, gain: float = 0.8, missing_cue: str = "beep"):
        self.lang = lang
        self.sr = samplerate
        self.report = verify(dir_, lang)
        b = beep(samplerate, beep_ms, beep_hz, 0.5)
        gap = np.zeros(int(samplerate * 0.02), np.float32)
        self.sounds: dict[str, np.ndarray] = {}
        for cid in self.report.ok + self.report.stale:          # 過期的還是播（比沒聲音好），但開機時警告
            x, sr = read_wav(dir_ / f"{cid}.wav")
            self.sounds[cid] = np.concatenate([b, gap, resample(x, sr, samplerate) * gain])
        self.fallback = b if missing_cue == "beep" else np.zeros(0, np.float32)
        # v1：認知軌（開場指示、轉身指示…）若已合成（synth_cues.py --scope all）也載入；
        #     缺檔不算 problem（W3 只要求反射軌），播放時退回警示音。
        self.cognitive_loaded = 0
        mp = Path(dir_) / MANIFEST
        man = json.loads(mp.read_text(encoding="utf-8")).get("cues", {}) if mp.exists() else {}
        for cid, v in i18n.cues(lang).items():
            if v.get("track") != "cognitive" or cid in self.sounds:
                continue
            wav, entry = Path(dir_) / f"{cid}.wav", man.get(cid)
            if entry is None or not wav.exists() or sha256(wav.read_bytes()) != entry.get("sha256"):
                continue
            x, sr = read_wav(wav)
            self.sounds[cid] = np.concatenate([b, gap, resample(x, sr, samplerate) * gain])
            self.cognitive_loaded += 1

    def get(self, cue_id: str) -> tuple[np.ndarray, bool]:
        """回傳 (樣本, 是否為完整語音)。"""
        s = self.sounds.get(cue_id)
        return (s, True) if s is not None else (self.fallback, False)
