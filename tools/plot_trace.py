"""畫 `coach --log-csv` 的逐幀紀錄（T1.4 轉圈驗收、T1.6 視角、T1.3 濾波）。

    uv run python -m coach --log-csv data/traces/turn.csv          # 在鏡頭前慢慢原地轉一圈（約 10–15 秒）
    uv run python tools/plot_trace.py data/traces/turn.csv

輸出 <csv 同名>.png 並印出「跳變」統計：
* 面向方位角 φ_B 展開（unwrap）後應該是一條平滑、單調、總量約 ±360° 的曲線；
* 相鄰兩幀差 > 30° 的次數 = 跳變次數。轉圈驗收：跳變 = 0（背對相機那一段 MediaPipe
  常會左右對調，若只在背對時出現，記進 devlog 即可，這是模型限制不是座標系錯誤）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv", type=Path)
    a = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    d = np.genfromtxt(a.csv, delimiter=",", names=True)
    t = d["ts"] - d["ts"][0]
    ok = d["ok"] > 0
    phib = d["phi_b"]
    valid = ok & np.isfinite(phib)
    unwrapped = np.full_like(phib, np.nan)
    unwrapped[valid] = np.degrees(np.unwrap(np.radians(phib[valid])))
    jumps = int((np.abs(np.diff(unwrapped[valid])) > 30).sum()) if valid.sum() > 1 else 0
    total = float(unwrapped[valid][-1] - unwrapped[valid][0]) if valid.sum() > 1 else 0.0

    fig, ax = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
    ax[0].plot(t, unwrapped, color="#1f5fa8", lw=1.5, label="phi_B unwrapped (3D facing)")
    ax[0].plot(t, d["phi"], color="#e67e22", lw=0.8, label="phi fused")
    ax[0].set_ylabel("azimuth (deg)")
    ax[0].legend(fontsize=8)
    ax[0].set_title(f"{a.csv.name}: total rotation {total:+.0f} deg, jumps>30deg: {jumps}")
    for col, c in (("fwd_x", "#c0392b"), ("fwd_y", "#27ae60"), ("fwd_z", "#2c3e50")):
        ax[1].plot(t, d[col], color=c, lw=1, label=col)
    ax[1].set_ylabel("forward vector (camera coords)")
    ax[1].legend(fontsize=8)
    ax[2].plot(t, d["view_conf"], color="#555", lw=1, label="view conf")
    ax[2].plot(t, d["kp_conf"], color="#8e44ad", lw=1, label="kp conf")
    ax[2].set_ylim(0, 1.05)
    ax[2].set_xlabel("time (s)")
    ax[2].legend(fontsize=8)
    fig.tight_layout()
    out = a.csv.with_suffix(".png")
    fig.savefig(out, dpi=130)
    print(f"total rotation {total:+.1f} deg, jumps {jumps}, pose ok {ok.mean():.0%}")
    print(f"[saved] {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
