"""T3.5 實機檢查：用產品同一個 AudioEngine 播幾句反射軌提示，確認有聲音、裝置選對、延遲合理。

    uv run python tools/audio_check.py --list                       # 列出輸出裝置與 host API
    uv run python tools/audio_check.py                              # 用 config 的設定播 3 句（中文）
    uv run python tools/audio_check.py --lang en --blocksize 128    # 試更小的 blocksize
    uv run python tools/audio_check.py --hostapi MME                # 對照組

印出：選到的裝置、PortAudio 回報的輸出延遲、每一句「request → 第一個樣本寫出」與「寫出 → DAC」。
聽到爆音或斷音 → blocksize 改大（256 → 512）；都正常 → 可以試小一點（128）。
結果寫進 config：audio.hostapi / audio.device / audio.blocksize（建議放 laptop_demo.yaml）。
"""

from __future__ import annotations

import argparse
import sys
import time

from coach.app.session import CueRequest
from coach.audio.engine import AudioEngine
from coach.core.config import load_config
from coach.core.paths import resolve_dir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--lang", default=None, choices=["zh_TW", "en"])
    ap.add_argument("--hostapi")
    ap.add_argument("--device")
    ap.add_argument("--blocksize", type=int)
    ap.add_argument("--cues", nargs="+", default=["cue_pl_sag", "cue_sq_valgus", "cue_hips_up"])
    a = ap.parse_args(argv)
    if a.list:
        import sounddevice as sd

        apis = sd.query_hostapis()
        for i, d in enumerate(sd.query_devices()):
            if d["max_output_channels"] > 0:
                star = "*" if apis[d["hostapi"]]["default_output_device"] == i else " "
                print(f"{star}{i:3d}  {apis[d['hostapi']]['name']:22s} {d['name']}  "
                      f"({int(d['default_samplerate'])} Hz)")
        print("\n* = default output of that host API")
        return 0
    cli = []
    if a.hostapi:
        cli.append(f"audio.hostapi={a.hostapi}")
    if a.device:
        cli.append(f"audio.device={a.device}")
    if a.blocksize:
        cli.append(f"audio.blocksize={a.blocksize}")
    cfg = load_config(cli=cli)
    lang = a.lang or cfg.run.lang
    try:
        eng = AudioEngine(cfg.audio, resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR"), lang).start()
    except Exception as e:                                     # noqa: BLE001
        print(f"[audio] cannot open output: {e.__class__.__name__}: {e}\n"
              "  → run with --list and pick one with --device <number> or --hostapi MME")
        return 1
    print(eng.describe())
    print(eng.bank().report.short())
    try:
        for cid in a.cues:
            now = time.perf_counter()
            eng.request(CueRequest(cid, "L0", "CHECK", now, now))
            time.sleep(1.8)
            for e in eng.poll_events():
                w = e.get("t_first_write")
                print(f"  {cid:22s} {e['outcome']:8s} voice={'yes' if e['full_voice'] else 'beep only'}  "
                      f"request→write {1000 * (w - e['t_request']):5.1f} ms  "
                      f"write→DAC {1000 * (e['dac_delay_s'] or 0):5.1f} ms" if w else f"  {cid}: {e}")
    finally:
        eng.stop()
    print(f"underflows: {eng.underflows}  (>0 → raise audio.blocksize)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
