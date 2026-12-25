"""檢討一段錄影：到底哪裡沒算到、骨架在哪裡亂掉（2026-12-26 實測後新增；docs/v4/E09 §3）。

    uv run python tools/review_clip.py --list                       # 最近 20 段：時間、卡片、結果
    uv run python tools/review_clip.py 2026-12-26_0233              # 名稱開頭相符的每一段都處理
    uv run python tools/review_clip.py 2026-12-26_023345 --slow 2   # 影片放慢兩倍

每一段輸出到 <COACH_DATA_DIR>/reviews/<錄檔>/：
    review.mp4   原影片＋骨架（藍 = 左、橘 = 右；細線 = 看不清楚，系統不採用），下方是訊號曲線
    sheet.jpg    關鍵時刻總表，不必看影片也能知道發生什麼事
    report.md    文字診斷：每一下的結果、各關節看得清楚的比例、骨架跳動、沒有訊號的原因

只讀取錄檔，不改任何設定。用現在的程式重算，所以改了門檻之後可以重跑比較。
sheet.jpg 與 review.mp4 有您的影像：不進 Git，要不要傳給別人由您決定；report.md 沒有影像。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

BLUE, ORANGE, RED, GREEN, WHITE, GREY = ((230, 140, 30), (0, 140, 255), (60, 60, 230), (80, 200, 80),
                                         (255, 255, 255), (150, 150, 150))
W, BAR, PLOT = 960, 84, 150             # 輸出寬度、上方說明列與下方曲線的高度
MIN_VIS = 0.5
JUMP = 0.35                             # 一幀移動超過這麼多軀幹長 = 骨架跳動（人做不到）
WINDOW_S = 6.0                          # 曲線顯示前後幾秒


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
    setup: str = "有通過"


# ─────────────── 重播 ───────────────
def replay(d: Path) -> Clip:
    from coach import i18n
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
    i18n.set_lang("zh_TW")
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
        st = pipe.step(raw)
        if skip_t is not None and source.session.tier1["ts"][i] >= skip_t and session.skip_setup(raw.ts, st):
            skip_t = None
        tick = session.step(st, pipe.calibration.roll_deg if pipe.calibration else None)
        t0 = raw.ts if t0 is None else t0
        why = describe(from_missing(tick.why)) if tick.why is not None else ""
        if tick.setup is not None and session.state == "setup":
            bad = tick.setup.failing()
            why = "架機檢查：" + "、".join(i18n.t(f"check.{c.name}") for c in bad) if bad else "架機檢查通過，等 1 秒"
        hold = session.hold.summary() if session.is_hold else None
        rows.append(Row(raw.ts - t0, int(vidx[i]), st.pose_raw.ok, st.pose_raw.kp2d_px().copy(),
                        st.pose_raw.vis.copy(), tick.signal, i18n.t(f"phase.{session.phase_label}"),
                        session.state, why,
                        int(hold.effective_s) if hold else session.fsm.reps_valid,
                        int(hold.total_s) if hold else session.fsm.reps_attempted))
        reps += [{**e.rep.as_dict(), "t0": e.rep.t_start - t0, "tm": e.rep.t_min - t0, "t1": e.rep.t_end - t0,
                  "text": "；".join(describe(f) for f in (e.explain or {}).get("findings", []))}
                 for e in tick.events if e.kind == "rep" and e.rep is not None]
    cat = load_catalog_with_knowledge()
    card = m["session"].get("variation") or m["session"]["exercise"]
    if session.is_hold:
        limits = [("合格上限", session.hold_cfg.band[1]), ("合格下限", session.hold_cfg.band[0])]
    elif session.exercise == "burpee":
        limits = []
    else:
        limits = [("起始", session.fsm_cfg.top_enter), ("算到底", session.fsm_cfg.bottom_enter)]
    return Clip(d, card, cat[card].names.get("zh_TW", card) if card in cat else card, session.exercise,
                tuple(int(x) for x in source.session.tier1["image_wh"]), rows,
                session.summary().as_dict(), limits, NEEDED_JOINTS[session.exercise], reps,
                "有通過" if session.setup_skipped is None else "管理員跳過，角度與次數可能不準")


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


def caption(c: Clip, r: Row) -> np.ndarray:
    from coach.app.text import put_text
    img = np.full((BAR, W, 3), 28, np.uint8)
    unit = "秒" if c.exercise == "plank" else "下"
    put_text(img, f"{r.t:5.1f} 秒　{r.phase}　有效 {r.valid} / {r.attempted} {unit}"
             + ("" if r.signal is None else f"　訊號 {r.signal:.0f}"), (12, 34), 0.8, WHITE, 2)
    text, colour = (("骨架消失：系統沒有鎖定到人　" + r.why, RED) if not r.ok
                    else (r.why, ORANGE) if r.why else ("訊號正常", GREEN))
    put_text(img, text, (12, 70), 0.7, colour, 2)
    return img


def plot(c: Clip, t: float) -> np.ndarray:
    from coach.app.text import put_text
    img = np.full((PLOT, W, 3), 28, np.uint8)
    vals = [r.signal for r in c.rows if r.signal is not None] + [v for _, v in c.limits]
    if not vals:
        put_text(img, "整段都沒有訊號", (12, 80), 0.8, RED, 2)
        return img
    lo, hi = min(vals) - 5, max(vals) + 5

    def xy(tt, v):
        return int((tt - t + WINDOW_S / 2) / WINDOW_S * W), int(PLOT - 8 - (v - lo) / (hi - lo) * (PLOT - 16))

    for label, v in c.limits:
        y = xy(t, v)[1]
        cv2.line(img, (0, y), (W, y), GREY, 1)
        put_text(img, f"{label} {v:.0f}", (6, max(y - 4, 16)), 0.5, GREY)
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
    return np.vstack([caption(c, r), img])              # 說明放在畫面外，不會蓋住人


def key_moments(c: Clip, most: int = 12) -> list[tuple[int, str]]:
    """每一下的最低點；沒有任何一下時，取每段「沒有訊號」的中間。不足就平均補滿。"""
    t = np.array([r.t for r in c.rows])
    picks = [(int(np.abs(t - x["tm"]).argmin()), f"第 {x['index']} 下 " + ("有效" if x["valid"] else "無效")) for x in c.reps]
    start = None
    for i, r in enumerate([*c.rows, None]):
        lost = r is not None and r.state == "counting" and (r.why != "" or not r.ok)
        if lost and start is None:
            start = i
        elif not lost and start is not None:
            if c.rows[i - 1].t - c.rows[start].t > 0.7:
                picks.append(((start + i - 1) // 2, "這段沒有訊號"))
            start = None
    if len(picks) < 4:
        picks += [(int(i), "") for i in np.linspace(0, len(c.rows) - 1, 6)]
    picks = sorted(dict(sorted(picks, reverse=True)).items())
    if len(picks) > most:
        picks = [picks[int(i)] for i in np.linspace(0, len(picks) - 1, most)]
    return picks


def sheet(c: Clip, path: Path) -> None:
    from coach.app.text import put_text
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


def movie(c: Clip, path: Path, slow: float) -> None:
    video = Video(c)
    dt = np.diff([r.t for r in c.rows])
    fps = float(np.clip(1 / np.median(dt), 5, 60)) if len(dt) else 30.0
    size = (W, BAR + video.size[1] + PLOT)
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), max(fps / slow, 1.0), size)
    try:
        for r in c.rows:
            vw.write(np.vstack([render(c, video, r), plot(c, r.t)]))
    finally:
        vw.release()


# ─────────────── 文字診斷 ───────────────
def report(c: Clip) -> str:
    from coach.app.setup_text import joint_text
    n = len(c.rows)
    counting = [r for r in c.rows if r.state == "counting"]
    hold = c.summary.get("hold")
    result = (f"有效 {hold['effective_s']:.1f} 秒／撐了 {hold['total_s']:.1f} 秒，中斷 {hold['n_breaks']} 次" if hold
              else f"有效 {c.summary['reps_valid']}／嘗試 {c.summary['reps_attempted']}")
    ready = c.summary.get("setup_passed_at")
    out = [f"## {c.dir.name}", "",
           f"- 卡片：`{c.card}` {c.name}　長度 {c.rows[-1].t:.1f} 秒，{n} 幀",
           f"- 結果（用現在的程式重算）：**{result}**",
           f"- 架機檢查：{'沒有通過，所以一下都不會算' if ready is None else c.setup}",
           f"- 沒有骨架的時間：{100 * np.mean([not r.ok for r in c.rows]):.0f}%"]
    if counting:
        out.append(f"- 計數期間沒有訊號：{100 * np.mean([r.why != '' for r in counting]):.0f}%")
        why = Counter(r.why.split("：")[0] if r.ok else "沒有骨架" for r in counting if r.why)
        out += [f"  - {k}：{v / len(counting):.0%}" for k, v in why.most_common(5)]
    out += ["", "| 關節 | 左：看得清楚 | 左：跳動 | 右：看得清楚 | 右：跳動 |", "|---|---|---|---|---|"]
    q = joint_quality(c.rows, c.joints)
    for a, b in zip(q[::2], q[1::2], strict=True):
        out.append(f"| {joint_text(a['joint'])} | {a['seen']:.0%} | {a['jumps']} | {b['seen']:.0%} | {b['jumps']} |")
    if c.exercise == "leg_raise":
        out += ["", f"兩個腳踝幾乎疊在一起的時間：{stuck_together(c.rows):.0%}"]
    if c.reps:
        out += ["", "| 第幾下 | 時間 | 結果 | 說明 |", "|---|---|---|---|"]
        out += [f"| {r['index']} | {r['t0']:.1f}–{r['t1']:.1f} 秒 | {'有效' if r['valid'] else '無效'} | "
                f"{r['text'] or '—'} |" for r in c.reps]
    return "\n".join(out) + "\n"


def listing(root: Path) -> None:
    for d in sorted((p for p in root.iterdir() if (p / "meta.json").is_file()), reverse=True)[:20]:
        try:
            m = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        except ValueError:
            continue
        s, frames = m.get("summary") or {}, (m.get("stats") or {}).get("frames")
        hold = s.get("hold")
        res = f"{hold['effective_s']:.0f} 秒" if hold else f"{s.get('reps_valid')}/{s.get('reps_attempted')}"
        print(f"{d.name[:26]:28s}{(m.get('session') or {}).get('variation') or '-':12s}{res:>8s}"
              + ("   0 幀，沒錄到" if frames == 0 else ""))


def main(argv=None) -> int:
    from coach.eval.common import sessions_root

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("name", nargs="*", help="錄檔資料夾名稱的開頭，例如 2026-12-26_0233")
    ap.add_argument("--list", action="store_true", help="列出最近的錄檔")
    ap.add_argument("--slow", type=float, default=1.0, help="影片放慢幾倍")
    ap.add_argument("--no-video", action="store_true", help="只要總表與文字診斷（快很多）")
    ap.add_argument("--sessions", type=Path, help="錄檔資料夾")
    ap.add_argument("--out", type=Path, help="輸出資料夾")
    a = ap.parse_args(argv)
    root = a.sessions or sessions_root()
    if a.list or not a.name:
        listing(root)
        return 0
    if a.slow <= 0:
        ap.error("--slow 要大於 0")
    found = sorted({d for n in a.name for d in root.glob(f"{n}*") if (d / "tier1.npz").is_file()})
    if not found:
        print(f"找不到開頭是 {' '.join(a.name)} 的錄檔。用 --list 看有哪些。", file=sys.stderr)
        return 1
    failed = 0
    for d in found:
        try:
            c = replay(d)
        except Exception as e:                             # noqa: BLE001  一段壞掉不影響其他段
            print(f"[skip] {d.name}: {e}", file=sys.stderr)
            failed += 1
            continue
        out = (a.out or root.parent / "reviews") / d.name
        out.mkdir(parents=True, exist_ok=True)
        text = report(c)
        (out / "report.md").write_text(text, encoding="utf-8")
        sheet(c, out / "sheet.jpg")
        if not a.no_video:
            movie(c, out / "review.mp4", a.slow)
        print(text)
        print(f"→ {out}\n")
    return 1 if failed == len(found) else 0


if __name__ == "__main__":
    sys.exit(main())
