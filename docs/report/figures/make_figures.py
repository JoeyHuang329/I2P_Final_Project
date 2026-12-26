"""技術報告的圖：中文與英文各一套，配色和網站相同。

    uv run python docs/report/figures/make_figures.py        # 產生 zh/*.svg 與 en/*.svg

計數曲線由正式的計數程式產生（合成人偶），其他是示意圖。
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "src"))

# 網站的顏色（web/static/app.css）與搭配色
RED, PINK, INK, MUTED, LINE, BG, OK, WARN = "#D7263D", "#F4A3AE", "#23262b", "#5d626a", "#d5d8dd", "#f7f8fa", "#1f8a4c", "#b26a00"
NIGHT, TEAL, ROSE, SAND, MINT, ICE = "#1d1b2b", "#1f6f78", "#fdecee", "#fff6d6", "#e3f5ea", "#e4f1f2"
LIMB = "#3a3f4a"
FONT = {"zh": "'Microsoft JhengHei','Noto Sans TC','PingFang TC',sans-serif", "en": "Arial,'Liberation Sans',Helvetica,sans-serif"}


class Fig:
    def __init__(self, lang: str, w: int, h: int, title: str):
        self.lang, self.w, self.h = lang, w, h
        self.o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" aria-label="{escape(title)}" font-family="{FONT[lang]}">',
                  f"<title>{escape(title)}</title>", "<defs>"]
        for name, colour in {"ink": LIMB, "red": RED, "teal": TEAL, "warn": WARN, "ok": OK}.items():
            self.o.append(f'<marker id="{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 10 5 0 10z" fill="{colour}"/></marker>')
        self.o += ["</defs>", f'<rect width="{w}" height="{h}" fill="#fff"/>']

    def t(self, zh, en=None):
        return zh if self.lang == "zh" or en is None else en

    def box(self, x, y, w, h, fill="#fff", stroke=LINE, sw=1.5, rx=10, dash=""):
        self.o.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"' + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")

    def text(self, x, y, s, size=17, fill=INK, bold=False, at="start"):
        self.o.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" text-anchor="{at}"' + (' font-weight="700"' if bold else "") + f">{escape(s)}</text>")

    def lines(self, x, y, rows, size=16, fill=MUTED, gap=21, at="start"):
        for i, s in enumerate(rows):
            self.text(x, y + i * gap, s, size, fill, at=at)

    def card(self, x, y, w, h, title, rows=(), fill="#fff", stroke=LINE, sw=1.5, size=17, small=15.5, gap=20):
        self.box(x, y, w, h, fill, stroke, sw)
        self.text(x + 12, y + 25, title, size, INK, True)
        self.lines(x + 12, y + 25 + gap + 2, rows, small, gap=gap)

    def path(self, pts, colour=LIMB, sw=2.2, end="", start="", dash="", fill="none"):
        d = "M" + " L".join(f"{x:.1f} {y:.1f}" for x, y in pts)
        self.o.append(f'<path d="{d}" fill="{fill}" stroke="{colour}" stroke-width="{sw}" stroke-linejoin="round" stroke-linecap="round"' + (f' marker-end="url(#{end})"' if end else "")
                      + (f' marker-start="url(#{start})"' if start else "") + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")

    def curve(self, d, colour=LIMB, sw=2.2, end="", dash=""):
        self.o.append(f'<path d="{d}" fill="none" stroke="{colour}" stroke-width="{sw}"' + (f' marker-end="url(#{end})"' if end else "") + (f' stroke-dasharray="{dash}"' if dash else "") + "/>")

    def dot(self, x, y, r, fill=LIMB, stroke="none", sw=0):
        self.o.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')

    def arc(self, c, a, b, r, colour=RED, sw=4):
        """以 c 為頂點，從 a 到 b 較小的那一側。"""
        t0, t1 = (math.atan2(p[1] - c[1], p[0] - c[0]) for p in (a, b))
        sweep = (t1 - t0 + 3 * math.pi) % (2 * math.pi) - math.pi
        x0, y0, x1, y1 = c[0] + r * math.cos(t0), c[1] + r * math.sin(t0), c[0] + r * math.cos(t0 + sweep), c[1] + r * math.sin(t0 + sweep)
        self.o.append(f'<path d="M{x0:.1f} {y0:.1f} A{r} {r} 0 0 {int(sweep > 0)} {x1:.1f} {y1:.1f}" fill="none" stroke="{colour}" stroke-width="{sw}"/>')

    def save(self, name):
        d = HERE / self.lang
        d.mkdir(exist_ok=True)
        (d / f"{name}.svg").write_text("\n".join([*self.o, "</svg>", ""]), encoding="utf-8", newline="\n")


# ─────────────── 1 系統架構 ───────────────
def system(lang):
    f = Fig(lang, 1000, 640, "System architecture" if lang == "en" else "系統架構圖")
    t = f.t
    for i, (c, zh, en) in enumerate(((RED, "本機版", "Local"), (WARN, "Tunnel 版", "Tunnel"), (TEAL, "Google 版", "Cloud"))):
        x = 620 + i * 130
        f.path([(x, 22), (x + 28, 22)], c, 5)
        f.text(x + 36, 28, t(zh, en), 16.5, INK, True)
    f.text(20, 28, t("使用者的裝置", "User devices"), 17, MUTED, True)
    f.card(20, 42, 210, 78, t("筆電鏡頭", "Laptop camera"), [t("影像只在筆電裡", "Video stays on the laptop")])
    f.card(260, 42, 440, 78, t("手機瀏覽器：在手機上算骨架", "Phone browser: pose estimation on the phone"), [t("只送 33 個關節點與擷取時間，不送影像", "Sends 33 landmarks and capture time, never video")])
    f.card(730, 42, 250, 78, t("筆電瀏覽器", "Laptop browser"), [t("所有頁面，只限本機", "All pages, local only")])
    f.card(260, 158, 205, 74, "Cloudflare Tunnel", [t("連到這台筆電", "to this laptop")], SAND, WARN, 2)
    f.card(495, 158, 205, 74, "Google Cloud Run", [t("雲端的一台機器", "one cloud instance")], ICE, TEAL, 2)
    f.path([(360, 120), (360, 156)], WARN, 2.6, "warn", "warn")
    f.path([(597, 120), (597, 156)], TEAL, 2.6, "teal", "teal")
    f.box(20, 262, 960, 236, BG, "#c4c8cf", 1.8, 14)
    f.text(612, 290, t("教練程式（Python）", "Coaching program (Python)"), 17, INK, True)
    f.card(250, 304, 215, 58, t("存取控制", "Access control"), (), size=16.5)
    f.text(262, 352, t("能開哪一頁、是哪一位", "which page, which player"), 14.5, MUTED)
    f.card(495, 304, 485 - 20, 58, t("網頁與 WebSocket（FastAPI）", "Pages and WebSocket (FastAPI)"), (), size=16.5)
    f.text(507, 352, t("頁面、即時事件、骨架、比分", "pages, live events, landmarks, scores"), 14.5, MUTED)
    f.path([(362, 232), (362, 302)], WARN, 2.6, "warn", "warn")
    f.path([(597, 232), (597, 250), (420, 250), (420, 302)], TEAL, 2.6, "teal", "teal")
    f.path([(855, 120), (855, 302)], RED, 2.6, "red", "red")
    f.path([(467, 333), (493, 333)], LIMB, 2.2, "ink", "ink")
    names = [(t("來源", "Source"), t("影像或骨架", "video or pose")), (t("姿勢", "Pose"), t("MediaPipe 33 點", "MediaPipe, 33 pts")), (t("濾波", "Filter"), t("One Euro 兩路", "One Euro ×2")),
             (t("特徵", "Features"), t("角度、方向", "angles, view")), (t("狀態機與偵測", "State machines"), t("計數、原因、警示", "count, reason, warn"))]
    w = 172
    for i, (a, b) in enumerate(names):
        x = 34 + i * (w + 18)
        f.box(x, 412, w, 70, ROSE if i == 4 else "#fff", RED if i == 4 else LIMB, 2 if i == 4 else 1.6)
        f.text(x + 12, 438, a, 17, INK, True)
        f.text(x + 12, 462, b, 14.5, MUTED)
        if i:
            f.path([(x - 17, 447), (x - 2, 447)], LIMB, 2.4, "ink")
    f.text(610, 400, t("每位玩家一個引擎，最多 4 人", "one engine per player, up to 4"), 15, MUTED)
    f.path([(125, 120), (125, 410)], RED, 2.6, "red")
    f.text(136, 210, t("影像", "video"), 15.5, MUTED)
    f.path([(560, 362), (560, 382), (170, 382), (170, 410)], LIMB, 2.2, "ink")
    f.text(236, 377, t("骨架", "landmarks"), 15.5, MUTED)
    f.path([(910, 410), (910, 364)], LIMB, 2.2, "ink")
    f.text(918, 392, t("事件", "events"), 15.5, MUTED)
    f.card(20, 528, 300, 98, t("資料", "Data"), [t("筆電資料夾，或", "Laptop folder, or"), t("Cloud Storage bucket", "Cloud Storage bucket")])
    f.card(350, 528, 300, 98, t("設定與內容（YAML）", "Configuration (YAML)"), [t("動作卡、門檻、視角合約、語句", "Cards, thresholds, view"), t("改規則不必改 Python", "contract, voice cues")])
    f.card(680, 528, 300, 98, t("不在計數路徑上（選用）", "Optional, not used for counting"), [t("本機 AI（Ollama）：選卡、講評", "Local LLM (Ollama)"), t("Google 登入：只驗證身分", "Google sign-in")], "#fff", LINE)
    f.path([(170, 498), (170, 526)], LIMB, 2.2, "ink", "ink")
    f.path([(500, 526), (500, 500)], LIMB, 2.2, "ink")
    f.save("system")


# ─────────────── 2 各動作的關鍵夾角 ───────────────
def angles(lang):
    f = Fig(lang, 1000, 318, "Key angles" if lang == "en" else "各動作的關鍵夾角")
    t = f.t

    def limb(ox, *pts, colour=LIMB, sw=9):
        f.path([(ox + x, y) for x, y in pts], colour, sw)

    def panel(i, title, rows, colour=INK):
        x = 6 + i * 199
        f.box(x, 6, 192, 306, "#fff", LINE, 1.5, 14)
        f.path([(x + 12, 212), (x + 180, 212)], "#c4c8cf", 2)
        f.text(x + 96, 240, title, 18, colour, True, "middle")
        f.lines(x + 96, 264, rows, 15, MUTED, 20, "middle")
        return x
    x = panel(0, t("深蹲", "Squat"), [t("膝角 ≤ 95° 算到底", "bottom: knee ≤ 95°"), t("≥ 165° 才結束", "finish: ≥ 165°")])
    hip, knee, ankle, sh = (62, 142), (122, 148), (112, 204), (92, 82)
    limb(x, sh, hip); limb(x, hip, knee, ankle, (134, 206)); limb(x, (94, 86), (148, 92))                 # noqa: E702
    f.dot(x + 104, 54, 14)
    f.arc((x + knee[0], knee[1]), (x + hip[0], hip[1]), (x + ankle[0], ankle[1]), 27)
    x = panel(1, t("伏地挺身", "Push-up"), [t("肘角 ≤ 90° 算到底", "bottom: elbow ≤ 90°"), t("身體傾角 −40–45°", "torso tilt −40 to 45°")])
    sh, el, wr = (140, 150), (100, 158), (112, 205)
    limb(x, sh, (84, 168), (20, 196)); limb(x, (20, 196), (16, 207)); limb(x, sh, el, wr, (128, 207))     # noqa: E702
    f.dot(x + 166, 138, 14)
    f.arc((x + el[0], el[1]), (x + sh[0], sh[1]), (x + wr[0], wr[1]), 24)
    x = panel(2, t("棒式", "Plank"), [t("身體線 −10–+8°", "body line −10 to +8°"), t("肩膀撐起 h ≥ 0.25", "shoulder lift h ≥ 0.25")])
    sh, el = (136, 146), (134, 204)
    limb(x, sh, (82, 164), (20, 190)); limb(x, (20, 190), (16, 206)); limb(x, sh, el, (172, 206))         # noqa: E702
    f.dot(x + 164, 134, 14)
    f.path([(x + 20, 174), (x + 130, 126)], RED, 3, dash="7 6")
    f.path([(x + 112, 160), (x + 112, 202)], TEAL, 3, "teal", "teal")
    f.text(x + 92, 192, "h", 18, TEAL, True)
    x = panel(3, t("開合跳", "Jumping jack"), [t("手臂 ≥ 125°，而且", "arms ≥ 125° and"), t("腳距 > 1.45 倍肩寬", "feet > 1.45 × shoulders")])
    limb(x, (96, 78), (96, 134)); limb(x, (96, 80), (58, 26)); limb(x, (96, 80), (134, 26)); limb(x, (96, 134), (52, 206)); limb(x, (96, 134), (140, 206))   # noqa: E702
    f.dot(x + 96, 50, 14)
    f.arc((x + 96, 82), (x + 134, 28), (x + 96, 134), 34)
    f.path([(x + 60, 188), (x + 132, 188)], TEAL, 3, "teal", "teal")
    x = panel(4, t("抬腿（beta）", "Leg raise (beta)"), [t("髖角 ≤ 110° 算抬到頂", "top: hip ≤ 110°"), t("兩腿都要看得到", "both legs visible")], WARN)
    sh, hip, ft = (46, 196), (110, 200), (128, 84)
    limb(x, sh, hip); limb(x, hip, (118, 142), ft); limb(x, (50, 200), (92, 206), sw=7)                   # noqa: E702
    f.dot(x + 24, 190, 14)
    f.arc((x + hip[0], hip[1]), (x + sh[0], sh[1]), (x + ft[0], ft[1]), 30)
    f.save("angles")


# ─────────────── 3 狀態機 ───────────────
def state_machine(lang):
    f = Fig(lang, 520, 400, "Repetition state machine" if lang == "en" else "次數狀態機")
    t = f.t

    def state(x, y, name, sub, fill="#fff", stroke=LIMB):
        f.box(x, y, 126, 54, fill, stroke, 2.2, 14)
        f.text(x + 63, y + 24, name, 17, INK, True, "middle")
        f.text(x + 63, y + 44, sub, 14.5, MUTED, at="middle")
    state(14, 20, "SETUP", t("還沒就位", "not ready"), BG)
    state(197, 20, "TOP", t("站直", "standing"), MINT, OK)
    state(36, 172, "DESCEND", t("往下", "going down"))
    state(197, 322, "BOTTOM", t("到底", "deep enough"), ROSE, RED)
    state(358, 172, "ASCEND", t("往上", "coming up"))
    f.path([(140, 47), (194, 47)], LIMB, 2.4, "ink")
    f.text(167, 36, "≥165°", 15, INK, True, "middle")
    f.curve("M215 76 C190 110 150 130 122 169", LIMB, 2.4, "ink")
    f.text(110, 116, "<155°", 16, INK, True)
    f.curve("M100 228 C110 280 150 320 194 342", LIMB, 2.4, "ink")
    f.text(76, 296, "≤95°", 16, INK, True)
    f.curve("M325 342 C370 320 410 280 420 229", LIMB, 2.4, "ink")
    f.text(424, 300, "≥105°", 16, INK, True)
    f.curve("M420 170 C410 120 370 80 326 56", OK, 3, "ok")
    f.text(394, 92, "≥165°", 16, OK, True)
    f.text(394, 112, t("判定這一下", "judge the rep"), 15, OK)
    f.curve("M160 178 C200 150 232 120 246 78", WARN, 2.4, "warn", "6 5")
    f.text(240, 122, t("沒到底就回來：", "back too early:"), 15, WARN)
    f.text(240, 141, t("半程，不算", "half rep"), 15, WARN, True)
    f.curve("M352 208 C310 230 280 270 268 319", LIMB, 1.8, "ink", "4 5")
    f.text(222, 236, t("又往下：", "down again:"), 14.5, MUTED)
    f.text(222, 254, t("同一下", "same rep"), 14.5, MUTED)
    f.save("state_machine")


# ─────────────── 4 計數曲線 ───────────────
def trace():
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    from coach.app.session import SetSession
    from coach.catalog import variation_cli
    from coach.core.config import load_config
    cfg = load_config(profile="synthetic", cli=[*variation_cli("sq_std"), "recording.enabled=false", "session.side_only_squat=true",
                                                "source.synthetic.squat_depths=[1.0,0.7,0.85]", "source.synthetic.seconds=9.4"])
    source, backend, _ = build(cfg, realtime_synthetic=False)
    pipe, session = Tier1Pipeline(cfg, backend), SetSession(cfg)
    rows, reps = [], []
    for raw in source:
        tick = session.step(pipe.step(raw), None)
        rows.append((raw.ts, tick.signal))
        reps += [e.rep for e in tick.events if e.kind == "rep"]
    return rows, reps


def counting(lang, data):
    f = Fig(lang, 520, 330, "Knee angle over time" if lang == "en" else "計數曲線")
    t, (rows, reps) = f.t, data
    x0, x1, y0, y1, t0, t1 = 52, 508, 34, 282, 1.0, 9.35

    def X(s): return x0 + (s - t0) / (t1 - t0) * (x1 - x0)                                                # noqa: E704
    def Y(a): return y1 - (a - 56) / (185 - 56) * (y1 - y0)                                               # noqa: E704
    for r in reps:
        f.o.append(f'<rect x="{X(r.t_start):.1f}" y="{y0 - 22}" width="{X(r.t_end) - X(r.t_start):.1f}" height="{y1 - y0 + 22}" fill="{MINT if r.valid else ROSE}"/>')
        mid = X((r.t_start + r.t_end) / 2)
        f.text(mid, y0 - 4, t("有效", "valid") if r.valid else t("半程", "half rep"), 17, OK if r.valid else RED, True, "middle")
    for a in (165, 95):
        f.path([(x0, Y(a)), (x1, Y(a))], MUTED, 1.4, dash="5 5")
        f.text(x0 - 6, Y(a) + 5, f"{a}°", 16, INK, True, "end")
    f.path([(X(s), Y(a)) for s, a in rows if a is not None and t0 <= s <= t1], RED, 3)
    for r in reps:
        f.dot(X(r.t_min), Y(r.rom_min), 5.5, RED, "#fff", 2)
        f.text(X(r.t_min), Y(r.rom_min) + 23, f"{r.rom_min:.0f}°", 16.5, INK, True, "middle")
    f.path([(x0, y1), (x1, y1)], LINE, 1.6)
    for s in range(2, 10, 2):
        f.text(X(s), y1 + 20, f"{s} s", 15, MUTED, at="middle")
    f.text((x0 + x1) / 2, y1 + 42, t("膝角隨時間的變化（合成人偶）", "Knee angle over time (synthetic person)"), 15.5, MUTED, at="middle")
    f.save("counting")


# ─────────────── 5 手機的路徑與時間 ───────────────
def phone(lang):
    f = Fig(lang, 520, 268, "Data path of a phone" if lang == "en" else "手機資料的路徑")
    t = f.t
    f.card(8, 40, 152, 128, t("手機", "Phone"), [t("鏡頭", "camera"), "MediaPipe", t("33 個點", "33 landmarks")], ROSE, RED, 2)
    f.card(196, 40, 128, 128, "Cloudflare", [t("公開的", "public"), t("https 網址", "https address")], SAND, WARN, 2)
    f.card(360, 40, 152, 128, t("筆電", "Laptop"), [t("檢查身分", "check access"), t("佇列", "queue"), t("計數引擎", "counting engine")], BG, LIMB, 2)
    f.path([(161, 88), (194, 88)], RED, 3, "red")
    f.path([(325, 88), (358, 88)], RED, 3, "red")
    f.path([(194, 126), (161, 126)], TEAL, 3, "teal")
    f.path([(358, 126), (325, 126)], TEAL, 3, "teal")
    f.curve("M436 38 C400 2 300 2 262 36", WARN, 2.4, "warn", "6 5")
    f.text(260, 14, t("筆電主動連出去", "opened from the laptop"), 15, WARN, True, "end")
    f.path([(14, 198), (46, 198)], RED, 3.4, "red")
    f.text(56, 203, t("骨架＋擷取時間，每秒約 57 kB", "landmarks + capture time, about 57 kB/s"), 16)
    f.path([(46, 226), (14, 226)], TEAL, 3.4, "teal")
    f.text(56, 231, t("次數、原因、語音代號、比分", "count, reason, voice cue, score"), 16)
    f.text(14, 258, t("同一條 WebSocket；影像不離開手機", "One WebSocket. Video never leaves the phone."), 15.5, MUTED)
    f.save("phone")


def timing(lang):
    f = Fig(lang, 520, 272, "Capture time and arrival time" if lang == "en" else "擷取時間與到達時間")
    t = f.t
    cap = [120 + 30 * i for i in range(12)]
    arr = [c + d for c, d in zip(cap, [8, 12, 6, 14, 128, 98, 68, 38, 8, 12, 7, 10], strict=True)]
    f.text(8, 30, t("擷取", "Captured"), 17, INK, True)
    f.text(8, 124, t("到達", "Arrived"), 17, INK, True)
    for a, b in zip(cap, arr, strict=True):
        f.path([(a, 32), (b, 110)], "#c4c8cf", 1.4)
    for a in cap:
        f.dot(a, 25, 6, TEAL)
    seen: dict[int, int] = {}
    for b in arr:
        k = round(b / 4)
        n = seen[k] = seen.get(k, -1) + 1
        f.dot(b, 118 - 7 * n, 6, RED)
    f.box(224, 132, 136, 26, ROSE, "none", 0, 6)
    f.text(292, 150, t("網路卡住 0.6 秒", "0.6 s stall"), 15, RED, True, "middle")
    f.text(8, 192, t("用到達時間：幾幀擠在一起，動作看起來變快", "Arrival time: frames pile up, the move looks fast"), 15.5, RED)
    f.text(8, 214, t("　→ 40 種網路只有 22 種數對", "  → correct count on 22 of 40 networks"), 15.5, RED, True)
    f.text(8, 238, t("用擷取時間：間隔不變", "Capture time: spacing is preserved"), 15.5, TEAL)
    f.text(8, 258, t("　→ 40 種全部數對", "  → correct count on 40 of 40"), 15.5, TEAL, True)
    f.save("timing")


# ─────────────── 6 雲端資料 ───────────────
def cloud(lang):
    f = Fig(lang, 520, 372, "Where data lives in the cloud version" if lang == "en" else "Google 版的資料放在哪裡")
    t = f.t

    def zone(x, w, title, sub, fill, stroke):
        f.box(x, 8, w, 268, fill, stroke, 2, 14)
        f.text(x + w / 2, 34, title, 17.5, INK, True, "middle")
        f.text(x + w / 2, 54, sub, 14.5, MUTED, at="middle")
    zone(8, 150, t("前端", "Front end"), t("使用者的瀏覽器", "user's browser"), ROSE, RED)
    zone(185, 150, t("後端", "Back end"), "Cloud Run", ICE, TEAL)
    zone(362, 150, t("永久儲存", "Storage"), "bucket /data", SAND, WARN)

    def item(x, y, a, b="", colour=LINE):
        f.box(x, y, 134, 56 if b else 38, "#fff", colour, 1.5, 8)
        f.text(x + 67, y + 24, a, 16, INK, True, "middle")
        if b:
            f.text(x + 67, y + 45, b, 14.5, MUTED, at="middle")
    item(16, 66, t("影像", "Video"), t("算完就丟", "never sent"), RED)
    item(16, 132, t("骨架", "Landmarks"), t("算出後送出", "sent at once"))
    item(16, 208, t("登入 cookie", "Cookie"), t("程式讀不到", "HttpOnly"))
    item(193, 66, t("檢查每個請求", "Check"), t("這是誰的資料", "every request"), TEAL)
    item(193, 132, t("計數引擎", "Engine"), t("狀態在記憶體", "in memory"))
    item(193, 208, t("登入狀態", "Session"), t("比對雜湊", "compare hash"))
    item(370, 66, t("帳號、等級", "Account"), t("編號與名稱", "ID, name, XP"))
    item(370, 132, t("錄檔", "Recordings"), t("骨架與事件", "pose, events"))
    item(370, 208, t("登入雜湊", "Hashes"), t("沒有原文", "no tokens"))
    f.path([(151, 160), (191, 160)], RED, 3, "red")
    f.path([(328, 160), (368, 160)], TEAL, 3, "teal")
    f.path([(151, 236), (191, 236)], LIMB, 2.2, "ink")
    f.path([(328, 236), (368, 236)], LIMB, 2.2, "ink", "ink")
    f.path([(328, 94), (368, 94)], TEAL, 2.2, "teal", "teal")
    f.curve("M84 278 C120 330 400 330 436 280", RED, 2.6, dash="7 6")
    f.dot(260, 317, 13, "#fff", RED, 2.6)
    f.path([(254, 311), (266, 323)], RED, 3)
    f.path([(266, 311), (254, 323)], RED, 3)
    f.text(260, 356, t("瀏覽器不能直接讀取 bucket", "The browser cannot reach the bucket directly"), 16, RED, True, "middle")
    f.save("cloud")


# ─────────────── 7 檢討的目標線 ───────────────
def review(lang):
    f = Fig(lang, 520, 300, "Correction marking" if lang == "en" else "修正標示")
    t = f.t
    knee, ankle, hip, sh = (196, 176), (182, 270), (98, 128), (138, 54)
    f.path([(40, 276), (300, 276)], "#c4c8cf", 2.4)
    for pts in ((sh, hip), (hip, knee), (knee, ankle)):
        f.path(pts, RED if knee in pts else LIMB, 13)
    f.path([ankle, (218, 272)], LIMB, 13)
    f.dot(158, 26, 17)
    u = (ankle[0] - knee[0], ankle[1] - knee[1])
    n, thigh = math.hypot(*u), math.hypot(hip[0] - knee[0], hip[1] - knee[1])
    a = math.radians(95)
    goal = (knee[0] + thigh * (u[0] * math.cos(a) - u[1] * math.sin(a)) / n, knee[1] + thigh * (u[0] * math.sin(a) + u[1] * math.cos(a)) / n)
    f.path([knee, goal], OK, 5, dash="11 9")
    f.arc(knee, hip, ankle, 42, INK, 3.4)
    now = math.degrees(math.acos((u[0] * (hip[0] - knee[0]) + u[1] * (hip[1] - knee[1])) / (n * thigh)))
    f.text(92, 218, f"{now:.0f}°", 24, INK, True)
    x = 316
    f.text(x, 60, t("看到什麼", "Measured"), 15.5, MUTED)
    f.text(x, 82, t(f"膝蓋彎到 {now:.0f}°", f"knee bent to {now:.0f}°"), 18, INK, True)
    f.text(x, 122, t("差多少", "Needed"), 15.5, MUTED)
    f.text(x, 144, t(f"需要 95°，還差 {now - 95:.0f}°", f"95°, short by {now - 95:.0f}°"), 18, RED, True)
    f.text(x, 184, t("應該到哪裡", "Goal"), 15.5, MUTED)
    f.path([(x, 202), (x + 44, 202)], OK, 5, dash="11 9")
    f.text(x + 54, 208, t("大腿的目標位置", "thigh target"), 17, OK, True)
    f.save("review")


# ─────────────── 8 方向與誤差 ───────────────
def view(lang):
    f = Fig(lang, 520, 316, "Projection error" if lang == "en" else "方向造成的角度誤差")
    t = f.t
    seen = [(90, 91.5), (80, 91.4), (70, 93.2), (65, 94.9), (60, 97.2), (50, 103.5), (45, 107.8), (30, 125.6)]      # experiments.py view

    def X(p): return 56 + (90 - p) / 60 * 440                                                             # noqa: E704
    def Y(a): return 236 - (a - 88) / 42 * 200                                                            # noqa: E704
    f.o.append(f'<rect x="{X(90):.0f}" y="28" width="{X(65) - X(90):.0f}" height="208" fill="{MINT}"/>')
    f.text((X(90) + X(65)) / 2, 48, t("可以計數", "allowed"), 16, OK, True, "middle")
    f.path([(56, Y(95)), (496, Y(95))], RED, 1.6, dash="6 5")
    f.text(494, Y(95) - 7, t("95°：算到底的門檻", "95°: depth limit"), 15, RED, at="end")
    f.path([(X(p), Y(2 * math.degrees(math.atan(math.tan(math.radians(46)) / math.sin(math.radians(p)))))) for p in range(90, 29, -2)], TEAL, 2.6, dash="8 6")
    f.path([(X(p), Y(a)) for p, a in seen], RED, 3)
    for p, a in seen:
        f.dot(X(p), Y(a), 5, RED, "#fff", 1.6)
    f.path([(56, 236), (500, 236)], LINE, 1.6)
    for p in (90, 75, 60, 45, 30):
        f.text(X(p), 256, f"{p}°", 15.5, MUTED, at="middle")
    for a in (90, 100, 110, 120):
        f.text(48, Y(a) + 5, f"{a}°", 15.5, MUTED, at="end")
    f.text(276, 278, t("鏡頭方向（90° = 正側面），真實膝角 92°", "Viewing angle (90° = side view), true knee angle 92°"), 15.5, MUTED, at="middle")
    f.path([(104, 300), (136, 300)], RED, 3)
    f.text(144, 305, t("量到的", "measured"), 15.5)
    f.path([(262, 300), (294, 300)], TEAL, 2.6, dash="8 6")
    f.text(302, 305, t("公式預測", "predicted by Eq. (3)"), 15.5)
    f.save("view")


if __name__ == "__main__":
    data = trace()
    for language in ("zh", "en"):
        for draw in (system, angles, state_machine, phone, timing, cloud, review, view):
            draw(language)
        counting(language, data)
    print("wrote", len(list(HERE.glob("*/*.svg"))), "figures")
