"""T0.4 錄一段原始影片（W2 的 SessionRecorder 出現之前的臨時工具）。

    uv run python tools/record_clip.py --seconds 30 --name w0_squat_side
    → data/clips/w0_squat_side.mp4（不進 Git）

有 3 秒倒數，讓您走到定位。錄影使用與 coach 相同的攝影機設定（config 的 source.camera）。
錄完的檔案直接給 tools/knee_curve.py 用。
"""

from __future__ import annotations

import argparse
import sys
import time

import cv2

from coach.core.config import load_config
from coach.core.paths import resolve_dir
from coach.source.camera import CameraOpenError, open_camera


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=30)
    ap.add_argument("--name", default=time.strftime("clip_%Y%m%d_%H%M%S"))
    ap.add_argument("--countdown", type=float, default=3)
    ap.add_argument("--set", nargs="*", default=[], dest="cli")
    a = ap.parse_args()

    cfg = load_config(cli=a.cli)
    c = cfg.source.camera
    try:
        cap, chosen, _ = open_camera(c)
    except CameraOpenError as e:
        print(e)
        return 1
    print("[camera]", chosen.short())
    info = {"fps": chosen.fps, "width": chosen.width, "height": chosen.height}
    out = resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR") / "clips" / f"{a.name}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    vw = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), info["fps"] or c.fps,
                         (info["width"], info["height"]))
    t_start = time.perf_counter() + a.countdown
    t_end = t_start + a.seconds
    n = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            continue
        now = time.perf_counter()
        show = frame.copy()
        if now < t_start:
            cv2.putText(show, f"{t_start - now:3.1f}", (40, 120), cv2.FONT_HERSHEY_SIMPLEX, 4,
                        (0, 200, 255), 6)
        else:
            vw.write(frame)
            n += 1
            cv2.circle(show, (40, 40), 14, (0, 0, 255), -1)
        cv2.imshow("record (esc = stop)", cv2.flip(show, 1))
        if (cv2.waitKey(1) & 0xFF) == 27 or now > t_end:
            break
    vw.release()
    cap.release()
    cv2.destroyAllWindows()
    print(f"[saved] {out}  ({n} frames)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
