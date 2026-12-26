"""除錯用疊圖（W1：骨架 + HUD）。正式 UI（PySide6）在 W2 之後。

★ 鏡像只發生在這裡：送進模型的影像永遠是原始方向；顯示時才 flip。
  左側身體畫藍色、右側畫橘色，並在左腕標「L」——站在鏡頭前舉起你的「左」手，
  畫面上變色的那隻手必須是藍色、標 L。這是 W1 的左右約定驗收（見 runbook）。

除錯 HUD（左上數字）一律英文。一組訓練的疊圖（W2–W3）走 i18n：中文由 app/text.py 用系統字型畫，
找不到 CJK 字型時自動退回英文。src/ 禁止硬編碼中文字串——字串都在 i18n/*.yaml。
"""

from __future__ import annotations

import cv2
import numpy as np

from coach import i18n
from coach.app.pipeline import FrameState
from coach.app.text import cjk_available, drawn, put_text, text_width
from coach.perception.skeletons import EDGES, joints

BLUE, ORANGE, GREEN, GREY, RED, WHITE = (
    (230, 140, 40), (40, 150, 245), (80, 200, 80), (150, 150, 150), (60, 60, 230), (240, 240, 240))
CANVAS_GREY = 40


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


def draw_figure(img: np.ndarray, kp_px: np.ndarray, vis: np.ndarray, skeleton: str, mirror: bool, min_vis: float = 0.3) -> None:
    """沒有影像時（手機鏡頭），在骨架底下畫一個有厚度的人形，遠看也認得出動作。"""
    J, pts, fill = joints(skeleton), kp_px.copy(), (105, 95, 85)
    if mirror:
        pts[:, 0] = img.shape[1] - 1 - pts[:, 0]
    at = lambda n: pts[getattr(J, n)]                                                    # noqa: E731
    seen = lambda *ns: all(vis[getattr(J, n)] >= min_vis and np.isfinite(at(n)).all() for n in ns)      # noqa: E731
    core = ("shoulder_left", "shoulder_right", "hip_right", "hip_left")
    if not seen(*core):
        return
    top, low = (at(core[0]) + at(core[1])) / 2, (at(core[2]) + at(core[3])) / 2
    torso = float(np.linalg.norm(top - low))
    if not 10 < torso < 2 * max(img.shape[:2]):
        return
    p = lambda v: tuple(int(x) for x in v)                                               # noqa: E731
    cv2.fillConvexPoly(img, cv2.convexHull(np.array([p(at(n)) for n in core], np.int32)), fill, cv2.LINE_AA)
    cv2.line(img, p(top), p(low), fill, max(2, int(torso * .34)), cv2.LINE_AA)
    for a, b, w in (("shoulder", "elbow", .17), ("elbow", "wrist", .13), ("hip", "knee", .24), ("knee", "ankle", .17)):
        for side in ("left", "right"):
            if seen(f"{a}_{side}", f"{b}_{side}"):
                cv2.line(img, p(at(f"{a}_{side}")), p(at(f"{b}_{side}")), fill, max(2, int(torso * w)), cv2.LINE_AA)
    nose = getattr(J, "nose", None)
    if nose is not None and vis[nose] >= min_vis and np.isfinite(pts[nose]).all():
        cv2.circle(img, p(pts[nose]), max(3, int(torso * .2)), fill, -1, cv2.LINE_AA)


def draw_hud(img: np.ndarray, st: FrameState, fps: float, drops: int, mirror: bool,
             roll: float | None) -> None:
    v = st.view
    lines = [
        f"fps {fps:5.1f}  infer {st.infer_ms:5.1f} ms  drops {drops}",
        f"pose {'OK' if st.pose_raw.ok else '--'}  kp_conf {st.kp_conf:.2f}  "
        f"mirror {'on' if mirror else 'off'}",
    ]
    if st.pose_raw.tracking_status and st.pose_raw.tracking_status != "locked":
        lines.append("Tracking paused: " + st.pose_raw.tracking_status)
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
    put_text(img, i18n.t("hud.help"), (12, img.shape[0] - 14), 0.5, GREY)


def base_image(st: FrameState, mirror: bool) -> np.ndarray:
    """疊圖的底：原始影像（依設定鏡像）；手機鏡頭沒有影像 → 同尺寸的深色底。"""
    if st.raw.bgr is None:
        w, h = st.raw.size
        return np.full((h, w, 3), CANVAS_GREY, np.uint8)
    img = st.raw.bgr.copy()
    return cv2.flip(img, 1) if mirror else img


@drawn
def render(st: FrameState, fps: float, drops: int, mirror: bool, show_raw: bool,
           roll: float | None) -> np.ndarray:
    img = base_image(st, mirror)
    if st.pose_raw.ok:
        if show_raw:
            draw_skeleton(img, st.pose_raw.kp2d_px(), st.pose_raw.vis, st.pose_raw.skeleton,
                          mirror, thickness=1, color_override=RED)
        draw_skeleton(img, st.pose.kp2d_px(), st.pose.vis, st.pose.skeleton, mirror)
    draw_hud(img, st, fps, drops, mirror, roll)
    return img


# ═══════════════════════════════ W2–W3：一組訓練的疊圖 ═══════════════════════════════
STATUS_COLOR = {"pass": GREEN, "fail": RED, "unknown": GREY}
STATUS_MARK = {"pass": "OK", "fail": "--", "unknown": "??"}
PHASE_COLOR = {"SETUP": GREY, "TOP": WHITE, "DESCEND": ORANGE, "BOTTOM": RED, "ASCEND": BLUE,
               "HOLD": GREEN, "BROKEN": RED}
YELLOW = (0, 220, 255)


def _panel(img, x0, y0, x1, y1, alpha=0.5):
    roi = img[max(y0, 0):y1, max(x0, 0):x1]
    roi[:] = (roi * (1 - alpha)).astype(img.dtype)


def _reason_text(code: str) -> str:
    return i18n.t(f"reason.{code}") if code else ""


def draw_guide(img: np.ndarray, exercise: str, extent: tuple[float, float]) -> None:
    """半透明人形引導框：人應該在框內、大小介於內外框之間（body_extent）。"""
    h, w = img.shape[:2]
    lo, hi = extent
    lying = exercise in ("pushup", "plank", "leg_raise")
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


@drawn
def draw_checklist(img: np.ndarray, report) -> None:
    h, w = img.shape[:2]
    x0, y0 = w - 470, 10                       # v1：說明含數值，面板加寬
    rows = report.checks if report is not None else []
    _panel(img, x0 - 8, y0, w - 6, y0 + 36 + 26 * len(rows))
    title = i18n.t("setup.title")
    if report is not None and report.all_pass:
        title += "  " + i18n.t("setup.hold", s=f"{report.held_s:.1f}")
    put_text(img, title, (x0, y0 + 24), 0.6, WHITE)
    for i, c in enumerate(rows):
        y = y0 + 50 + 26 * i
        from coach.app.setup_text import describe
        txt = f"[{STATUS_MARK[c.status]}] {i18n.t('check.' + c.name)}  " + \
            (describe(c) if c.status == "fail" else "")
        put_text(img, txt, (x0, y), 0.5, STATUS_COLOR[c.status])


@drawn
def draw_explanation(img: np.ndarray, st: FrameState, session, mirror: bool) -> None:
    """C1：剛才那一下不算 → 相關肢段標紅，旁邊寫「這一下最低 112°」。

    這時人已經回到起始姿勢，所以不在現在的關節上畫角度弧，會和畫面矛盾。
    文字在鏡像之後才畫，不會左右顛倒；手機鏡頭沒有影像時畫在深色底上。
    """
    from coach.app.explain_text import anchors_for, edges_for, shown_card

    c = shown_card(session)
    if c is None or c["valid"] or session.shown_explanation()[0] > session.cfg.ui.explain_joint_s:
        return
    h, w = img.shape[:2]
    at = None
    if st.pose_raw.ok:
        J, pts, vis = joints(st.pose.skeleton), st.pose.kp2d_px().copy(), st.pose.vis
        if mirror:
            pts[:, 0] = w - 1 - pts[:, 0]
        seen = lambda i: vis[i] >= 0.3 and np.isfinite(pts[i]).all()          # noqa: E731
        for a, b in edges_for(c["joint"], st.pose.skeleton):
            if seen(a) and seen(b):
                cv2.line(img, tuple(int(v) for v in pts[a]), tuple(int(v) for v in pts[b]), RED, 9, cv2.LINE_AA)
        idx = [i for i in (getattr(J, n) for n in anchors_for(c["joint"])) if seen(i)]
        if idx:
            at = pts[max(idx, key=lambda i: vis[i])]
    label = c["label"] if cjk_available() else c["label"].replace("\u00b0", " deg")
    scale = max(0.6, 1.3 * h / 720)
    tw, th = text_width(label, scale, 2), int(40 * scale)
    x, y = (w // 2 - tw // 2, int(0.3 * h)) if at is None else (int(at[0]) + 24, int(at[1]))
    x, y = int(np.clip(x, 8, max(8, w - tw - 8))), int(np.clip(y, th + 8, h - 12))
    _panel(img, x - 8, y - th, x + tw + 8, y + th // 3, alpha=0.65)
    put_text(img, label, (x, y), scale, WHITE, 2)


@drawn
def draw_counter(img: np.ndarray, session) -> None:
    h, w = img.shape[:2]
    _panel(img, w - 360, h - 200, w - 6, h - 40)
    ph = session.phase
    put_text(img, i18n.t(f"phase.{session.phase_label}"), (w - 345 if session.exercise == "burpee" else w - 150, h - 168), 0.7, PHASE_COLOR.get(ph, WHITE), 2)
    if session.is_hold:
        hs = session.hold
        cv2.putText(img, f"{hs.total_s:4.0f}s / {hs.effective_s:4.0f}s", (w - 345, h - 120),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.3, GREEN, 3, cv2.LINE_AA)
        put_text(img, f"{i18n.t('hold.total')} / {i18n.t('hold.effective')}", (w - 345, h - 92),
                 0.5, GREY)
        if hs.breaks:
            b = hs.breaks[-1]
            put_text(img, f"{i18n.t('hold.breaks', n=len(hs.breaks))}: {_reason_text(b.reason)}",
                     (w - 345, h - 64), 0.55, RED)
        return
    fsm = session.fsm
    cv2.putText(img, f"{fsm.reps_valid} / {fsm.reps_attempted}", (w - 345, h - 120),
                cv2.FONT_HERSHEY_SIMPLEX, 1.8, GREEN, 3, cv2.LINE_AA)
    put_text(img, i18n.t("counter.valid_attempted"), (w - 345, h - 92), 0.5, GREY)
    r = fsm.last_rep
    if r is not None:
        msg = i18n.t("rep.valid") if r.valid else ", ".join(_reason_text(x) for x in r.reasons)
        put_text(img, f"#{r.index} {msg}", (w - 345, h - 66), 0.55, GREEN if r.valid else RED)
        if "LOST_TRACKING" in r.reasons:          # 看不到時量到的角度不可信
            return
        cv2.putText(img, f"min {r.rom_min:.0f}  ecc {r.ecc_s:.1f}s  pause {r.pause_s:.1f}s  "
                         f"con {r.con_s:.1f}s", (w - 345, h - 48), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                    WHITE, 1, cv2.LINE_AA)


def _threshold_lines(session):
    if session.exercise == "burpee":
        return [], (-0.5, 4.5)
    if session.is_hold:
        lo, hi = session.hold_cfg.band
        return [(hi, RED, "sag"), (0.0, GREY, "0"), (lo, ORANGE, "pike")], (lo - 15, hi + 15)
    c = session.fsm_cfg
    lines = [(c.top_enter, GREEN, "top"), (c.descend_enter, ORANGE, "desc"),
             (c.bottom_exit, BLUE, "exit"), (c.bottom_enter, RED, "bottom")]
    return lines, (min(c.bottom_enter - 30, 40), max(c.top_enter + 15, 185))


def draw_sparkline(img: np.ndarray, session) -> None:
    """主訊號最近幾秒 + 閾值線（T2.4 / T3.2 調參時一眼看出閾值放得對不對）。"""
    hist = session.history
    if len(hist) < 2:
        return
    lines, (vmin, vmax) = _threshold_lines(session)
    h, w = img.shape[:2]
    x0, y0, x1, y1 = 12, h - 200, 460, h - 40
    _panel(img, x0 - 4, y0 - 4, x1 + 4, y1 + 4)
    t_end, span = hist[-1][0], session.cfg.ui.sparkline_s

    def X(t):
        return int(x1 - (t_end - t) / span * (x1 - x0))

    def Y(v):
        return int(y1 - (np.clip(v, vmin, vmax) - vmin) / (vmax - vmin) * (y1 - y0))

    for val, col, name in lines:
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
    cv2.putText(img, session.signal_name, (x1 - 130, y0 + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45,
                WHITE, 1, cv2.LINE_AA)


@drawn
def draw_warning(img: np.ndarray, session, now: float, show_s: float = 2.0) -> None:
    """最近一次偵測結果（例：棒式塌腰）：畫面上方顯示 show_s 秒，文字與語音同一句。"""
    d = session.last_detection
    if d is None or now - d.t_confirm > show_s:
        return
    h, w = img.shape[:2]
    msg = i18n.cue_text(d.cue) if d.cue else i18n.t(f"det.{d.code}")
    conf = "conf.high" if d.confidence >= 0.8 else ("conf.medium" if d.confidence >= 0.5 else "conf.low")
    _panel(img, w // 2 - 260, 52, w // 2 + 260, 128, alpha=0.6)
    put_text(img, f"{d.level}  {msg}", (w // 2 - 245, 92), 0.8, RED, 2)
    put_text(img, i18n.t(conf), (w // 2 - 245, 118), 0.45, GREY)


def draw_flash(img: np.ndarray) -> None:
    """T3.6 高速攝影用：提示觸發的那一幀把畫面邊框塗白（手機 240 fps 看得到）。"""
    h, w = img.shape[:2]
    cv2.rectangle(img, (0, 0), (w - 1, h - 1), (255, 255, 255), 40)


@drawn
def draw_status_line(img: np.ndarray, audio_on: bool | None, missing: int = 0) -> None:
    h, w = img.shape[:2]
    parts = [i18n.t("lang.name")]
    if audio_on is not None:
        parts.append(i18n.t("audio.on" if audio_on else "audio.off"))
    if missing:
        parts.append(i18n.t("audio.missing", n=missing))
    put_text(img, "  |  ".join(parts), (w - 520, h - 14), 0.45, GREY)


@drawn
def draw_prescription(img: np.ndarray, session, now: float | None) -> None:
    """v1：處方確認面板——靜態旋鈕的即時值與範圍、最近一次修正提示、兩段式的轉身指示。"""
    p = getattr(session, "presc", None)
    if p is None:
        return
    h, w = img.shape[:2]
    x0, y0 = 18, 200                          # 左側中段：右上是架機檢核清單、左上是 HUD
    rows = p.live_values() if session.state == "prescribe" else []
    _panel(img, x0 - 6, y0 - 4, x0 + 380, y0 + 58 + 26 * len(rows))
    title = f"{i18n.t('presc.title')}  {session.spec.id}"
    if p.ready is not None:
        title += "  " + i18n.t("presc.ready_timeout" if p.ready["timeout"] else "presc.ready_ok")
    put_text(img, title, (x0, y0 + 20), 0.55, WHITE)
    for i, (knob, v, (lo, hi), ok) in enumerate(rows):
        y = y0 + 46 + 26 * i
        if v is None:
            txt, col = f"{i18n.t('knob.' + knob)}: {i18n.t('presc.undetermined')}", GREY
        else:
            txt, col = f"{i18n.t('knob.' + knob)}: {v:.2f}  [{lo:g}, {hi:g}]", GREEN if ok else RED
        put_text(img, txt, (x0, y), 0.5, col)
    yb = y0 + 46 + 26 * len(rows)
    if session.state == "turn":
        put_text(img, i18n.t("presc.turn"), (x0, yb), 0.6, YELLOW, 2)
    elif session.state == "prescribe" and p._t_in_pos is None:
        put_text(img, i18n.t("presc.get_into_position"), (x0, yb), 0.55, YELLOW, 2)
    elif session.last_presc_cue is not None and now is not None and now - session.last_presc_cue[1] < 3:
        put_text(img, i18n.cue_text(session.last_presc_cue[0]), (x0, yb), 0.6, YELLOW, 2)


@drawn
def draw_session(img: np.ndarray, session, tick, mirror: bool, now: float | None = None) -> None:
    if session.state == "setup":
        draw_guide(img, session.exercise, tuple(session.cfg.setup.body_extent))
    draw_checklist(img, tick.setup if tick is not None else None)
    draw_prescription(img, session, now)
    draw_counter(img, session)
    draw_sparkline(img, session)
    if now is not None:
        draw_warning(img, session, now)
    if session.state in ("setup", "turn"):
        h, w = img.shape[:2]
        put_text(img, i18n.t("setup.get_into_position"), (w // 2 - 150, 40), 0.9, YELLOW, 2)
