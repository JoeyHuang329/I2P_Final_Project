"""T1.6 驗收：地面膠帶 0/15/30/45/60/75/90° 的視角估計誤差（待查證清單 §3.3）。

    uv run python tools/view_check.py                         # 預設 0,15,...,90
    uv run python tools/view_check.py --angles 0 45 90        # 計畫書的最小版
    uv run python tools/view_check.py --profile synthetic     # 不用攝影機先跑一次流程

流程：
  1. 先正面站好，按 c 做 3 秒站立校準（HUD 顯示 calib: ok 才繼續）。
  2. 依提示站到每一條膠帶上（身體前方朝畫面右側為正角度），按空白鍵，靜止 5 秒。
  3. 結束後輸出表格：每個角度的 φ 中位數、IQR、誤差，並存成
     docs/devlog/w1_view_check/<時間>.json / .md（報告「視角穩健性」章節直接引用）。

地面標記怎麼貼：以相機光軸為 0°（腳尖朝相機），用量角器或手機指南針 app，
從站位中心畫出 15° 間隔的射線，腳尖沿射線站；+ 方向 = 您轉向自己的「左手邊」
（此時鼻子在畫面中往右偏，HUD 的 phi 應為正）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from coach.app.overlay import render
from coach.app.pipeline import Tier1Pipeline
from coach.core.config import load_config, snapshot
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.plugins import load_all

REPO = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--angles", type=float, nargs="*", default=[0, 15, 30, 45, 60, 75, 90])
    ap.add_argument("--hold", type=float, default=5.0)
    ap.add_argument("--profile", default=None)
    ap.add_argument("--set", nargs="*", default=[], dest="cli")
    a = ap.parse_args()

    import cv2

    load_all()
    cfg = load_config(profile=a.profile, cli=a.cli)
    synthetic = cfg.source.kind == "synthetic"
    if synthetic:   # 合成模式：讓測試台自己「走到」每個角度
        cfg = load_config(profile=a.profile, cli=[*a.cli, "source.synthetic.motion=idle",
                                                  "source.synthetic.seconds=100000",
                                                  "source.synthetic.yaw_deg=0"])
    src = FRAME_SOURCES.build(cfg.source, seed=cfg.run.seed, realtime=True)
    be = POSE_BACKENDS.build(cfg.perception.tier1, models_dir=cfg.paths.models_dir)
    pipe = Tier1Pipeline(cfg, be)

    results, todo = [], list(a.angles)
    state, t_hold_end, samples = "calib", 0.0, []
    if synthetic:
        pipe.start_calibration(0.0)
    win = "view check"
    for raw in src:
        if synthetic and state != "calib":
            from dataclasses import replace

            from coach.sim.rig import render as rig_render
            p = replace(src.base, yaw_deg=todo[0] if todo else 0)
            raw = type(raw)(ts=raw.ts, bgr=raw.bgr, frame_idx=raw.frame_idx,
                            truth={"pose": rig_render(p, t=raw.ts, frame_idx=raw.frame_idx,
                                                      rng=src.rng, noise_px=1.5,
                                                      noise_z_m=0.02)})
        st = pipe.step(raw)
        img = render(st, 0, 0, cfg.geometry.mirror_display, False,
                     pipe.calibration.roll_deg if pipe.calibration else None)
        if state == "calib":
            msg = "Face the camera, press c (calib) ... " + st.calib_status
            if pipe.calib_status == "ok":
                state = "wait"
        elif state == "wait":
            msg = f"Stand on the {todo[0]:+.0f} deg mark, then press SPACE"
            if synthetic:
                state, t_hold_end, samples = "hold", raw.ts + a.hold, []
        else:
            msg = f"Hold still ... {t_hold_end - raw.ts:3.1f}s"
            if st.view is not None and np.isfinite(st.view.phi):
                samples.append((st.view.phi, st.view.phi_a, st.view.phi_b, st.view.conf))
            if raw.ts >= t_hold_end:
                s = np.asarray(samples) if samples else np.full((1, 4), np.nan)
                phi = float(np.median(s[:, 0]))
                results.append({
                    "target_deg": todo[0], "phi_median": phi,
                    "phi_iqr": float(np.subtract(*np.percentile(s[:, 0], [75, 25]))),
                    "phi_a_median": float(np.median(s[:, 1])),
                    "phi_b_median": float(np.nanmedian(s[:, 2])),
                    "conf_median": float(np.median(s[:, 3])),
                    "error_deg": phi - todo[0], "n": int(len(samples))})
                print(results[-1])
                todo.pop(0)
                state = "wait"
                if not todo:
                    break
        cv2.putText(img, msg, (12, img.shape[0] - 44), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (0, 220, 255), 2)
        cv2.imshow(win, img)
        k = cv2.waitKey(1) & 0xFF
        if k in (27, ord("q")):
            break
        if k == ord("c"):
            pipe.start_calibration(raw.ts)
        if k == ord(" ") and state == "wait":
            state, t_hold_end, samples = "hold", raw.ts + a.hold, []
    src.close(); be.close(); cv2.destroyAllWindows()

    if not results:
        return 1
    out_dir = REPO / "docs" / "devlog" / "w1_view_check"
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = out_dir / time.strftime("%Y%m%d_%H%M%S")
    payload = {"results": results, "calibration": pipe.calibration.__dict__
               if pipe.calibration else None, "config": json.loads(snapshot(cfg))}
    stem.with_suffix(".json").write_text(json.dumps(payload, indent=2, default=str),
                                         encoding="utf-8")
    md = ["| target | φ median | IQR | A | B | conf | error |", "|---|---|---|---|---|---|---|"]
    md += [f"| {r['target_deg']:+.0f} | {r['phi_median']:+.1f} | {r['phi_iqr']:.1f} | "
           f"{r['phi_a_median']:.1f} | {r['phi_b_median']:+.1f} | {r['conf_median']:.2f} | "
           f"{r['error_deg']:+.1f} |" for r in results]
    errs = np.abs([r["error_deg"] for r in results])
    md.append(f"\nmax |error| = {errs.max():.1f} deg; pass (<=10) = {bool(errs.max() <= 10)}")
    stem.with_suffix(".md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md))
    return 0


if __name__ == "__main__":
    sys.exit(main())
