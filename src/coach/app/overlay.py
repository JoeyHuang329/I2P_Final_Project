"""除錯用疊圖（W1：骨架 + HUD）。正式 UI（PySide6）在 W2 之後。

★ 鏡像只發生在這裡：送進模型的影像永遠是原始方向；顯示時才 flip。
  左側身體畫藍色、右側畫橘色，並在左腕標「L」——站在鏡頭前舉起你的「左」手，
  畫面上變色的那隻手必須是藍色、標 L。這是 W1 的左右約定驗收（見 runbook）。

HUD 文字一律英文：cv2.putText 不支援中文字型，而且 src/ 禁止硬編碼中文字串。
"""

from __future__ import annotations

import cv2
import numpy as np

from coach.app.pipeline import FrameState
from coach.perception.skeletons import EDGES, joints

BLUE, ORANGE, GREEN, GREY, RED, WHITE = (
    (230, 140, 40), (40, 150, 245), (80, 200, 80), (150, 150, 150), (60, 60, 230), (240, 240, 240))


def _side_color(a: str, b: str) -> tuple[int, int, int]:
    if a.endswith("_left") and b.endswith("_left"):
        return BLUE
    if a.endswith("_right") and b.endswith("_right"):
        return ORANGE
    return GREY


def draw_skeleton(img: np.ndarray, kp_px: np.ndarray, vis: np.ndarray, skeleton: str,
                  mirror: bool, thickness: int = 3, color_override=None, min_vis: float = 0.3):
    J = joints(skeleton)
    W = img.shape[1]
    pts = kp_px.copy()
    if mirror:
        pts[:, 0] = W - 1 - pts[:, 0]
    for a, b in EDGES:
        ia, ib = getattr(J, a), getattr(J, b)
        if ia is None or ib is None or min(vis[ia], vis[ib]) < min_vis:
            continue
        if not (np.all(np.isfinite(pts[ia])) and np.all(np.isfinite(pts[ib]))):
            continue
        c = color_override or _side_color(a, b)
        cv2.line(img, tuple(int(v) for v in pts[ia]), tuple(int(v) for v in pts[ib]), c,
                 thickness, cv2.LINE_AA)
    if color_override is None and vis[J.wrist_left] >= min_vis:
        x, y = pts[J.wrist_left]
        if np.isfinite(x) and np.isfinite(y):
            cv2.putText(img, "L", (int(x) + 8, int(y)), cv2.FONT_HERSHEY_SIMPLEX, 0.9, BLUE, 2)


def draw_hud(img: np.ndarray, st: FrameState, fps: float, drops: int, mirror: bool,
             roll: float | None) -> None:
    v = st.view
    lines = [
        f"fps {fps:5.1f}  infer {st.infer_ms:5.1f} ms  drops {drops}",
        f"pose {'OK' if st.pose_raw.ok else '--'}  kp_conf {st.kp_conf:.2f}  "
        f"mirror {'on' if mirror else 'off'}",
    ]
    if v is not None:
        lines.append(f"phi {v.phi:6.1f}  (A {v.phi_a:5.1f}  B {v.phi_b:6.1f})  conf {v.conf:.2f}"
                     f"{'' if v.calibrated else '  [uncalibrated]'}")
    lines.append(f"roll {roll:+.1f}" if roll is not None else "roll -  (press c to calibrate)")
    if st.knee_deg is not None:
        lines.append(f"knee {st.knee_deg:6.1f} deg  (conf {st.knee_conf:.2f})")
    if st.torso_lean_deg is not None:
        lines.append(f"torso lean {st.torso_lean_deg:5.1f} deg")
    lines.append(f"torso {st.torso_px:6.1f} px / {st.torso_m:.3f} m   calib: {st.calib_status}")
    # 半透明底框（比文字描邊在各 OpenCV 版本上都穩定）
    h = 12 + 24 * len(lines)
    roi = img[0:h, 0:620]
    roi[:] = (roi * 0.45).astype(img.dtype)
    y = 28
    for s in lines:
        cv2.putText(img, s, (12, y), cv2.FONT_HERSHEY_SIMPLEX, 0.6, WHITE, 1, cv2.LINE_AA)
        y += 24
    help_ = "q quit | c calibrate | p profiler | r raw overlay | m mirror | s screenshot"
    cv2.putText(img, help_, (12, img.shape[0] - 14), cv2.FONT_HERSHEY_SIMPLEX, 0.5, GREY, 1,
                cv2.LINE_AA)


def render(st: FrameState, fps: float, drops: int, mirror: bool, show_raw: bool,
           roll: float | None) -> np.ndarray:
    img = st.raw.bgr.copy()
    if mirror:
        img = cv2.flip(img, 1)
    if st.pose_raw.ok:
        if show_raw:
            draw_skeleton(img, st.pose_raw.kp2d_px(), st.pose_raw.vis, st.pose_raw.skeleton,
                          mirror, thickness=1, color_override=RED)
        draw_skeleton(img, st.pose.kp2d_px(), st.pose.vis, st.pose.skeleton, mirror)
    draw_hud(img, st, fps, drops, mirror, roll)
    return img


# ═══════════════════════════════ W2：一組訓練的疊圖 ═══════════════════════════════
STATUS_COLOR = {"pass": GREEN, "fail": RED, "unknown": GREY}
STATUS_MARK = {"pass": "OK", "fail": "--", "unknown": "??"}
PHASE_COLOR = {"SETUP": GREY, "TOP": WHITE, "DESCEND": ORANGE, "BOTTOM": RED, "ASCEND": BLUE}


def _panel(img, x0, y0, x1, y1, alpha=0.5):
    roi = img[max(y0, 0):y1, max(x0, 0):x1]
    roi[:] = (roi * (1 - alpha)).astype(img.dtype)


def draw_guide(img: np.ndarray, exercise: str, extent: tuple[float, float]) -> None:
    """半透明人形引導框：人應該站在框內、大小介於內外框之間（body_extent）。"""
    h, w = img.shape[:2]
    lo, hi = extent
    lying = exercise in ("pushup", "plank")
    overlay = img.copy()
    for frac, th in ((hi, 2), (lo, 1)):
        if lying:
            bw, bh = int(frac * w), int(frac * w * 0.35)
        else:
            bh, bw = int(frac * h), int(frac * h * 0.42)
        x0, y0 = (w - bw) // 2, (h - bh) // 2
        cv2.rectangle(overlay, (x0, y0), (x0 + bw, y0 + bh), (200, 200, 200), th, cv2.LINE_AA)
    if not lying:
        cx, top = w // 2, (h - int(hi * h)) // 2
        cv2.circle(overlay, (cx, top + int(0.07 * hi * h)), int(0.05 * hi * h), (200, 200, 200), 1,
                   cv2.LINE_AA)
    cv2.addWeighted(overlay, 0.6, img, 0.4, 0, dst=img)


def draw_checklist(img: np.ndarray, report) -> None:
    h, w = img.shape[:2]
    x0, y0 = w - 330, 10
    rows = report.checks if report is not None else []
    _panel(img, x0 - 8, y0, w - 6, y0 + 34 + 24 * len(rows))
    title = "SETUP CHECK"
    if report is not None and report.all_pass:
        title += f"  hold {report.held_s:.1f}s"
    cv2.putText(img, title, (x0, y0 + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, WHITE, 1, cv2.LINE_AA)
    for i, c in enumerate(rows):
        y = y0 + 46 + 24 * i
        val = "" if c.value is None else (f"{c.value:.2f}" if isinstance(c.value, float) else f"{c.value}")
        txt = f"[{STATUS_MARK[c.status]}] {c.name:<13} {val:>7} {c.reason}"
        cv2.putText(img, txt, (x0, y), cv2.FONT_HERSHEY_SIMPLEX, 0.48, STATUS_COLOR[c.status], 1,
                    cv2.LINE_AA)


def draw_counter(img: np.ndarray, session) -> None:
    fsm = session.fsm
    h, w = img.shape[:2]
    _panel(img, w - 330, h - 190, w - 6, h - 40)
    cv2.putText(img, f"{fsm.reps_valid} / {fsm.reps_attempted}", (w - 315, h - 120),
                cv2.FONT_HERSHEY_SIMPLEX, 1.8, GREEN, 3, cv2.LINE_AA)
    cv2.putText(img, "valid / attempted", (w - 315, h - 95), cv2.FONT_HERSHEY_SIMPLEX, 0.5, GREY,
                1, cv2.LINE_AA)
    ph = fsm.phase.value
    cv2.putText(img, ph, (w - 120, h - 160), cv2.FONT_HERSHEY_SIMPLEX, 0.7,
                PHASE_COLOR.get(ph, WHITE), 2, cv2.LINE_AA)
    r = fsm.last_rep
    if r is not None:
        msg = "VALID" if r.valid else ",".join(r.reasons)
        cv2.putText(img, f"#{r.index} {msg}", (w - 315, h - 70), cv2.FONT_HERSHEY_SIMPLEX, 0.55,
                    GREEN if r.valid else RED, 1, cv2.LINE_AA)
        cv2.putText(img, f"min {r.rom_min:.0f}  ecc {r.ecc_s:.1f}s  pause {r.pause_s:.1f}s  "
                         f"con {r.con_s:.1f}s", (w - 315, h - 50), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    WHITE, 1, cv2.LINE_AA)


def draw_sparkline(img: np.ndarray, session) -> None:
    """主訊號最近幾秒 + FSM 閾值線（T2.4 調參時一眼看出閾值放得對不對）。"""
    hist = session.history
    if len(hist) < 2:
        return
    c = session.fsm_cfg
    h, w = img.shape[:2]
    x0, y0, x1, y1 = 12, h - 200, 460, h - 40
    _panel(img, x0 - 4, y0 - 4, x1 + 4, y1 + 4)
    vmin, vmax = min(c.bottom_enter - 30, 40), max(c.top_enter + 15, 185)
    t_end, span = hist[-1][0], session.cfg.ui.sparkline_s

    def X(t):
        return int(x1 - (t_end - t) / span * (x1 - x0))

    def Y(v):
        return int(y1 - (v - vmin) / (vmax - vmin) * (y1 - y0))

    for val, col, name in ((c.top_enter, GREEN, "top"), (c.descend_enter, ORANGE, "desc"),
                           (c.bottom_exit, BLUE, "exit"), (c.bottom_enter, RED, "bottom")):
        cv2.line(img, (x0, Y(val)), (x1, Y(val)), col, 1, cv2.LINE_AA)
        cv2.putText(img, f"{name} {val:.0f}", (x0 + 2, Y(val) - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.35,
                    col, 1, cv2.LINE_AA)
    prev = None
    for t, v, ph in hist:
        if v is None:
            prev = None
            continue
        p = (X(t), Y(v))
        if prev is not None:
            cv2.line(img, prev, p, PHASE_COLOR.get(ph, WHITE), 2, cv2.LINE_AA)
        prev = p
    cv2.putText(img, c.signal, (x1 - 110, y0 + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, WHITE, 1,
                cv2.LINE_AA)


def draw_session(img: np.ndarray, session, tick, mirror: bool) -> None:
    if session.state == "setup":
        draw_guide(img, session.exercise, tuple(session.cfg.setup.body_extent))
    draw_checklist(img, tick.setup if tick is not None else None)
    draw_counter(img, session)
    draw_sparkline(img, session)
    if session.state == "setup":
        h, w = img.shape[:2]
        cv2.putText(img, "GET INTO POSITION", (w // 2 - 150, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.9,
                    (0, 220, 255), 2, cv2.LINE_AA)
