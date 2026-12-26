"""新動作的真人驗證（v4 V1；docs/v4/E02）：重播 V-rec 錄檔，和人工真值比較。只報告、只建議，不改任何門檻。

    uv run python tools/validate_cards.py --status                 # 錄了哪些、哪些沒錄到、還沒填真值的指令（幾秒）
    uv run python tools/validate_cards.py                          # 重播並寫 docs/validation/new_cards.md
    uv run python tools/validate_cards.py --cards lr_single --sweep   # 加上門檻掃描與建議值
    uv run python tools/validate_cards.py --cards all --since 2026-11-23

真值來自 docs/mvp/ground_truth.csv（用 tools/eval.py gt-set 填）：
    有效 = 嘗試 → 這段是「照做」；有效 = 0 → 這段是「做錯」；其他是混合，只列出、不列入判定。
通過標準（E02 §4）：照做的有效下數與真值相差 ≤ 20%，而且做錯時被算成有效的 ≤ 20%。
不能拿來評分的錄檔會標明原因，不會當成 0/5：
    沒錄到（0 幀）、沒偵測到人、沒通過架機檢查、管理員跳過了架機檢查、讀不出來、找不到錄檔、沒填真值。
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "docs" / "validation" / "new_cards.md"
NEW = ("burpee", "leg_raise", "jack")
TOL = 0.2
NOT_RECORDED, NO_PERSON, NO_SETUP = "沒錄到（0 幀）", "有影格但沒偵測到人", "沒通過架機檢查"
UNREADABLE, MISSING, NO_TRUTH, SKIPPED = "讀不出來", "找不到錄檔", "沒填真值", "跳過了架機檢查"
ROLE = {"correct": "照做", "wrong": "做錯", "mixed": "混合"}
SWEEP = {"bottom_enter": [float(d) for d in range(-20, 21)], "top_enter": [float(d) for d in range(-20, 21)],
         "min_ecc_s": [x / 100 for x in range(-20, 21, 5)], "min_con_s": [x / 100 for x in range(-20, 21, 5)]}


@dataclass
class Trace:
    """一段錄檔用現在的程式重播的結果。calls = 餵給 RepFSM 的輸入，掃描門檻時只重跑狀態機。"""

    summary: dict
    phi: list[float]
    calls: list[tuple]
    fsm_cfg: object
    concentric_first: bool
    view: tuple[float, float]


@dataclass
class Rec:
    session: str
    card: str
    condition: str = ""
    frames: int | None = None
    attempted: int | None = None         # 真值
    valid: int | None = None
    problem: str = ""
    trace: Trace | None = field(default=None, repr=False)

    @property
    def role(self) -> str:
        if self.valid is None or self.attempted is None:
            return ""
        return "wrong" if self.valid == 0 else "correct" if self.valid == self.attempted else "mixed"

    @property
    def scored(self) -> bool:
        return self.trace is not None and not self.problem


# ─────────────── 找錄檔 ───────────────
def inspect(d: Path) -> tuple[dict, int, str]:
    """(session 設定, 幀數, 問題)。幀數看骨架檔本身，不信 meta。"""
    try:
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        s = meta.get("session") or {}
    except (OSError, ValueError, AttributeError):
        return {}, 0, UNREADABLE
    try:
        with np.load(d / "tier1.npz", allow_pickle=False) as z:
            n = len(z["ts"]) if "ts" in z.files else 0
            ok = bool(n) and bool(np.any(z["ok"]))
    except Exception:                                              # noqa: BLE001  （檔案不存在或壞掉）
        # 0 幀的錄檔有時連骨架檔都沒有
        empty = (meta.get("stats") or {}).get("frames") == 0
        return s, 0, NOT_RECORDED if empty else UNREADABLE
    if n and ok and (meta.get("summary") or {}).get("setup_skipped"):
        return s, n, SKIPPED                                       # 擺位沒確認過，不能拿來評分
    return s, n, NOT_RECORDED if n == 0 else "" if ok else NO_PERSON


def collect(rows, root: Path, cards: list[str], since: str) -> list[Rec]:
    truth = {r.session: r for r in rows}
    names = {d.name for d in root.iterdir() if d.is_dir() and d.name >= since} if root.is_dir() else set()
    names |= {r.session for r in rows if r.card in cards and r.session >= since}
    out = []
    for name in sorted(names):
        g, d = truth.get(name), root / name
        s, n, problem = inspect(d) if d.is_dir() else ({}, None, MISSING)
        card = (g.card if g else "") or s.get("variation") or ""
        if card not in cards:
            continue
        r = Rec(name, card, (g.condition if g else "") or s.get("condition") or "", n, problem=problem)
        if g is not None and g.has_counts:
            r.attempted, r.valid = g.true_attempted, g.true_valid
        elif not problem:
            r.problem = NO_TRUTH
        out.append(r)
    return out


# ─────────────── 重播 ───────────────
def trace(d: Path) -> Trace:
    from coach.app.live import build
    from coach.app.pipeline import Tier1Pipeline
    from coach.app.session import SetSession
    from coach.core.config import load_config
    from coach.eval.replay import meta, replay_cli
    from coach.geometry.calibration import Calibration

    m = meta(d)
    cfg = load_config(profile="replay", cli=[*replay_cli(m, d), "audio.backend='null'"])
    source, backend, _ = build(cfg)
    pipe, session = Tier1Pipeline(cfg, backend), SetSession(cfg)
    if m.get("calibration_at_start"):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "calib.json"
            p.write_text(json.dumps(m["calibration_at_start"]), encoding="utf-8")
            pipe.set_calibration(Calibration.load(p))
    calls: list[tuple] = []
    fsm = session.fsm
    if fsm is not None and session.exercise != "burpee":
        def tap(name, real):
            def call(*a):
                calls.append((name, a))
                return real(*a)
            return call
        for name in ("update", "interrupt_tracking"):
            setattr(fsm, name, tap(name, getattr(fsm, name)))
    phi = []
    try:
        for raw in source:
            st = pipe.step(raw)
            session.step(st, pipe.calibration.roll_deg if pipe.calibration else None)
            if session.state == "counting" and st.view is not None:
                phi.append(abs(float(st.view.phi)))
    finally:
        source.close()
        backend.close()
    view = session.spec.view if session.spec else cfg.session.view
    return Trace(session.summary().as_dict(), phi, calls, session.fsm_cfg,
                 session.exercise in ("leg_raise", "jack"), tuple(cfg.setup.view_ranges[view]))


def run_fsm(t: Trace, cfg) -> tuple[int, int]:
    """用另一組門檻重跑狀態機：(有效, 嘗試)。"""
    from coach.engine.fsm import RepFSM
    fsm = RepFSM(cfg, concentric_first=t.concentric_first)
    for name, args in t.calls:
        getattr(fsm, name)(*args)
    return fsm.reps_valid, fsm.reps_attempted


def score_all(recs: list[Rec], root: Path, log=print) -> None:
    for r in recs:
        if r.problem or not r.role:
            continue
        log(f"[validate] replay {r.session} ({r.frames} frames)")
        try:
            r.trace = trace(root / r.session)
        except Exception as e:                                     # noqa: BLE001
            r.problem = f"{UNREADABLE}: {e.__class__.__name__}"
            continue
        if r.trace.summary["setup_passed_at"] is None:
            r.problem = NO_SETUP


# ─────────────── 判定 ───────────────
def verdict(recs: list[Rec], counted=None) -> dict:
    """counted(rec) → 有效下數；預設用重播結果，掃描時換成重跑狀態機的結果。"""
    counted = counted or (lambda r: r.trace.summary["reps_valid"])
    good = [r for r in recs if r.scored and r.role == "correct"]
    bad = [r for r in recs if r.scored and r.role == "wrong"]
    # 每段分開算差距再相加：一段多算、一段少算不會互相抵消
    miss = sum(abs(counted(r) - r.valid) for r in good)
    false = sum(counted(r) for r in bad)
    n_good, n_bad = sum(r.valid for r in good), sum(r.attempted for r in bad)
    ok_good = miss <= TOL * n_good if good else None
    ok_bad = false <= TOL * n_bad if bad else None
    result = "資料不足" if None in (ok_good, ok_bad) else "通過" if ok_good and ok_bad else "未通過"
    return {"detected": sum(counted(r) for r in good), "true": n_good, "miss": miss, "false": false,
            "tried_wrong": n_bad, "ok_correct": ok_good, "ok_wrong": ok_bad, "result": result,
            "has_correct": bool(good), "has_wrong": bool(bad)}


def reasons(recs: list[Rec]) -> tuple[Counter, int]:
    """(無效原因次數, 完全沒偵測到的下數)。原因取 X1 解說裡最主要的那一個。"""
    from coach.engine.explain import primary
    out, unseen = Counter(), 0
    for r in recs:
        reps = r.trace.summary["reps"]
        unseen += max(0, r.attempted - len(reps))
        for p in reps:
            if not p["valid"]:
                main = primary((p.get("explain") or {}).get("findings") or [])
                out[main["code"] if main else ",".join(p["reasons"])] += 1
    return out, unseen


def sweep(recs: list[Rec]) -> list[dict]:
    """一次只動一個門檻。bottom／top 移動時，對應的遲滯門檻一起平移。"""
    from pydantic import ValidationError
    use = [r for r in recs if r.scored and r.role in ("correct", "wrong")]
    base = use[0].trace.fsm_cfg
    out = []
    for name, steps in SWEEP.items():
        now, passed, best = getattr(base, name), [], None
        for d in steps:
            v = round(now + d, 3) if name.endswith("_enter") else round(now * (1 + d), 3)
            change = {name: v}
            if name == "bottom_enter":
                change["bottom_exit"] = base.bottom_exit + d
            elif name == "top_enter":
                change["descend_enter"] = base.descend_enter + d
            try:
                cfg = type(base)(**(base.model_dump() | change))
            except ValidationError:
                continue
            s = verdict(use, lambda r, c=cfg: run_fsm(r.trace, c)[0])
            err = s["miss"] + s["false"]
            if best is None or (err, abs(v - now)) < best[:2]:
                best = (err, abs(v - now), v, s)
            if s["result"] == "通過":
                passed.append((v, err))
        out.append({"name": name, "now": now, "best": best[2], "best_state": best[3], **_interval(passed, now)})
    return out


def _interval(passed: list[tuple[float, int]], now: float) -> dict:
    """錯誤最少的那些值裡，取最長的連續一段；建議值 = 中間，邊際 = 到兩端的距離。"""
    if not passed:
        return {"range": None}
    least = min(e for _, e in passed)
    vals, runs = [v for v, _ in passed], [[]]
    gap = 1.5 * min((b - a for a, b in zip(vals, vals[1:], strict=False)), default=1.0)
    for v, e in passed:
        if e != least or (runs[-1] and v - runs[-1][-1] > gap):
            runs.append([])
        if e == least:
            runs[-1].append(v)
    r = max(runs, key=len)
    mid = r[len(r) // 2]
    return {"range": (r[0], r[-1]), "suggest": mid, "margin": round(min(mid - r[0], r[-1] - mid), 3),
            "errors": least, "keep": r[0] <= now <= r[-1]}


# ─────────────── 輸出 ───────────────
def pct(xs) -> str:
    xs = [x for x in xs if x is not None and np.isfinite(x)]
    if not xs:
        return "–"
    f = "{:.2f}" if max(map(abs, xs)) < 10 else "{:.0f}"
    return " / ".join(f.format(v) for v in np.percentile(xs, [10, 50, 90]))


def gt_command(r: Rec) -> str:
    valid = 5 if r.condition in ("", "normal") else 0
    return (f"uv run python tools/eval.py gt-set {r.session} --attempted 5 --valid {valid}"
            + ("" if valid else f" --condition {r.condition}"))


def state(r: Rec) -> str:
    return r.problem or (f"{ROLE[r.role]}" if r.role else "")


def coverage(cards: list[str], recs: list[Rec]) -> list[list]:
    rows = []
    for c in cards:
        mine = [r for r in recs if r.card == c]
        row = [f"`{c}`"]
        for role in ("correct", "wrong"):
            row.append(sum(r.role == role and not r.problem for r in mine) or "還沒有")
        lost = Counter(r.problem for r in mine if r.problem)
        rows.append([*row, "、".join(f"{k} ×{n}" for k, n in lost.items()) or "–"])
    return rows


def report(cards: list[str], recs: list[Rec], swept: dict[str, list[dict]], cmd: str) -> list[str]:
    from coach.eval.common import table
    from coach.i18n import t as tr
    try:
        version = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True,
                                 text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        version = "?"
    by = {c: [r for r in recs if r.card == c] for c in cards}
    md = ["# 新動作真人驗證", "",
          f"> 由 `{cmd}` 產生（{datetime.now():%Y-%m-%d %H:%M}，程式版本 {version}）。請不要手改，重跑會覆蓋。",
          "> 偵測結果是用**現在的程式**重播錄下來的骨架；真值是人工填的。",
          "> 這是初步驗證：受試者很少、每張卡只有幾下，不能當成對所有人的準確率。", "", "## 總表", ""]
    rows = []
    for c in cards:
        v = verdict(by[c])
        rows.append([f"`{c}`", f"{v['detected']}/{v['true']}" if v["has_correct"] else "還沒有",
                     f"{v['false']}/{v['tried_wrong']}" if v["has_wrong"] else "還沒有", f"**{v['result']}**"])
    md += table(["卡", "照做（算有效／真值）", "做錯（被算有效／嘗試）", "結果"], rows)
    md += ["", f"通過 = 照做的差距 ≤ {TOL:.0%}，而且做錯被算有效 ≤ {TOL:.0%}。", "", "## 每段錄檔", ""]
    md += table(["錄檔", "卡", "條件", "幀", "真值 有效/嘗試", "偵測 有效/嘗試", "狀況"],
                [[f"`{r.session}`", r.card, r.condition, r.frames,
                  "–" if r.valid is None else f"{r.valid}/{r.attempted}",
                  "–" if not r.scored else f"{r.trace.summary['reps_valid']}/{r.trace.summary['reps_attempted']}",
                  state(r)] for r in recs]) if recs else ["沒有錄檔。"]
    if any(r.problem == NOT_RECORDED for r in recs):
        md += ["", "**沒錄到（0 幀）**：檔案建立了，但鏡頭一張影格都沒有送來。這段沒有任何資料，要重錄；不列入上面的判定。"]
    for c in cards:
        use = [r for r in by[c] if r.scored]
        if not use:
            continue
        cfg = use[0].trace.fsm_cfg
        md += ["", f"## `{c}`", ""]
        rows = []
        for role in ("correct", "wrong", "mixed"):
            rs = [r for r in use if r.role == role]
            if not rs:
                continue
            reps = [p for r in rs for p in r.trace.summary["reps"]]
            phi = [x for r in rs for x in r.trace.phi]
            lo, hi = rs[0].trace.view
            inside = f"（{np.mean([lo <= x <= hi for x in phi]):.0%} 在 {lo:.0f}–{hi:.0f}°）" if phi else ""
            rows.append([ROLE[role], len(reps), pct([p["rom_min"] for p in reps]), pct([p["rom_max"] for p in reps]),
                         pct([p["ecc_s"] for p in reps]), pct([p["con_s"] for p in reps]), pct(phi) + inside])
        md += table(["", "下數", "最低值", "最高值", "離心秒", "向心秒", "視角 φ"], rows)
        md += ["", "（三個數字是 P10 / P50 / P90。）"]
        if c.startswith("bu_"):
            md += ["", "波比跳的階段門檻寫在 `engine/burpee.py`，不是這裡的角度門檻。"]
        else:
            md += ["", f"目前門檻：`bottom_enter` {cfg.bottom_enter:g}、`top_enter` {cfg.top_enter:g}、"
                       f"`min_ecc_s` {cfg.min_ecc_s:g}、`min_con_s` {cfg.min_con_s:g}。"]
            low = [p["rom_min"] for r in use if r.role == "correct" for p in r.trace.summary["reps"]]
            high = [p["rom_max"] for r in use if r.role == "correct" for p in r.trace.summary["reps"]]
            if low:
                md += [f"照做時的餘裕（正數 = 有過門檻）：到底 {cfg.bottom_enter - np.percentile(low, 90):+.0f}（P90），"
                       f"回到頂端 {np.percentile(high, 10) - cfg.top_enter:+.0f}（P10）。"]
        for role in ("correct", "wrong"):
            rs = [r for r in use if r.role == role]
            why, unseen = reasons(rs)
            if why or unseen:
                parts = [f"{tr(f'reason.{k}')}（`{k}`）×{n}" for k, n in why.most_common()]
                parts += [f"完全沒偵測到 ×{unseen}"] if unseen else []
                md += ["", f"{ROLE[role]}時的無效原因：" + "、".join(parts)]
        if c in swept:
            md += ["", "**門檻掃描**（一次只動一個；只是建議，沒有改任何檔案）", ""]
            md += table(["門檻", "目前", "通過的範圍", "建議", "到邊緣的距離"], [
                [f"`{s['name']}`", s["now"], "沒有" if s["range"] is None else f"{s['range'][0]:g}–{s['range'][1]:g}",
                 f"掃不到；最好的是 {s['best']:g}（差 {s['best_state']['miss']}、誤判 {s['best_state']['false']}）"
                 if s["range"] is None else "維持" if s["keep"] else f"{s['suggest']:g}",
                 "–" if s["range"] is None else s["margin"]] for s in swept[c]])
    return md


def main(argv=None) -> int:
    from coach.catalog import load_catalog
    from coach.eval import gt as gtm
    from coach.eval.common import default_gt, sessions_root, table

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cards", default="new", help="new (default: the 9 v2 cards), all, or a comma-separated list")
    ap.add_argument("--since", default="2026-12-24", help="only recordings from this day on")
    ap.add_argument("--status", action="store_true", help="list recordings only; no replay, no report")
    ap.add_argument("--sweep", action="store_true", help="also scan thresholds and suggest values (changes nothing)")
    ap.add_argument("--gt", type=Path, default=None)
    ap.add_argument("--sessions", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="replace")
    cat = load_catalog()
    counted = [c for c in cat if cat[c].exercise != "plank"]       # 棒式不計次
    cards = ([c for c in counted if cat[c].exercise in NEW] if a.cards == "new"
             else counted if a.cards == "all" else [c.strip() for c in a.cards.split(",") if c.strip()])
    bad = [c for c in cards if c not in counted]
    if bad or not cards:
        ap.error(f"unknown or uncounted card: {', '.join(bad) or a.cards}")
    root = a.sessions or sessions_root()
    recs = collect(gtm.load(a.gt or default_gt()), root, cards, a.since)

    print("\n".join(table(["卡", "照做", "做錯", "不能用的錄檔"], coverage(cards, recs))))
    for r in recs:
        if r.problem == NOT_RECORDED:
            print(f"\n[沒錄到] {r.session}（{r.card}）：0 幀，請重錄")
    todo = [r for r in recs if r.problem == NO_TRUTH]
    if todo:
        print("\n還沒填真值。照實際做的下數改數字後執行：")
        print("\n".join(f"  {gt_command(r)}" for r in todo))
        print("  做錯的那一段：--valid 0 --condition wrong（網頁錄的都標成 normal，要自己改）")
    if a.status:
        return 0
    score_all(recs, root)
    swept = {}
    if a.sweep:
        for c in cards:
            mine = [r for r in recs if r.card == c and r.scored]
            if c.startswith("bu_") or not any(r.role in ("correct", "wrong") for r in mine):
                continue
            if verdict(mine)["result"] == "未通過":
                print(f"[validate] sweep {c}")
                swept[c] = sweep(mine)
    cmd = "uv run python tools/validate_cards.py " + " ".join(argv if argv is not None else sys.argv[1:])
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(report(cards, recs, swept, cmd.strip())) + "\n", encoding="utf-8")
    print(f"\n[validate] wrote {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
