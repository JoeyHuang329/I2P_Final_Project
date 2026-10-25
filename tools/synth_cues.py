"""反射軌語音預合成（T3.4）。只在「建置期」跑；產品執行期只讀產生的 WAV。

    uv sync --group tts                                               # 一次：裝 TTS 套件（不影響產品環境）
    uv run python tools/synth_cues.py --engine sapi --list-voices     # Windows 內建語音有哪些
    uv run python tools/synth_cues.py --lang zh_TW --engine sapi      # 離線、免安裝（需要繁中語音包）
    uv run python tools/synth_cues.py --lang en    --engine sapi
    uv run python tools/synth_cues.py --lang all   --engine edge      # 微軟線上神經語音（建置期需網路）
    uv run python tools/synth_cues.py --lang all   --engine tone      # 無 TTS 時的佔位音（管線測試用）
    uv run python tools/synth_cues.py --verify                        # 只驗證現有快取

引擎：
  sapi   Windows 內建 SAPI 5 語音（透過 comtypes，純 Python，不需要 PowerShell 腳本）。
         繁中需要「中文（台灣）」語音：設定 → 時間與語言 → 語言與地區 → 中文(台灣) → 語言選項 → 語音
  edge   edge-tts（Microsoft 線上神經語音，音質最好；建置期需網路，產品端仍完全離線）
  kokoro Kokoro-82M（Apache-2.0，本機；需要 PyTorch → 建議在 Colab 跑：notebooks/02_synth_cues_colab.ipynb）
  tone   每個 cue 一段可辨識的短旋律（不是語音）：讓音訊管線在沒有 TTS 時也能端到端測試

輸出（預設 $env:COACH_DATA_DIR\\cache\\audio\\<lang>\\）：
  <cue_id>.wav     16-bit PCM、單聲道、24 kHz；已去頭尾靜音（每一毫秒都算進延遲）、正規化 −3 dBFS
  manifest.json    每個檔的 SHA-256、合成時的文字雜湊、長度、引擎與語音名稱
超過 1.5 s 的反射軌會警告——反射軌要短；太長請改 knowledge/cues/*.yaml 的文字。
文字沒變的 cue 會跳過（--force 全部重做）。

授權論證（寫進 README）：TTS 只在建置期產生音檔，音檔隨資料快取存在本機，不隨程式碼發行。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import numpy as np

from coach import i18n
from coach.audio.bank import MANIFEST, verify
from coach.audio.wav import finish, read_wav, resample, sha256, text_sha, write_wav
from coach.core.config import load_config
from coach.core.paths import resolve_dir

SR = 24000
MAX_S = 1.5
DEFAULT_VOICES = {
    "sapi": {"zh_TW": "lang:404", "en": "lang:409"},            # LCID：0x0404 繁中（台灣）、0x0409 英文（美國）
    "edge": {"zh_TW": "zh-TW-HsiaoChenNeural", "en": "en-US-AriaNeural"},
    "kokoro": {"zh_TW": "zf_xiaobei", "en": "af_heart"},
    "tone": {"zh_TW": "tone", "en": "tone"},
}


# ═══════════════════════════════ 引擎 ═══════════════════════════════
def synth_tone(items: dict[str, str], voice: str, lang: str, tmp: Path) -> dict[str, tuple[np.ndarray, int]]:
    out = {}
    for cid in items:
        h = int(sha256(cid.encode())[:8], 16)
        notes = [440 * 2 ** (((h >> (4 * k)) % 12) / 12) for k in range(3)]
        seg = []
        for f in notes:
            t = np.arange(int(SR * 0.09)) / SR
            seg.append(0.6 * np.sin(2 * np.pi * f * t) * np.hanning(t.size))
        out[cid] = (np.concatenate(seg).astype(np.float32), SR)
    return out


def _sapi_voices():
    import comtypes.client as cc

    out = []
    for cat in ("HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech\\Voices",
                "HKEY_LOCAL_MACHINE\\SOFTWARE\\Microsoft\\Speech_OneCore\\Voices"):
        try:
            c = cc.CreateObject("SAPI.SpObjectTokenCategory")
            c.SetId(cat, False)
            toks = c.EnumerateTokens()
            for i in range(toks.Count):
                tk = toks.Item(i)
                lang = ""
                try:
                    lang = tk.GetAttribute("Language")
                except Exception:
                    pass
                out.append((tk, tk.GetDescription(), lang, "OneCore" if "OneCore" in cat else "SAPI5"))
        except Exception:
            continue
    return out


def list_sapi() -> None:
    if sys.platform != "win32":
        print("sapi is Windows-only")
        return
    for _, name, lang, kind in _sapi_voices():
        print(f"  {kind:8s} lang={lang:<8s} {name}")
    print("\nzh_TW needs a voice with lang 404 (e.g. Microsoft Hanhan / Yating / Zhiwei).")


def synth_sapi(items: dict[str, str], voice: str, lang: str, tmp: Path) -> dict[str, tuple[np.ndarray, int]]:
    if sys.platform != "win32":
        raise RuntimeError("--engine sapi works on Windows only")
    import comtypes.client as cc

    voices = _sapi_voices()
    if voice.startswith("lang:"):
        lcid = voice.split(":", 1)[1].lower()
        pick = [v for v in voices if lcid in v[2].lower().split(";")]
    else:
        pick = [v for v in voices if voice.lower() in v[1].lower()]
    if not pick:
        raise RuntimeError(f"no SAPI voice for '{voice}'. Installed: {[(v[1], v[2]) for v in voices]}\n"
                           "Install the Chinese (Taiwan) speech pack, or use --engine edge.")
    token, name = pick[0][0], pick[0][1]
    print(f"[sapi] voice: {name}")
    sp = cc.CreateObject("SAPI.SpVoice")
    sp.Voice = token
    out = {}
    for cid, text in items.items():
        path = tmp / f"{cid}.wav"
        stream = cc.CreateObject("SAPI.SpFileStream")
        fmt = cc.CreateObject("SAPI.SpAudioFormat")
        fmt.Type = 22                                  # SAFT24kHz16BitMono
        stream.Format = fmt
        stream.Open(str(path), 3, False)               # SSFMCreateForWrite
        sp.AudioOutputStream = stream
        sp.Speak(text, 0)
        stream.Close()
        out[cid] = read_wav(path)
    return out


def synth_edge(items: dict[str, str], voice: str, lang: str, tmp: Path) -> dict[str, tuple[np.ndarray, int]]:
    try:
        import edge_tts
    except ImportError as e:
        raise RuntimeError("edge-tts not installed: uv sync --group tts") from e
    import os

    import soundfile as sf

    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")   # 校園／公司網路

    async def one(cid, text):
        p = tmp / f"{cid}.mp3"
        await edge_tts.Communicate(text, voice, proxy=proxy).save(str(p))
        x, sr = sf.read(str(p), dtype="float32", always_2d=False)
        if x.ndim > 1:
            x = x.mean(axis=1)
        return cid, (x, sr)

    async def all_():
        out = {}
        for cid, text in items.items():                # 依序：對服務友善，也比較好看懂錯誤
            k, v = await one(cid, text)
            out[k] = v
        return out

    return asyncio.run(all_())


def synth_kokoro(items: dict[str, str], voice: str, lang: str, tmp: Path) -> dict[str, tuple[np.ndarray, int]]:
    """Kokoro-82M（未在本機實測；建議在 Colab 執行）。zh 需要 pip install 'misaki[zh]'。"""
    try:
        from kokoro import KPipeline
    except ImportError as e:
        raise RuntimeError("kokoro not installed (use notebooks/02_synth_cues_colab.ipynb)") from e
    pipe = KPipeline(lang_code="z" if lang == "zh_TW" else "a")
    out = {}
    for cid, text in items.items():
        chunks = [np.asarray(a, dtype=np.float32) for _, _, a in pipe(text, voice=voice)]
        out[cid] = (np.concatenate(chunks) if chunks else np.zeros(1, np.float32), 24000)
    return out


ENGINES = {"tone": synth_tone, "sapi": synth_sapi, "edge": synth_edge, "kokoro": synth_kokoro}


# ═══════════════════════════════ 主流程 ═══════════════════════════════
def synth_lang(lang: str, engine: str, voice: str | None, out_dir: Path, scope: str,
               force: bool) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    cues = i18n.cues(lang)
    wanted = {k: v["text"] for k, v in cues.items() if scope == "all" or v["track"] == "reflex"}
    mp = out_dir / MANIFEST
    man = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {"cues": {}}
    voice = voice or DEFAULT_VOICES[engine][lang]
    todo = {k: t for k, t in wanted.items() if force or man["cues"].get(k, {}).get("text_sha256")
            != text_sha(t) or not (out_dir / f"{k}.wav").exists()
            or man.get("engine") != engine or man.get("voice") != voice}
    print(f"[{lang}] {len(wanted)} cues, {len(todo)} to synthesise with {engine} ({voice})")
    if todo:
        with tempfile.TemporaryDirectory() as td:
            t0 = time.perf_counter()
            try:
                raw = ENGINES[engine](todo, voice, lang, Path(td))
            except Exception as e:                                  # noqa: BLE001
                print(f"[{lang}] engine '{engine}' failed: {e.__class__.__name__}: {e}\n"
                      "  → try another engine: --engine sapi (Windows, offline) / edge (network) / "
                      "tone (placeholder)")
                return 2
            print(f"[{lang}] synthesised in {time.perf_counter() - t0:.1f} s")
        for cid, (x, sr) in raw.items():
            y = finish(resample(x, sr, SR), SR)
            data = write_wav(out_dir / f"{cid}.wav", y, SR)
            dur = len(y) / SR
            man["cues"][cid] = {"file": f"{cid}.wav", "sha256": sha256(data), "text": wanted[cid],
                                "text_sha256": text_sha(wanted[cid]), "duration_s": round(dur, 3)}
            flag = "  ⚠ > 1.5 s, shorten the text" if dur > MAX_S and cues[cid]["track"] == "reflex" else ""
            print(f"  {cid:28s} {dur:5.2f} s{flag}")
    man |= {"schema_ver": 1, "lang": lang, "engine": engine, "voice": voice, "samplerate": SR,
            "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    man["cues"] = {k: v for k, v in man["cues"].items() if k in cues}
    mp.write_text(json.dumps(man, ensure_ascii=False, indent=2), encoding="utf-8")
    rep = verify(out_dir, lang, MAX_S)
    print(rep.short())
    return 0 if rep.problems == 0 else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--lang", default="all", choices=["zh_TW", "en", "all"])
    ap.add_argument("--engine", default="sapi", choices=sorted(ENGINES))
    ap.add_argument("--voice", help="engine-specific voice name (default per language)")
    ap.add_argument("--out", type=Path, help="output dir (default: <data>/<audio.cache_dir>/<lang>)")
    ap.add_argument("--scope", default="reflex", choices=["reflex", "all"])
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--list-voices", action="store_true")
    ap.add_argument("--verify", action="store_true", help="only verify the existing cache")
    a = ap.parse_args(argv)
    if a.list_voices:
        if a.engine == "sapi":
            list_sapi()
        else:
            print(DEFAULT_VOICES[a.engine])
        return 0
    cfg = load_config()
    langs = ["zh_TW", "en"] if a.lang == "all" else [a.lang]
    rc = 0
    for lang in langs:
        out = a.out / lang if (a.out and a.lang == "all") else (a.out or (
            resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR") / cfg.audio.cache_dir / lang))
        if a.verify:
            rep = verify(out, lang, MAX_S)
            print(rep.short())
            rc |= int(rep.problems > 0)
        else:
            rc |= synth_lang(lang, a.engine, a.voice, out, a.scope, a.force)
    return rc


if __name__ == "__main__":
    sys.exit(main())
