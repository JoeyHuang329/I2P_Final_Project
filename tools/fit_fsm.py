"""T2.4 FSM 參數擬合：從「標準組」與「刻意半程組」的錄檔，找出 bottom_enter 等閾值。

    uv run python tools/fit_fsm.py "$env:COACH_DATA_DIR\\sessions\\*_squat_*"
    uv run python tools/fit_fsm.py data\\sessions\\* --exercise squat --out docs\\devlog\\w2_fit

標籤從哪來：每段錄檔 meta.json 的 session.condition——錄的時候就指定：
    --condition normal              整段都是標準
    --condition half                整段都是刻意半程
    --condition pattern:FFHFFHFFHF  計畫 T2.4「每段含正常與刻意半程」：第 k 下照字母（F=標準、H=半程）
這樣不需要事後逐下人工標註，而且標籤是「受試者被指示做什麼」，
不是「規則引擎判了什麼」（避免計畫 T5.8 提醒的循環論證）。
pattern 模式下若切出的下數與字母數不同，該段會被跳過並提示（多半是受試者多做/少做一下）。

方法（不依賴現行 FSM 閾值，避免「用答案找答案」）：
1. 以錄檔重播整條管線（濾波、特徵完全照現行 config），取主訊號（深蹲 = knee_angle）。
2. 用局部極小值（顯著度 ≥ 25°、間隔 ≥ 0.8 s）切出每一下，記錄該下的最小值與前面站姿的最大值。
3. bottom_enter：normal 與 half 兩組「最小值」分布之間，使誤判數最少的切點；
   有重疊時回報重疊程度（這比數字本身更重要：重疊代表半程與標準在這個訊號上分不開）。
4. top_enter：站姿最大值的第 10 百分位 − 5°；descend_enter = top_enter − 10；bottom_exit = bottom_enter + 10。
5. min_ecc_s / min_con_s：標準組的第 5 百分位 × 0.6（留給慢的人；BOUNCING 要抓的是明顯彈震）。

輸出：建議的 YAML 片段（貼到 config/users/<uid>.yaml 或 defaults.yaml）、直方圖、JSON。
理由請寫進 devlog——第 9 週您需要解釋「為什麼是這些數字」。
"""

from __future__ import annotations

import argparse
import glob
import json
import sys
from pathlib import Path

import numpy as np
from scipy.signal import find_peaks

from coach.app.pipeline import Tier1Pipeline
from coach.core.config import load_config
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.plugins import load_all
from coach.recording.session_io import load_session

REPO = Path(__file__).resolve().parents[1]


def signal_of(session_dir: Path, exercise: str, cli: list[str]) -> tuple[np.ndarray, np.ndarray]:
    cfg = load_config(profile="replay", cli=[f"source.replay.session={session_dir}",
                                            f"session.exercise={exercise}", *cli])
    name = cfg.engine.fsm[exercise].signal
    src = FRAME_SOURCES.build(cfg.source)
    pipe = Tier1Pipeline(cfg, POSE_BACKENDS.build(cfg.perception.tier1))
    ts, vs = [], []
    for raw in src:
        st = pipe.step(raw)
        v = st.feature(name) if st.pose_raw.ok else None
        ts.append(raw.ts)
        vs.append(np.nan if v is None else v)
    return np.asarray(ts), np.asarray(vs)


def segment(ts: np.ndarray, v: np.ndarray) -> list[dict]:
    ok = np.isfinite(v)
    if ok.sum() < 10:
        return []
    f = np.interp(ts, ts[ok], v[ok])
    fps = 1.0 / np.median(np.diff(ts))
    mins, _ = find_peaks(-f, prominence=25, distance=max(int(0.8 * fps), 1))
    reps = []
    bounds = [0, *mins.tolist(), len(f) - 1]
    for j, k in enumerate(mins):
        # 頂端 = 與前/後一個極小值之間的最大值（不用 find_peaks 找極大值：訊號結尾的站姿平台不算「峰」）
        lo, hi = bounds[j], bounds[j + 2]
        b = lo + int(np.argmax(f[lo:k + 1]))
        a = k + int(np.argmax(f[k:hi + 1]))
        if f[a] - f[k] < 25 or f[b] - f[k] < 25:
            continue                                   # 錄檔在這一下中途結束/開始
        top = max(f[b], f[a])
        # 離心/向心時間：以「離站姿峰值 10° 以內」為起訖，與 RepFSM 的生理定義一致
        i0 = b + int(np.argmax(f[b:k] < f[b] - 10)) if np.any(f[b:k] < f[b] - 10) else b
        i1 = k + int(np.argmax(f[k:a + 1] > f[a] - 10)) if np.any(f[k:a + 1] > f[a] - 10) else a
        reps.append({"min": float(f[k]), "top_before": float(f[b]), "top": float(top),
                     "ecc_s": float(ts[k] - ts[i0]), "con_s": float(ts[i1] - ts[k]),
                     "t_min": float(ts[k])})
    return reps


def rep_labels(cond: str) -> str | list[str] | None:
    """condition → 整段同一標籤（str）或逐下標籤（list）；無法用於擬合 → None。"""
    if cond in ("normal", "half"):
        return cond
    if cond.startswith("pattern:"):
        pat = cond.split(":", 1)[1].strip().upper()
        if pat and set(pat) <= {"F", "H"}:
            return ["normal" if ch == "F" else "half" for ch in pat]
    return None


def best_threshold(full: np.ndarray, half: np.ndarray) -> tuple[float, int, str]:
    """回傳 (切點, 誤判數, 說明)。full 的最小值應 ≤ 切點、half 應 > 切點。"""
    if len(full) == 0 or len(half) == 0:
        return float("nan"), -1, "need both normal and half sessions"
    if full.max() < half.min():
        return float((full.max() + half.min()) / 2), 0, "separable (gap " \
            f"{half.min() - full.max():.1f} deg)"
    cands = np.unique(np.concatenate([full, half]))
    errs = [int((full > c).sum() + (half <= c).sum()) for c in cands]
    k = int(np.argmin(errs))
    return float(cands[k]), errs[k], "OVERLAP: normal and half minima overlap"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sessions", nargs="+", help="session dirs or glob patterns")
    ap.add_argument("--exercise", default="squat")
    ap.add_argument("--out", type=Path, default=REPO / "docs" / "devlog" / "w2_fit")
    ap.add_argument("--set", nargs="*", default=[], dest="cli")
    a = ap.parse_args()

    load_all()
    dirs = sorted({Path(p) for pat in a.sessions for p in glob.glob(pat)
                   if (Path(p) / "tier1.npz").exists()})
    if not dirs:
        print("no session directories with tier1.npz found")
        return 1
    rows = []
    for d in dirs:
        meta = load_session(d).meta
        sess = meta.get("session", {})
        if sess.get("exercise") != a.exercise:
            continue
        cond = str(sess.get("condition", "normal"))
        labels = rep_labels(cond)
        if labels is None:
            print(f"  skip {d.name} (condition={cond})")
            continue
        reps = segment(*signal_of(d, a.exercise, a.cli))
        if isinstance(labels, list):
            if len(labels) != len(reps):
                print(f"  skip {d.name}: pattern has {len(labels)} reps but found {len(reps)}")
                continue
        else:
            labels = [labels] * len(reps)
        print(f"  {d.name}: {cond:12s} {len(reps)} reps, minima "
              f"{[round(r['min']) for r in reps]}")
        for r, lab in zip(reps, labels, strict=True):
            rows.append(r | {"label": lab, "session": d.name,
                             "subject": sess.get("subject_id", "?")})

    full = np.array([r["min"] for r in rows if r["label"] == "normal"])
    half = np.array([r["min"] for r in rows if r["label"] == "half"])
    tops = np.array([r["top_before"] for r in rows])
    bottom, n_err, note = best_threshold(full, half)
    top_enter = float(np.percentile(tops, 10) - 5) if len(tops) else float("nan")
    ecc = np.array([r["ecc_s"] for r in rows if r["label"] == "normal"])
    con = np.array([r["con_s"] for r in rows if r["label"] == "normal"])
    result = {
        "exercise": a.exercise, "n_sessions": len(dirs), "n_reps_normal": int(len(full)),
        "n_reps_half": int(len(half)), "subjects": sorted({r["subject"] for r in rows}),
        "bottom_enter": round(bottom, 1), "misclassified": n_err, "note": note,
        "bottom_exit": round(bottom + 10, 1),
        "top_enter": round(top_enter, 1), "descend_enter": round(top_enter - 10, 1),
        "min_ecc_s": round(float(np.percentile(ecc, 5) * 0.6), 2) if len(ecc) else None,
        "min_con_s": round(float(np.percentile(con, 5) * 0.6), 2) if len(con) else None,
        "normal_min_range": [float(full.min()), float(full.max())] if len(full) else None,
        "half_min_range": [float(half.min()), float(half.max())] if len(half) else None,
    }
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / f"fit_{a.exercise}.json").write_text(json.dumps({"result": result, "reps": rows},
                                                             indent=2), encoding="utf-8")
    yaml_snip = (f"engine:\n  fsm:\n    {a.exercise}:\n"
                 f"      top_enter: {result['top_enter']}\n"
                 f"      descend_enter: {result['descend_enter']}\n"
                 f"      bottom_exit: {result['bottom_exit']}\n"
                 f"      bottom_enter: {result['bottom_enter']}\n"
                 f"      min_ecc_s: {result['min_ecc_s']}\n"
                 f"      min_con_s: {result['min_con_s']}\n")
    (a.out / f"fit_{a.exercise}.yaml").write_text(yaml_snip, encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(9, 4))
    bins = np.arange(40, 185, 2.5)
    if len(full):
        ax.hist(full, bins=bins, alpha=0.7, label=f"normal (n={len(full)})", color="#1f5fa8")
    if len(half):
        ax.hist(half, bins=bins, alpha=0.7, label=f"half (n={len(half)})", color="#e67e22")
    if np.isfinite(bottom):
        ax.axvline(bottom, color="#c0392b", lw=2, label=f"bottom_enter {bottom:.1f}")
        ax.axvline(bottom + 10, color="#c0392b", lw=1, ls=":", label="bottom_exit")
    if np.isfinite(top_enter):
        ax.axvline(top_enter, color="#27ae60", lw=1.5, label=f"top_enter {top_enter:.1f}")
    ax.set_xlabel("per-rep minimum of signal (deg)")
    ax.set_ylabel("reps")
    ax.set_title(f"{a.exercise}: {note}")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(a.out / f"fit_{a.exercise}.png", dpi=130)

    print(json.dumps(result, indent=2))
    print("\nsuggested YAML (paste into config/users/<uid>.yaml or defaults.yaml):\n" + yaml_snip)
    print(f"[saved] {a.out}/fit_{a.exercise}.(json|yaml|png)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
