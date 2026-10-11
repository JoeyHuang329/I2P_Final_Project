"""T0.1 延伸：用「喇叭 → 麥克風」聲學迴路，客觀量測各 Windows 音訊 host API 的往返延遲。

為什麼要做（取代原計畫的 WSL 對照）：
* 您決定不用 WSL，所以「WSL vs 原生」的對照不再有意義。
  但「為什麼選 WASAPI 而不是 MME」同樣需要證據，而且這個證據直接影響 200 ms 預算。
* 主觀的「按空白鍵聽起來沒延遲」只能抓到 > 100 ms 的問題；這支程式量到毫秒。

原理：同一個 host API 下以 playrec 同時播放一個 chirp 並錄音，
互相關找出錄音中 chirp 的位置 → 往返延遲（輸出緩衝 + 空氣傳播 + 輸入緩衝）。
它是「輸出延遲的上界」：輸入端緩衝也算進去了。實際警告延遲以 W3 的高速攝影量測為準。

    uv run python tools/audio_latency.py --list
    uv run python tools/audio_latency.py                # 自動跑每個 host API 的預設裝置
    uv run python tools/audio_latency.py --trials 20

操作：筆電喇叭音量開到約 50%，麥克風別靜音，環境保持安靜。
結果寫入 docs/devlog/w0_smoke/audio_latency_<時間>.json。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
from scipy.signal import chirp, correlate

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "docs" / "devlog" / "w0_smoke"


def make_probe(sr: int, dur: float = 0.05) -> np.ndarray:
    t = np.arange(int(sr * dur)) / sr
    sig = chirp(t, f0=1000, f1=6000, t1=dur, method="linear")
    return (0.5 * sig * np.hanning(len(t))).astype(np.float32)


def measure(in_dev: int, out_dev: int, sr: int, trials: int, blocksize: int) -> dict:
    probe = make_probe(sr)
    pad = np.zeros(int(sr * 0.6), np.float32)
    sig = np.concatenate([np.zeros(int(sr * 0.05), np.float32), probe, pad])
    lead = int(sr * 0.05)
    lat, peak_ratio = [], []
    for _ in range(trials):
        rec = sd.playrec(sig, samplerate=sr, channels=1, dtype="float32",
                         device=(in_dev, out_dev), blocksize=blocksize, latency="low")
        sd.wait()
        r = rec[:, 0]
        c = np.abs(correlate(r, probe, mode="valid"))
        k = int(np.argmax(c))
        lat.append((k - lead) / sr * 1000.0)
        peak_ratio.append(float(c[k] / (np.median(c) + 1e-12)))
        time.sleep(0.15)
    lat_a = np.asarray(lat)
    ok = np.asarray(peak_ratio) > 8.0           # 互相關峰值夠突出才算有效量測
    good = lat_a[ok]
    return {"trials": trials, "valid": int(ok.sum()),
            "roundtrip_ms_p50": float(np.median(good)) if len(good) else None,
            "roundtrip_ms_p95": float(np.percentile(good, 95)) if len(good) else None,
            "roundtrip_ms_all": [round(x, 2) for x in lat]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--trials", type=int, default=10)
    ap.add_argument("--samplerate", type=int, default=48000)
    ap.add_argument("--blocksize", type=int, default=256)
    a = ap.parse_args()

    apis = sd.query_hostapis()
    if a.list:
        for i, h in enumerate(apis):
            print(i, h["name"], "in", h["default_input_device"], "out", h["default_output_device"])
        print(sd.query_devices())
        return 0

    results = {}
    for h in apis:
        i_dev, o_dev = h["default_input_device"], h["default_output_device"]
        if i_dev < 0 or o_dev < 0:
            continue
        name = h["name"]
        i_name, o_name = sd.query_devices(i_dev)["name"], sd.query_devices(o_dev)["name"]
        print(f"[{name}] in={i_name} out={o_name}")
        try:
            results[name] = measure(i_dev, o_dev, a.samplerate, a.trials, a.blocksize)
            print("   ", {k: v for k, v in results[name].items() if k != "roundtrip_ms_all"})
        except Exception as e:  # 有些 host API（如 WDM-KS）不支援 playrec 組合
            results[name] = {"error": str(e)}
            print("    error:", e)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"audio_latency_{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.write_text(json.dumps({"samplerate": a.samplerate, "blocksize": a.blocksize,
                               "results": results}, indent=2), encoding="utf-8")
    print(f"[saved] {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
