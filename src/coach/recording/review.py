"""檢討一段錄影（RV1；docs/v4/E13 §1）：用現在的程式重播，畫出骨架、角度弧與「需要到的位置」。

    tools/review_clip.py           命令列：總表、文字診斷、影片
    web/review_routes.py           網頁播放器：build() 的結果 ＋ 影格；標註由瀏覽器畫

只讀取錄檔，不改任何設定。角度一律用計數用的同一個訊號；這裡只決定弧要畫在哪裡。
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from coach import i18n
from coach.app.text import drawn, put_text

BLUE, ORANGE, RED, GREEN, WHITE, GREY = ((230, 140, 30), (0, 140, 255), (60, 60, 230), (80, 200, 80),
                                         (255, 255, 255), (150, 150, 150))
W, BAR, PLOT = 960, 84, 150             # 輸出寬度、上方說明列與下方曲線的高度
MIN_VIS = 0.5
JUMP = 0.35                             # 一幀移動超過這麼多軀幹長 = 骨架跳動（人做不到）
WINDOW_S = 6.0                          # 曲線顯示前後幾秒
PAD_S = 0.4                             # 每一下前後多留這麼久
MOST_S = 12.0                           # 一段最長這麼久（逾時的一下可能很長）
BUILD_VER = 2
GOOD_S, GOOD_FPS = 40.0, 6             # 棒式「撐得最久的一段」最長顯示多久、每秒幾張（影格都在記憶體裡）


@dataclass
class Row:
    """重播後的一幀。"""

    t: float
    video_idx: int
    ok: bool
    px: np.ndarray
    vis: np.ndarray
    signal: float | None
    phase: str
    state: str
    why: str
    valid: int
    attempted: float


@dataclass
class Clip:
    dir: Path
    card: str
    name: str
    exercise: str
    wh: tuple[int, int]
    rows: list[Row]
    summary: dict
    limits: list[tuple[str, float]]
    joints: tuple[str, ...]
    reps: list[dict] = field(default_factory=list)
    setup: str = ""
    signal: str = ""
    breaks: list[dict] = field(default_factory=list)
    explains: dict[int, dict] = field(default_factory=dict)
    source: str = ""


# ─────────────── 重播 ───────────────
class Stopped(RuntimeError):
    """有人開始訓練了：重播讓出 CPU，之後再重來。"""


def replay(d: Path, stop: Callable[[], bool] = lambda: False) -> Clip:
    """用現在的程式重播一段錄檔。文字用目前執行緒的語言（i18n.using）。"""
    from coach.app.explain_text import describe
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    from coach.app.session import SetSession
    from coach.core.config import load_config
    from coach.engine.explain import NEEDED_JOINTS, from_missing
    from coach.eval.replay import meta, replay_cli
    from coach.geometry.calibration import Calibration
    from coach.kb import load_catalog_with_knowledge

    m = meta(d)
    cfg = load_config(profile="replay", cli=[*replay_cli(m, d), "audio.backend='null'",
                                             "recording.enabled=false"])
    source, backend, _ = build(cfg)
    pipe = Tier1Pipeline(cfg, backend)
    if m.get("calibration_at_start"):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "calib.json"
            p.write_text(json.dumps(m["calibration_at_start"]), encoding="utf-8")
            pipe.set_calibration(Calibration.load(p))
    session = SetSession(cfg)
    vidx = source.session.tier1["video_idx"]
    rows, reps, t0 = [], [], None
    # 當時按了「管理員：跳過檢查」→ 在同一幀跳過，結果才和現場一樣
    skip_t = next((e["t"] for e in source.session.events if e.get("kind") == "setup_skipped"), None)
    for i, raw in enumerate(source):
        if i % 30 == 0 and stop():
            raise Stopped
        st = pipe.step(raw)
        if skip_t is not None and source.session.tier1["ts"][i] >= skip_t and session.skip_setup(raw.ts, st):
            skip_t = None
        tick = session.step(st, pipe.calibration.roll_deg if pipe.calibration else None)
        t0 = raw.ts if t0 is None else t0
        why = describe(from_missing(tick.why)) if tick.why is not None else ""
        if tick.setup is not None and session.state == "setup":
            bad = tick.setup.failing()
            why = i18n.t("review.tool.setup_bad", what=i18n.t("joint.sep").join(i18n.t(f"check.{c.name}") for c in bad)) if bad \
                else i18n.t("review.tool.setup_ok")
        hold = session.hold.summary() if session.is_hold else None
        rows.append(Row(raw.ts - t0, int(vidx[i]), st.pose_raw.ok, st.pose_raw.kp2d_px().copy(),
                        st.pose_raw.vis.copy(), tick.signal, i18n.t(f"phase.{session.phase_label}"),
                        session.state, why,
                        int(hold.effective_s) if hold else session.fsm.reps_valid,
                        int(hold.total_s) if hold else session.fsm.reps_attempted))
        reps += [{**e.rep.as_dict(), "t0": e.rep.t_start - t0, "tm": e.rep.t_min - t0, "t1": e.rep.t_end - t0,
                  "explain": e.explain,
                  "text": i18n.t("review.tool.and").join(describe(f) for f in (e.explain or {}).get("findings", []))}
                 for e in tick.events if e.kind == "rep" and e.rep is not None]
    cat = load_catalog_with_knowledge()
    card = m["session"].get("variation") or m["session"]["exercise"]
    if session.is_hold:
        limits = [("review.limit.high", session.hold_cfg.band[1]), ("review.limit.low", session.hold_cfg.band[0])]
    elif session.exercise == "burpee":
        limits = []
    else:
        limits = [("review.limit.start", session.fsm_cfg.top_enter), ("review.limit.bottom", session.fsm_cfg.bottom_enter)]
    names = cat[card].names if card in cat else {}
    summary = session.summary().as_dict()
    breaks = [b | {"t0": b["t_start"] - t0, "t1": (b["t_end"] or rows[-1].t + t0) - t0}
              for b in (summary.get("hold") or {}).get("breaks", [])]
    return Clip(d, card, names.get(i18n.get_lang()) or names.get("en") or card, session.exercise,
                tuple(int(x) for x in source.session.tier1["image_wh"]), rows,
                summary, limits, NEEDED_JOINTS[session.exercise], reps,
                i18n.t("review.tool.setup_passed" if session.setup_skipped is None else "review.tool.setup_skipped"),
                session.signal_name, breaks, source=(m.get("summary") or {}).get("source") or "camera")


# ─────────────── 骨架品質 ───────────────
def _idx():
    from coach.perception.skeletons import MEDIAPIPE33
    return MEDIAPIPE33


def torso(rows: list[Row]) -> float:
    J = _idx()
    v = [np.linalg.norm((r.px[J.shoulder_left] + r.px[J.shoulder_right] - r.px[J.hip_left] - r.px[J.hip_right]) / 2)
         for r in rows if r.ok]
    return float(np.median(v)) if v else 1.0


def joint_quality(rows: list[Row], names: tuple[str, ...]) -> list[dict]:
    """每個關節：看得清楚的比例、跳動次數。只看計數期間；沒有就看全部。"""
    J, scale = _idx(), torso(rows)
    use = [r for r in rows if r.state == "counting"] or rows
    out = []
    for n in names:
        for side in ("left", "right"):
            k = getattr(J, f"{n}_{side}")
            seen = [r.ok and r.vis[k] >= MIN_VIS for r in use]
            jumps = sum(1 for a, b in zip(use, use[1:], strict=False)
                        if a.ok and b.ok and b.t - a.t < 0.2 and np.linalg.norm(b.px[k] - a.px[k]) > JUMP * scale)
            out.append({"joint": n, "side": side, "seen": float(np.mean(seen)) if seen else 0.0, "jumps": jumps})
    return out


def stuck_together(rows: list[Row]) -> float:
    """兩個腳踝幾乎疊在一起的比例：側拍時代表系統把兩條腿看成同一條。"""
    J, scale = _idx(), torso(rows)
    use = [r for r in rows if r.ok and r.state == "counting"]
    near = [np.linalg.norm(r.px[J.ankle_left] - r.px[J.ankle_right]) < 0.12 * scale for r in use]
    return float(np.mean(near)) if near else 0.0


# ─────────────── 畫面 ───────────────
def draw_pose(img: np.ndarray, r: Row, k: float) -> None:
    from coach.perception.skeletons import EDGES
    J = _idx()
    if not r.ok:
        return
    for a, b in EDGES:
        ia, ib = getattr(J, a), getattr(J, b)
        if ia is None or ib is None or not np.isfinite(r.px[[ia, ib]]).all():
            continue
        colour = BLUE if a.endswith("_left") and b.endswith("_left") else \
            ORANGE if a.endswith("_right") and b.endswith("_right") else GREY
        clear = min(r.vis[ia], r.vis[ib]) >= MIN_VIS
        cv2.line(img, *(tuple(int(v * k) for v in r.px[i]) for i in (ia, ib)), colour, 4 if clear else 1, cv2.LINE_AA)


@drawn
def caption(c: Clip, r: Row) -> np.ndarray:
    img = np.full((BAR, W, 3), 28, np.uint8)
    line = i18n.t("review.tool.caption", t=f"{r.t:5.1f}", phase=r.phase, valid=r.valid, tried=r.attempted,
                  unit=i18n.t("xp.unit.seconds" if c.exercise == "plank" else "xp.unit.reps"))
    if r.signal is not None:
        line += i18n.t("review.tool.signal", v=f"{r.signal:.0f}")
    put_text(img, line, (12, 34), 0.8, WHITE, 2)
    text, colour = ((i18n.t("review.tool.no_pose", why=r.why), RED) if not r.ok
                    else (r.why, ORANGE) if r.why else (i18n.t("review.tool.signal_ok"), GREEN))
    put_text(img, text, (12, 70), 0.7, colour, 2)
    return img


@drawn
def plot(c: Clip, t: float) -> np.ndarray:
    img = np.full((PLOT, W, 3), 28, np.uint8)
    vals = [r.signal for r in c.rows if r.signal is not None] + [v for _, v in c.limits]
    if not vals:
        put_text(img, i18n.t("review.tool.no_signal"), (12, 80), 0.8, RED, 2)
        return img
    lo, hi = min(vals) - 5, max(vals) + 5

    def xy(tt, v):
        return int((tt - t + WINDOW_S / 2) / WINDOW_S * W), int(PLOT - 8 - (v - lo) / (hi - lo) * (PLOT - 16))

    for label, v in c.limits:
        y = xy(t, v)[1]
        cv2.line(img, (0, y), (W, y), GREY, 1)
        put_text(img, f"{i18n.t(label)} {v:.0f}", (6, max(y - 4, 16)), 0.5, GREY)
    prev = None
    for r in c.rows:
        if abs(r.t - t) > WINDOW_S / 2:
            continue
        if r.signal is None:                               # 紅底 = 這時系統沒有訊號，什麼都不會算
            x = xy(r.t, lo)[0]
            cv2.line(img, (x, PLOT - 8), (x, PLOT), RED, 3)
            prev = None
            continue
        p = xy(r.t, r.signal)
        if prev is not None:
            cv2.line(img, prev, p, WHITE, 2, cv2.LINE_AA)
        prev = p
    cv2.line(img, (W // 2, 0), (W // 2, PLOT), GREEN, 1)
    return img


class Video:
    """依 video_idx 取影格。手機錄的沒有影像 → 灰底，只看骨架。"""

    def __init__(self, c: Clip):
        self.k = W / c.wh[0]
        self.size = (W, int(round(c.wh[1] * self.k)))
        p = c.dir / "video.mp4"
        self.cap = cv2.VideoCapture(str(p)) if p.exists() else None
        self.next, self.last = 0, np.full((self.size[1], W, 3), 60, np.uint8)

    def frame(self, r: Row) -> np.ndarray:
        while self.cap is not None and 0 <= r.video_idx and self.next <= r.video_idx:
            ok, f = self.cap.read()
            self.next += 1
            if ok and self.next > r.video_idx:
                self.last = cv2.resize(f, self.size, interpolation=cv2.INTER_AREA)
        return self.last.copy()


def render(c: Clip, video: Video, r: Row) -> np.ndarray:
    img = video.frame(r)
    draw_pose(img, r, video.k)
    draw_angle(img, c, r, video.k)
    return np.vstack([caption(c, r), img])              # 說明放在畫面外，不會蓋住人


def key_moments(c: Clip, most: int = 12) -> list[tuple[int, str]]:
    """每一下的最低點；沒有任何一下時，取每段「沒有訊號」的中間。不足就平均補滿。"""
    t = np.array([r.t for r in c.rows])
    picks = [(int(np.abs(t - x["tm"]).argmin()),
              i18n.t("review.tool.rep_ok" if x["valid"] else "review.tool.rep_bad", n=x["index"])) for x in c.reps]
    start = None
    for i, r in enumerate([*c.rows, None]):
        lost = r is not None and r.state == "counting" and (r.why != "" or not r.ok)
        if lost and start is None:
            start = i
        elif not lost and start is not None:
            if c.rows[i - 1].t - c.rows[start].t > 0.7:
                picks.append(((start + i - 1) // 2, i18n.t("review.tool.gap")))
            start = None
    if len(picks) < 4:
        picks += [(int(i), "") for i in np.linspace(0, len(c.rows) - 1, 6)]
    picks = sorted(dict(sorted(picks, reverse=True)).items())
    if len(picks) > most:
        picks = [picks[int(i)] for i in np.linspace(0, len(picks) - 1, most)]
    return picks


@drawn
def sheet(c: Clip, path: Path) -> None:
    video, tiles = Video(c), []
    for i, label in key_moments(c):
        img = render(c, video, c.rows[i])
        if label:
            put_text(img, label, (12, img.shape[0] - 16), 0.9, WHITE, 2)
        tiles.append(cv2.resize(img, (640, int(img.shape[0] * 640 / W)), interpolation=cv2.INTER_AREA))
    while len(tiles) % 3:
        tiles.append(np.zeros_like(tiles[0]))
    grid = np.vstack([np.hstack(tiles[i:i + 3]) for i in range(0, len(tiles), 3)])
    ok, buf = cv2.imencode(".jpg", grid, [cv2.IMWRITE_JPEG_QUALITY, 82])
    path.write_bytes(buf.tobytes())                       # cv2.imwrite 不支援中文路徑


def movie(c: Clip, path: Path, slow: float = 1.0, fourcc: str = "mp4v", stop: Callable[[], bool] = lambda: False) -> None:
    """瀏覽器播不了 mp4v；要給網頁下載時用 fourcc="VP80"（.webm）。"""
    video = Video(c)
    dt = np.diff([r.t for r in c.rows])
    fps = float(np.clip(1 / np.median(dt), 5, 60)) if len(dt) else 30.0
    size = (W, BAR + video.size[1] + PLOT)
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*fourcc), max(fps / slow, 1.0), size)
    try:
        for i, r in enumerate(c.rows):
            if i % 15 == 0 and stop():
                raise Stopped
            vw.write(np.vstack([render(c, video, r), plot(c, r.t)]))
    finally:
        vw.release()


# ─────────────── 文字診斷 ───────────────
def report(c: Clip) -> str:
    from coach.app.setup_text import joint_text
    n = len(c.rows)
    counting = [r for r in c.rows if r.state == "counting"]
    hold = c.summary.get("hold")
    say = lambda key, **kw: i18n.t(f"review.tool.{key}", **kw)          # noqa: E731
    result = (say("result_hold", good=f"{hold['effective_s']:.1f}", total=f"{hold['total_s']:.1f}", n=hold["n_breaks"]) if hold
              else say("result_reps", good=c.summary["reps_valid"], total=c.summary["reps_attempted"]))
    ready = c.summary.get("setup_passed_at")
    out = [f"## {c.dir.name}", "",
           say("card", card=c.card, name=c.name, s=f"{c.rows[-1].t:.1f}", n=n), say("result", result=result),
           say("setup", what=say("setup_never") if ready is None else c.setup),
           say("lost", n=f"{100 * np.mean([not r.ok for r in c.rows]):.0f}")]
    if counting:
        out.append(say("silent", n=f"{100 * np.mean([r.why != '' for r in counting]):.0f}"))
        why = Counter(re.split("[\uff1a:]", r.why)[0] if r.ok else say("nobody") for r in counting if r.why)
        out += [f"  - {k}: {v / len(counting):.0%}" for k, v in why.most_common(5)]
    out += ["", say("joints"), "|---|---|---|---|---|"]
    q = joint_quality(c.rows, c.joints)
    for a, b in zip(q[::2], q[1::2], strict=True):
        out.append(f"| {joint_text(a['joint'])} | {a['seen']:.0%} | {a['jumps']} | {b['seen']:.0%} | {b['jumps']} |")
    if c.exercise == "leg_raise":
        out += ["", say("ankles", n=f"{stuck_together(c.rows):.0%}")]
    if c.reps:
        out += ["", say("reps"), "|---|---|---|---|"]
        out += [f"| {r['index']} | {r['t0']:.1f}-{r['t1']:.1f} s | {say('ok') if r['valid'] else say('bad')} | "
                f"{r['text'] or '-'} |" for r in c.reps]
    return "\n".join(out) + "\n"


# ─────────────── 角度弧與「需要到的位置」───────────────
# 訊號 → (弧的頂點, 固定的一端, 會動的一端)。綠線 = 把會動的那一段轉到剛好等於門檻
ARCS = {"knee_angle": ("knee", "ankle", ("hip",)), "front_knee_angle": ("knee", "ankle", ("hip",)),
        "elbow_angle": ("elbow", "wrist", ("shoulder",)),
        "leg_raise_double": ("hip", "shoulder", ("ankle", "knee")), "leg_raise_single": ("hip", "shoulder", ("ankle", "knee")),
        "leg_raise_bent": ("hip", "shoulder", ("knee",)),
        "body_line_deg": ("hip", "shoulder", ("ankle",)), "body_line_knee_deg": ("hip", "shoulder", ("knee",))}
SOLID = ("front_knee_angle", "knee_angle_3d", "elbow_angle_3d")       # 立體角度：和畫面上量到的不同，不畫綠線


def _angle(a: np.ndarray, b: np.ndarray) -> float:
    c = float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    return float(np.degrees(np.arccos(np.clip(c, -1, 1))))


def geometry(signal: str, limit: float | None, r: Row) -> dict | None:
    """這一幀要畫的弧與綠線（像素座標）。角度數字用訊號本身，不另外量。

    左右側：看得清楚的那一側；立體角度與抬腿則選畫面角度最接近訊號的那一側。
    """
    if signal not in ARCS or r.signal is None or not r.ok:
        return None
    J, (at, fixed, ends) = _idx(), ARCS[signal]
    line = signal.startswith("body_line")
    best = None
    for side in ("left", "right"):
        for end in ends:
            k = [getattr(J, f"{n}_{side}") for n in (at, fixed, end)]
            if None in k or not np.isfinite(r.px[k]).all():
                continue
            c, f, m = r.px[k]
            if min(np.linalg.norm(f - c), np.linalg.norm(m - c)) < 1:
                continue
            seen = float(min(r.vis[k]))
            shown = 180 - _angle(f - c, m - c) if line else _angle(f - c, m - c)
            off = abs(shown - (abs(r.signal) if line else r.signal))
            cost = off if signal in SOLID or len(ends) > 1 else -seen
            if seen >= 0.3 and (best is None or cost < best[0]):
                best = (cost, c, f, m)
    if best is None:
        return None
    _, c, f, m = best
    out = {"at": c, "a": f, "b": m, "value": r.signal, "solid": signal in SOLID, "goal": None}
    if line:                                              # 棒式：髖部該在肩與踝（膝）的連線上
        out["goal"] = [f, m]
    elif limit is not None and signal not in SOLID:
        u, v = f - c, m - c
        sign = 1.0 if u[0] * v[1] - u[1] * v[0] >= 0 else -1.0
        th = np.radians(sign * limit)
        rot = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        out["goal"] = [c, c + rot @ (u / np.linalg.norm(u)) * np.linalg.norm(v)]
    return out


def goal_limit(c: Clip) -> float | None:
    return next((v for k, v in c.limits if k == "review.limit.bottom"), None)


def draw_angle(img: np.ndarray, c: Clip, r: Row, k: float) -> None:
    g = geometry(c.signal, goal_limit(c), r) if r.state == "counting" else None
    if g is None:
        return
    at, a, b = (np.asarray(g[x]) * k for x in ("at", "a", "b"))
    rad = int(0.35 * min(np.linalg.norm(a - at), np.linalg.norm(b - at)))
    t0, t1 = (float(np.degrees(np.arctan2(*(p - at)[::-1]))) for p in (a, b))
    sweep = (t1 - t0 + 180) % 360 - 180
    cv2.ellipse(img, tuple(int(v) for v in at), (rad, rad), 0, t0, t0 + sweep, WHITE, 2, cv2.LINE_AA)
    put_text(img, f"{g['value']:.0f}", (int(at[0]) + rad + 6, int(at[1])), 0.8, WHITE, 2)
    if g["goal"] is not None:
        p, q = (np.asarray(x) * k for x in g["goal"])
        for s in np.arange(0, 1, 0.1):
            cv2.line(img, *(tuple(int(v) for v in p + (q - p) * x) for x in (s, s + 0.05)), GREEN, 3, cv2.LINE_AA)


# ─────────────── 給網頁播放器的資料（不含文字，兩種語言共用）───────────────
def stamp(d: Path) -> str:
    """門檻或錄檔變了，這個值就會不同 → 重新產生。"""
    from coach.core.config import load_config
    from coach.eval.replay import meta, replay_cli
    cfg = load_config(profile="replay", cli=replay_cli(meta(d), d))
    f = (d / "tier1.npz").stat()
    raw = json.dumps([BUILD_VER, cfg.engine.model_dump(mode="json"), cfg.setup.model_dump(mode="json"),
                      cfg.filtering.model_dump(mode="json"), f.st_size, f.st_mtime_ns], sort_keys=True)
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _num(v) -> float | None:
    return round(float(v), 1) if v is not None and np.isfinite(v) else None


def _pt(p) -> list[float | None]:
    return [_num(x) for x in p]


def good_stretch(c: Clip) -> tuple[float, float] | None:
    """棒式：姿勢合格、連續最久的一段（重播時間）。短暫偏離半秒以內算同一段。"""
    band = dict(c.limits)
    lo, hi = band["review.limit.low"], band["review.limit.high"]
    best, start, end = None, None, 0.0
    for r in c.rows:
        if r.state != "counting" or r.why or r.signal is None or not lo <= r.signal <= hi:
            continue
        if start is None or r.t - end > 0.5:
            start = r.t
        end = r.t
        if best is None or end - start > best[1] - best[0]:
            best = (start, end)
    return best if best is not None and best[1] - best[0] >= 1 else None


def _frames(c: Clip, t0: float, t1: float, most: float = MOST_S, fps: float | None = None) -> list[dict]:
    from coach.perception.skeletons import EDGES
    J, limit = _idx(), goal_limit(c)
    used = sorted({getattr(J, n) for e in EDGES for n in e} - {None})
    out = []
    for r in c.rows:
        if not t0 - PAD_S <= r.t <= min(t1, t0 + most) + PAD_S or (fps and out and r.t - out[-1]["t"] < 1 / fps - .01):
            continue
        f = {"v": r.video_idx, "t": round(r.t, 3), "s": _num(r.signal)}
        if r.ok:
            f["p"] = {str(k): [*_pt(r.px[k]), round(float(r.vis[k]), 2)] for k in used}
        g = geometry(c.signal, limit, r)
        if g is not None:
            f["g"] = {"at": _pt(g["at"]), "a": _pt(g["a"]), "b": _pt(g["b"]), "goal": g["goal"] and [_pt(x) for x in g["goal"]]}
        out.append(f)
    return out


def build(c: Clip) -> dict:
    """每一下（棒式：每一次中斷）的時間、結果、解說、逐幀關節與角度、門檻。"""
    from coach.app.explain_text import edges_for
    from coach.engine.explain import primary
    from coach.perception.skeletons import EDGES
    J, hold = _idx(), c.exercise == "plank"
    items = []
    if hold:
        band = {k: v for k, v in c.limits}
        for b in c.breaks:
            sag = b["reason"] in ("SAG", "PIKE")
            limit = band["review.limit.high" if b["reason"] == "SAG" else "review.limit.low"] if sag else None
            items.append({"index": b["index"], "valid": False, "t0": b["t0"], "t1": b["t1"], "code": b["reason"],
                          "measured": _num(b.get("peak")), "limit": limit, "finding": None,
                          "red": edges_for("trunk", "mediapipe33") if sag else [], "explain": None})
        span = good_stretch(c)
        if span is not None:                             # index 0：不是中斷，是撐得最久的一段
            seen = [r.signal for r in c.rows if span[0] <= r.t <= span[1] and r.signal is not None]
            items.insert(0, {"index": 0, "valid": True, "t0": span[0], "t1": span[1], "code": None, "measured": None, "limit": None, "finding": None,
                             "red": [], "explain": None, "range": [_num(min(seen)), _num(max(seen))]})
    else:
        for r in c.reps:
            f = primary((r["explain"] or {}).get("findings", []))
            items.append({"index": r["index"], "valid": r["valid"], "t0": r["t0"], "t1": r["t1"], "code": f and f["code"],
                          "measured": f and f["measured"], "limit": f and f["limit"], "finding": f,
                          "explain": r["explain"], "red": [] if r["valid"] or not f else edges_for(f["joint"], "mediapipe33")})
    for it in items:
        it["frames"] = _frames(c, it["t0"], it["t1"], GOOD_S, GOOD_FPS) if hold and it["valid"] else _frames(c, it["t0"], it["t1"])
        seen = [(f["s"], k) for k, f in enumerate(it["frames"]) if f["s"] is not None and it["t0"] <= f["t"] <= it["t1"]]
        # 停下來看的那一刻：最低點；塌腰看最高點
        it["key"] = (max if it["code"] in ("SAG", "PL_SAG", "PU_SAG") and hold else min)(seen, default=(0, 0))[1]
        it["t0"], it["t1"] = round(it["t0"], 3), round(it["t1"], 3)
    good = [i for i in items if i["valid"] and i["finding"] and i["measured"] is not None]
    margin = lambda i: i["limit"] - i["measured"]                                       # noqa: E731
    first = next((i["index"] for i in items if not i["valid"]), None)
    closest = min(good, key=margin)["index"] if good else (items[0]["index"] if items else None)
    return {"ver": BUILD_VER, "card": c.card, "exercise": c.exercise, "hold": hold, "wh": list(c.wh),
            "video": (c.dir / "video.mp4").is_file() and any(r.video_idx >= 0 for r in c.rows),
            "signal": c.signal, "solid": c.signal in SOLID, "arc": c.signal in ARCS,
            "unit": "deg" if c.signal in ARCS else "", "limits": [[k, float(v)] for k, v in c.limits],
            "edges": [[getattr(J, a), getattr(J, b), "l" if a.endswith("_left") and b.endswith("_left") else
                       "r" if a.endswith("_right") and b.endswith("_right") else ""] for a, b in EDGES
                      if getattr(J, a) is not None and getattr(J, b) is not None],
            "items": items, "first": first if first is not None else closest, "closest": not hold and first is None and closest is not None,
            "best": max(good, key=margin)["index"] if good else None,
            "result": {"valid": c.summary["reps_valid"], "attempted": c.summary["reps_attempted"],
                       "hold_s": _num((c.summary.get("hold") or {}).get("effective_s"))}}


def read_frames(d: Path, wanted: list[int], quality: int = 75) -> dict[int, bytes]:
    """依 video_idx 取一段影格，縮成寬 960 的 JPEG。影片壞掉或太短時，讀不到的就沒有。"""
    out: dict[int, bytes] = {}
    if not wanted:
        return out
    cap = cv2.VideoCapture(str(d / "video.mp4"))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, min(wanted))
        need = set(wanted)
        for k in range(min(wanted), max(wanted) + 1):
            ok, f = cap.read()
            if not ok:
                break
            if k in need:
                f = cv2.resize(f, (W, int(round(f.shape[0] * W / f.shape[1]))), interpolation=cv2.INTER_AREA)
                ok, buf = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, quality])
                if ok:
                    out[k] = buf.tobytes()
    finally:
        cap.release()
    return out
