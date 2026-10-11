"""T0.1 最小迴圈驗證（Windows 原生）——目的在「證偽」，不是開發。

要驗證的命題：在 Windows 原生 Python 中，能以穩定 30 fps 擷取影像，
並在按鍵後主觀無延遲地聽到聲音。

    uv run python tools/smoke_test.py                       # api/index 皆 auto
    uv run python tools/smoke_test.py --api msmf --index 0  # 指定組合（先跑 camera_probe）
    uv run python tools/smoke_test.py --api dshow --index 1 # 例：USB webcam 走 DSHOW

api=auto：Windows 上依序試 MSMF、DSHOW；index=auto：從 0 往上試（內建優先、USB 備援）。
    uv run python tools/smoke_test.py --minutes 5           # 5 分鐘耐久（通過標準之一）
    uv run python tools/smoke_test.py --list-audio          # 列出音訊 host API / 裝置

按鍵：空白鍵 = 嗶一聲（量 dispatch 時間）、p = 印統計、s = 截圖、Esc/q = 結束。
結束時把統計寫進 docs/devlog/w0_smoke/<時間>_<api>.json（報告的證據，請 commit）。

通過標準（計畫 T0.1）：read 平均 < 35 ms、p95 < 50 ms；實際 FPS ≥ 28；5 分鐘不掉幀。
注意：這裡刻意「不」用 coach.source.camera 的背景擷取執行緒——
我們要量的是 cap.read() 本身的行為，才知道背景執行緒是不是必要。
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import platform
import sys
import time
from pathlib import Path

os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")  # 必須在 import cv2 之前

import cv2  # noqa: E402
import numpy as np  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
OUT_DIR = REPO / "docs" / "devlog" / "w0_smoke"


def list_audio() -> None:
    import sounddevice as sd

    for i, h in enumerate(sd.query_hostapis()):
        print(f"[hostapi {i}] {h['name']}  default_out={h['default_output_device']}")
    print(sd.query_devices())


def make_beep(sr: int, freq: float = 880.0, dur: float = 0.08) -> np.ndarray:
    t = np.arange(0, dur, 1 / sr)
    env = np.minimum(1.0, np.minimum(t, dur - t) / 0.005)       # 5 ms 淡入淡出，避免爆音
    return (0.25 * env * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default="auto", help="auto or an integer")
    ap.add_argument("--api", choices=["auto", "msmf", "dshow", "any"], default="auto")
    ap.add_argument("--prefer-external", action="store_true", help="try USB (higher index) first")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--fourcc", default="MJPG")
    ap.add_argument("--minutes", type=float, default=0.0, help="0 = run until Esc")
    ap.add_argument("--audio-device", type=int, default=None)
    ap.add_argument("--blocksize", type=int, default=256)
    ap.add_argument("--samplerate", type=int, default=48000)
    ap.add_argument("--list-audio", action="store_true")
    a = ap.parse_args()
    if a.index != "auto":
        a.index = int(a.index)

    if a.list_audio:
        list_audio()
        return 0

    from types import SimpleNamespace

    from coach.source.camera import CameraOpenError, open_camera

    cam_cfg = SimpleNamespace(index=a.index, max_index=4, prefer_external=a.prefer_external,
                              width=a.width, height=a.height, fps=a.fps, api=a.api,
                              fourcc=a.fourcc or None, warmup_s=3.0)
    try:
        cap, chosen, attempts = open_camera(cam_cfg)
    except CameraOpenError as e:
        print(e)
        return 1
    for att in attempts:
        print("  try", att.short())
    negotiated = {"width": chosen.width, "height": chosen.height, "fps": chosen.fps,
                  "fourcc": chosen.fourcc, "backend": chosen.backend, "index": chosen.index,
                  "api": chosen.api, "open_ms": round(chosen.open_ms)}
    print("[camera] negotiated", negotiated)

    import sounddevice as sd

    beep = make_beep(a.samplerate)
    stream = sd.OutputStream(samplerate=a.samplerate, channels=1, dtype="float32",
                             blocksize=a.blocksize, latency="low", device=a.audio_device)
    stream.start()
    dev = sd.query_devices(stream.device)
    host = sd.query_hostapis(dev["hostapi"])["name"]
    print(f"[audio] {dev['name']} via {host}  reported output latency "
          f"{stream.latency * 1000:.1f} ms  blocksize {a.blocksize}")

    read_ms: collections.deque[float] = collections.deque(maxlen=100000)
    stamps: list[float] = []
    dispatch_ms: list[float] = []
    fails = 0
    t_end = time.perf_counter() + a.minutes * 60 if a.minutes > 0 else None
    t0 = time.perf_counter()
    win = "smoke (space=beep, p=stats, s=screenshot, esc=quit)"
    while True:
        t1 = time.perf_counter()
        ok, frame = cap.read()
        t2 = time.perf_counter()
        if not ok:
            fails += 1
            if fails > 30:
                print("too many read failures")
                break
            continue
        read_ms.append((t2 - t1) * 1000)
        stamps.append(t2)
        recent = np.asarray(list(read_ms)[-120:])
        fps = (len(stamps[-60:]) - 1) / max(stamps[-1] - stamps[-60:][0], 1e-6) \
            if len(stamps) > 1 else 0
        txt = f"read {recent.mean():5.1f} ms  p95 {np.percentile(recent, 95):5.1f}  fps {fps:4.1f}"
        cv2.putText(frame, txt, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 0), 4)
        cv2.putText(frame, txt, (20, 40), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
        cv2.imshow(win, frame)
        k = cv2.waitKey(1) & 0xFF
        if k == ord(" "):
            t = time.perf_counter()
            stream.write(beep)
            dispatch_ms.append((time.perf_counter() - t) * 1000)
            print(f"audio dispatch {dispatch_ms[-1]:.1f} ms")
        elif k == ord("p"):
            a_ = np.asarray(read_ms)
            print(f"read mean {a_.mean():.1f} p95 {np.percentile(a_, 95):.1f} n={len(a_)}")
        elif k == ord("s"):
            OUT_DIR.mkdir(parents=True, exist_ok=True)
            cv2.imwrite(str(OUT_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{chosen.api}.png"), frame)
        elif k in (27, ord("q")):
            break
        if t_end and time.perf_counter() > t_end:
            break

    wall = time.perf_counter() - t0
    stream.stop()
    stream.close()
    cap.release()
    cv2.destroyAllWindows()

    arr = np.asarray(read_ms)
    gaps = np.diff(np.asarray(stamps)) if len(stamps) > 1 else np.zeros(1)
    nominal = 1.0 / (negotiated["fps"] or a.fps)
    summary = {
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0], "platform": platform.platform(),
        "opencv": cv2.__version__, "api": chosen.api, "negotiated": negotiated,
        "frames": int(len(arr)), "wall_s": round(wall, 2),
        "fps_actual": round(len(arr) / wall, 2) if wall else 0,
        "read_ms": {"mean": float(arr.mean()), "p50": float(np.percentile(arr, 50)),
                    "p95": float(np.percentile(arr, 95)), "max": float(arr.max())},
        "late_frames_gt_1p5x_period": int((gaps > 1.5 * nominal).sum()),
        "read_failures": fails,
        "audio": {"device": dev["name"], "hostapi": host, "blocksize": a.blocksize,
                  "reported_latency_ms": round(stream.latency * 1000, 2),
                  "dispatch_ms": dispatch_ms},
        "pass": bool(arr.mean() < 35 and np.percentile(arr, 95) < 50
                     and len(arr) / wall >= 0.93 * (negotiated["fps"] or a.fps)),
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"{time.strftime('%Y%m%d_%H%M%S')}_{chosen.api}.json"
    out.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"[saved] {out}")
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
