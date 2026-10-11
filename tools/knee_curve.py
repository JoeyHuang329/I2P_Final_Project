"""T0.4 親眼看訊號：離線跑 MediaPipe（走與即時完全相同的 Tier1Pipeline），畫膝角曲線。

    uv run python tools/knee_curve.py data/clips/w0_squat_side.mp4
    uv run python tools/knee_curve.py --synthetic            # 沒有影片時先看合成版長什麼樣

輸出（預設 docs/devlog/w0_knee/）：
    <name>.csv   逐幀：t, 原始膝角, 濾波後膝角, 信心
    <name>.png   上：原始 vs 濾波；下：抖動殘差。自動標出偵測到的 rep 底部
    <name>.json  曲線的三個特徵（計畫 T0.4 要您「講得出來」的那三件事）：
                 1. 站直時的膝角（真的有 170° 嗎？）            → standing_deg_p90
                 2. 每一下底部的極小值與其分散度                  → bottoms_deg, bottom_spread
                 3. 曲線有多抖（靜止段殘差 RMS，濾波前/後）       → jitter_rms_raw / _filtered
                 另附 rep 數與建議的 FSM 起始閾值（W2 T2.4 擬合的起點，不是答案）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks, savgol_filter

from coach.app.pipeline import Tier1Pipeline
from coach.core.config import load_config
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.geometry.angles import fused_angle
from coach.perception.skeletons import joints
from coach.plugins import load_all

REPO = Path(__file__).resolve().parents[1]


def collect(cfg) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    load_all()
    src = FRAME_SOURCES.build(cfg.source, seed=cfg.run.seed, realtime=False)
    be = POSE_BACKENDS.build(cfg.perception.tier1, models_dir=cfg.paths.models_dir)
    pipe = Tier1Pipeline(cfg, be)
    J = joints(be.skeleton)
    ts, raw, filt, conf = [], [], [], []
    for fr in src:
        st = pipe.step(fr)
        ts.append(fr.ts)
        if not st.pose_raw.ok:
            raw.append(np.nan); filt.append(np.nan); conf.append(0.0)
            continue
        r, _ = fused_angle(st.pose_raw.kp2d_px(), st.pose_raw.vis,
                           (J.hip_left, J.knee_left, J.ankle_left),
                           (J.hip_right, J.knee_right, J.ankle_right),
                           cfg.filtering.min_visibility)
        raw.append(np.nan if r is None else r)
        filt.append(np.nan if st.knee_deg is None else st.knee_deg)
        conf.append(st.knee_conf)
    src.close(); be.close()
    return np.asarray(ts), np.asarray(raw), np.asarray(filt), np.asarray(conf)


def analyse(ts, raw, filt) -> dict:
    ok = np.isfinite(filt)
    if ok.sum() < 30:
        return {"error": "too few valid frames"}
    f = np.interp(ts, ts[ok], filt[ok])
    fps = 1.0 / np.median(np.diff(ts))
    # rep 底部 = 濾波後曲線的局部極小，顯著度 ≥ 30°，間隔 ≥ 0.8 s
    bottoms, _ = find_peaks(-f, prominence=30, distance=max(int(0.8 * fps), 1))
    standing = float(np.percentile(f, 90))
    win = max(int(0.5 * fps) | 1, 5)
    ok_r = np.isfinite(raw)
    rr = np.interp(ts, ts[ok_r], raw[ok_r])
    resid_raw = rr - savgol_filter(rr, win, 2)
    resid_f = f - savgol_filter(f, win, 2)
    bvals = f[bottoms]
    out = {
        "frames": int(len(ts)), "valid_ratio": float(ok.mean()), "fps": float(fps),
        "standing_deg_p90": standing,
        "reps_detected": int(len(bottoms)),
        "bottoms_deg": [round(float(x), 1) for x in bvals],
        "bottom_spread_deg": float(np.ptp(bvals)) if len(bvals) else None,
        "jitter_rms_raw_deg": float(np.sqrt(np.mean(resid_raw ** 2))),
        "jitter_rms_filtered_deg": float(np.sqrt(np.mean(resid_f ** 2))),
    }
    if len(bvals):
        # 只是 W2 擬合的「起點」：底部閾值放在最淺一下之上 5°，頂部放在站姿之下 8°
        out["suggested_start"] = {"bottom_enter": round(float(bvals.max()) + 5, 0),
                                  "top_enter": round(standing - 8, 0)}
    out["_bottom_idx"] = bottoms.tolist()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", nargs="?")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--out-dir", type=Path, default=REPO / "docs" / "devlog" / "w0_knee")
    ap.add_argument("--set", nargs="*", default=[], dest="cli")
    a = ap.parse_args()

    if a.synthetic:
        cfg = load_config(profile="synthetic",
                          cli=["source.synthetic.motion=squat", "source.synthetic.seconds=15",
                               "source.synthetic.noise_px=2.5", *a.cli])
        name = "synthetic_squat"
    elif a.video:
        cfg = load_config(profile="headless_eval", cli=[f"source.video.path={a.video}", *a.cli])
        name = Path(a.video).stem
    else:
        ap.error("give a video path or --synthetic")

    ts, raw, filt, conf = collect(cfg)
    stats = analyse(ts, raw, filt)
    a.out_dir.mkdir(parents=True, exist_ok=True)
    np.savetxt(a.out_dir / f"{name}.csv", np.c_[ts, raw, filt, conf], delimiter=",",
               header="t,knee_raw,knee_filtered,conf", comments="", fmt="%.4f")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(2, 1, figsize=(11, 6), sharex=True,
                           gridspec_kw={"height_ratios": [3, 1]})
    ax[0].plot(ts, raw, lw=0.8, color="#bbbbbb", label="raw")
    ax[0].plot(ts, filt, lw=1.6, color="#1f5fa8", label="One Euro (stable branch)")
    b = stats.get("_bottom_idx", [])
    if b:
        ax[0].plot(ts[b], filt[b], "v", color="#c0392b", label="detected bottoms")
    ax[0].axhline(stats.get("standing_deg_p90", np.nan), ls=":", color="#555", lw=1)
    ax[0].set_ylabel("knee angle (deg)")
    ax[0].legend(loc="lower right", fontsize=8)
    ax[0].set_title(f"{name}: {stats.get('reps_detected', 0)} reps, "
                    f"standing p90 {stats.get('standing_deg_p90', float('nan')):.0f} deg")
    ax[1].plot(ts, raw - filt, lw=0.7, color="#888")
    ax[1].set_ylabel("raw - filt")
    ax[1].set_xlabel("time (s)")
    fig.tight_layout()
    fig.savefig(a.out_dir / f"{name}.png", dpi=130)

    stats.pop("_bottom_idx", None)
    (a.out_dir / f"{name}.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))
    print(f"[saved] {a.out_dir / name}.(csv|png|json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
