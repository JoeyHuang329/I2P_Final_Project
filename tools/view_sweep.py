"""視角掃描（v1 程式碼包 A；03 §2.2「Day 1 的第一個實驗」、E2）。

在合成測試台上，以已知真值掃描 yaw 0–90°、三種 world 深度雜訊，量每個新特徵的誤差：

    hand_width_ratio_3d    伏地挺身頂端（手距 0.6 / 1.1 倍肩寬）
    stance_width_ratio_3d  站姿（站距 1.1 / 1.7 倍肩寬）
    knee_angle / knee_angle_3d    深蹲最低點（2D 與 3D 對照）
    elbow_angle / elbow_angle_3d  伏地挺身最低點
    kasr_3d                站姿，SQ_VALGUS 的基準
    split_length_ratio / front_knee_angle  分腿蹲

真值一律是「無雜訊 world 3D 的幾何量」（2D 角度與 3D 角度用同一個真值比較，所以 2D 的透視偏差會被量到）。

雜訊有兩部分（每 30 幀 = 1 秒為一段）：
    持續偏差：每段每個關節一個固定的 3D 偏移（深度軸 σ = noise_z、另外兩軸 0.3σ）——模擬 MediaPipe
              的深度歧義（同一個姿勢會穩定地被估成同一個錯的深度，取中位數消除不了）
    逐幀雜訊：σ 為上述的一半；2D 另有每段 2 px 的持續偏差＋逐幀 1.5 px 高斯雜訊

誤差有兩種：逐幀 |誤差| 的 P95，以及「1 秒中位數」（30 幀取中位數，處方迴圈的靜態旋鈕就是這樣量）
的 |誤差| P95。依 tolerance 決定建議的視角合約：
    full     ：中雜訊（0.05 m）下 1 秒中位數 P95 ≤ tolerance
    degraded ：只有低雜訊（0.02 m）下過
    off      ：都不過

⚠ 雜訊模型是假設。真實 MediaPipe 的誤差有偏差、會隨姿勢改變，這份報告只能排除「連理想情況都不行」的視角；
  結論要在 Day 1 上午 2 的實機上確認。

    uv run python tools/view_sweep.py                  # → docs/mvp/view_sweep.md + .json
    uv run python tools/view_sweep.py --frames 120 --step 10   # 快速版
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from coach.features.core import FeatureContext, compute_all  # noqa: E402
from coach.perception.skeletons import MEDIAPIPE33 as J  # noqa: E402
from coach.sim.rig import RigParams, render  # noqa: E402

NOISE_Z = (0.02, 0.05, 0.08)       # 低 / 中 / 高
NOISE_PX = 1.5
G_UP = np.array([0.0, -1.0, 0.0])

# (名稱, 特徵, 姿勢參數, tolerance)
CASES = [
    ("pushup_hands_narrow", "hand_width_ratio_3d",
     dict(pose="pushup", hand_width_ratio=0.6, distance_m=2.3), 0.15),
    ("pushup_hands_std", "hand_width_ratio_3d",
     dict(pose="pushup", hand_width_ratio=1.1, distance_m=2.3), 0.15),
    ("pushup_hands_narrow_2d", "hand_width_ratio",
     dict(pose="pushup", hand_width_ratio=0.6, distance_m=2.3), 0.15),
    ("pushup_hands_std_2d", "hand_width_ratio",
     dict(pose="pushup", hand_width_ratio=1.1, distance_m=2.3), 0.15),
    ("stance_std_2d", "stance_width_ratio_sh", dict(stance_width_ratio=1.1), 0.15),
    ("stance_wide_2d", "stance_width_ratio_sh", dict(stance_width_ratio=1.7), 0.15),
    ("stance_std", "stance_width_ratio_3d", dict(stance_width_ratio=1.1), 0.15),
    ("stance_wide", "stance_width_ratio_3d", dict(stance_width_ratio=1.7), 0.15),
    ("squat_bottom_2d", "knee_angle", dict(stance_width_ratio=1.1, squat=1.0), 8.0),
    ("squat_bottom_3d", "knee_angle_3d", dict(stance_width_ratio=1.1, squat=1.0), 8.0),
    ("pushup_bottom_2d", "elbow_angle", dict(pose="pushup", depth=1.0, distance_m=2.3), 8.0),
    ("pushup_bottom_3d", "elbow_angle_3d", dict(pose="pushup", depth=1.0, distance_m=2.3), 8.0),
    ("kasr_stand", "kasr_3d", dict(stance_width_ratio=1.1), 0.08),
    ("kasr_stand_2d", "kasr", dict(stance_width_ratio=1.1), 0.08),
    ("pushup_chair_k1", "support_incline_deg",
     dict(pose="pushup", support="chair", support_height_m=0.5, height_m=1.71, distance_m=2.5), 5.0),
    ("split_ratio", "split_length_ratio", dict(split_ratio=1.0), 0.15),
    ("split_front_knee", "front_knee_angle", dict(split_ratio=1.0, squat=1.0), 8.0),
]


def _support_incline_true(frame) -> float | None:
    """K1 真值：world 3D 中 腳尖→手腕 連線相對水平面的仰角（相機 y 向下、無翻滾）。"""
    P = frame.kp3d
    w = (P[J.wrist_left] + P[J.wrist_right]) / 2
    f = (P[J.foot_index_left] + P[J.foot_index_right]) / 2
    d = w - f
    return float(np.degrees(np.arcsin(-d[1] / np.linalg.norm(d))))


def feat(frame, name: str) -> float | None:
    if name == "support_incline_true":
        return _support_incline_true(frame)
    ctx = FeatureContext(px=frame.kp2d_px(), vis=frame.vis, J=J, kp3d=frame.kp3d, gravity_up=G_UP)
    f = compute_all(ctx, [name])[name]
    return None if f is None else f.value


TRUTH_OF = {"knee_angle": "knee_angle_3d", "elbow_angle": "elbow_angle_3d",
            "hand_width_ratio": "hand_width_ratio_3d", "stance_width_ratio_sh": "stance_width_ratio_3d",
            "kasr": "kasr_3d", "support_incline_deg": "support_incline_true"}
BIAS_PX = 2.0      # 2D 持續偏差（每段每個關節，像素）
AXIS_W = np.array([0.3, 0.3, 1.0])


def run_case(kw: dict, name: str, yaw: float, noise_z: float, frames: int,
             rng: np.random.Generator) -> dict:
    p = replace(RigParams(), yaw_deg=yaw, **kw)
    truth = feat(render(p), TRUTH_OF.get(name, name))
    vals = []
    for i in range(frames):
        if i % 30 == 0:
            bias = rng.normal(0, 1, (33, 3)) * AXIS_W * noise_z
            bias_px = rng.normal(0, BIAS_PX, (33, 2))
        f = render(p, rng=rng, noise_px=NOISE_PX)
        kp3d = f.kp3d + bias + rng.normal(0, 1, (33, 3)) * AXIS_W * noise_z * 0.5
        kp2d = f.kp2d + bias_px / np.array(f.image_wh)
        vals.append(feat(f.replace(kp3d=kp3d, kp2d=kp2d), name))
    ok = [v for v in vals if v is not None]
    if truth is None or len(ok) < frames * 0.5:
        return {"truth": truth, "n": len(ok), "p95": None, "p95_1s": None, "bias": None}
    err = np.abs(np.asarray(ok) - truth)
    chunks = [np.median(ok[i:i + 30]) - truth for i in range(0, len(ok) - 29, 30)]
    return {"truth": round(truth, 3), "n": len(ok), "p95": round(float(np.percentile(err, 95)), 3),
            "p95_1s": round(float(np.percentile(np.abs(chunks), 95)), 3) if chunks else None,
            "bias": round(float(np.median(ok) - truth), 3)}


def classify(rows: dict, tol: float) -> str:
    def ok(nz):
        r = rows.get(nz)
        return r is not None and r["p95_1s"] is not None and r["p95_1s"] <= tol
    return "full" if ok(0.05) else ("degraded" if ok(0.02) else "off")


def ranges(modes: dict[float, str]) -> dict[str, list[float]]:
    """把逐角度的 full/degraded 歸納成區間（最大的連續段）。"""
    out = {}
    for m in ("full", "degraded"):
        ys = sorted(y for y, v in modes.items() if v == m or (m == "degraded" and v == "full"))
        if ys:
            out[m] = [ys[0], ys[-1]]
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", type=int, default=600)
    ap.add_argument("--step", type=float, default=5.0)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "mvp" / "view_sweep.md")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--only", nargs="*", help="只跑這些案例（不寫報告）")
    a = ap.parse_args(argv)
    rng = np.random.default_rng(a.seed)
    yaws = list(np.arange(0.0, 90.0 + 1e-6, a.step))
    result = {"noise_px": NOISE_PX, "noise_z": NOISE_Z, "frames": a.frames, "cases": {}}
    for cname, fname, kw, tol in CASES:
        if a.only and cname not in a.only:
            continue
        per_yaw = {}
        for y in yaws:
            per_yaw[float(y)] = {nz: run_case(kw, fname, y, nz, a.frames, rng) for nz in NOISE_Z}
        modes = {y: classify(r, tol) for y, r in per_yaw.items()}
        result["cases"][cname] = {"feature": fname, "tolerance": tol, "per_yaw": per_yaw,
                                  "modes": modes, "ranges": ranges(modes)}
        print(f"{cname:22s} {fname:22s} {ranges(modes)}")

    if a.only:
        return 0
    # ── E2 判定：45° 深蹲 ──
    def at(case, yaw, nz=0.05):
        return result["cases"][case]["per_yaw"][float(yaw)][nz]["p95_1s"]
    knee45, stance45 = at("squat_bottom_3d", 45), at("stance_std", 45)
    e2 = knee45 is not None and stance45 is not None and knee45 <= 8.0 and stance45 <= 0.15
    result["E2"] = {"knee_angle_3d_p95_1s_at45": knee45, "stance_ratio_p95_1s_at45": stance45,
                    "knee_angle_2d_p95_1s_at45": at("squat_bottom_2d", 45),
                    "decision": "single_oblique45" if e2 else "two_stage"}
    # 替代方案：60° 單一擺位，K2 用 2D 比值、K3 用 2D 膝角（同樣的門檻）
    alt = {"knee_angle_2d_p95_1s_at60": at("squat_bottom_2d", 60),
           "stance_ratio_2d_p95_1s_at60": at("stance_std_2d", 60),
           "stance_wide_2d_p95_1s_at60": at("stance_wide_2d", 60),
           "hand_ratio_2d_narrow_p95_1s_at60": at("pushup_hands_narrow_2d", 60),
           "elbow_angle_2d_p95_1s_at60": at("pushup_bottom_2d", 60),
           "stance_ratio_2d_p95_1s_at45": at("stance_std_2d", 45)}
    alt["passes"] = all(v is not None for v in alt.values()) and alt["knee_angle_2d_p95_1s_at60"] <= 8 \
        and alt["stance_ratio_2d_p95_1s_at60"] <= 0.15 and alt["stance_wide_2d_p95_1s_at60"] <= 0.15
    result["alt_60"] = alt

    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.with_suffix(".json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
    a.out.write_text(render_md(result, yaws), encoding="utf-8")
    print(f"[E2] {result['E2']}")
    print(f"[alt 60] {result['alt_60']}")
    print(f"[saved] {a.out} / .json")
    return 0


def render_md(r: dict, yaws) -> str:
    L = ["# 視角掃描報告（合成測試台）", "",
         f"> `tools/view_sweep.py` 產生 ｜ 每格 {r['frames']} 幀 ｜ 像素雜訊 {r['noise_px']} px ｜ "
         f"world 深度雜訊 σ = {', '.join(str(x) for x in r['noise_z'])} m（低／中／高）", "",
         "表格數字 = 「1 秒中位數」的 |誤差| P95（處方迴圈的靜態旋鈕就是這樣量的）。"
         "比值單位為倍數、角度單位為度。", "",
         "⚠ 雜訊模型是假設；這份報告只能排除「連理想情況都不行」的視角，結論需在實機上確認。", "",
         "## E2 判定（深蹲 45° 單一擺位）", ""]
    e = r["E2"]
    L += ["| 項目 | 中雜訊 P95（1 秒中位數） | 門檻 |", "|---|---|---|",
          f"| 3D 膝角（最低點） | {e['knee_angle_3d_p95_1s_at45']} ° | ≤ 8° |",
          f"| 2D 膝角（最低點，對照） | {e['knee_angle_2d_p95_1s_at45']} ° | — |",
          f"| 站距比（3D） | {e['stance_ratio_p95_1s_at45']} | ≤ 0.15 |", "",
          f"**結果：`{e['decision']}`**（single_oblique45 = 單一 45° 擺位；two_stage = 兩段式）", "",
          "## 替代方案：斜側 60° 單一擺位（K2 用 2D 比值、K3 用 2D 角度）", "",
          "| 項目 | 中雜訊 P95（1 秒中位數） |", "|---|---|"]
    for k, v in r["alt_60"].items():
        if k != "passes":
            L.append(f"| `{k}` | {v} |")
    L += ["", f"**60° 是否同時通過 8° 與 0.15：`{r['alt_60']['passes']}`**", "",
          "## 建議的視角合約區間（|φ|，度）", "",
          "| 案例 | 特徵 | 容許誤差 | full | degraded |", "|---|---|---|---|---|"]
    for name, c in r["cases"].items():
        rg = c["ranges"]
        L.append(f"| {name} | `{c['feature']}` | {c['tolerance']} | {rg.get('full', '—')} | "
                 f"{rg.get('degraded', '—')} |")
    L += ["", "## 逐角度明細（中雜訊 0.05 m；括號內為逐幀 P95）", ""]
    sel = [y for y in yaws if y % 15 == 0]
    L.append("| 案例 | " + " | ".join(f"{y:.0f}°" for y in sel) + " |")
    L.append("|---|" + "---|" * len(sel))
    for name, c in r["cases"].items():
        cells = []
        for y in sel:
            x = c["per_yaw"][float(y)][0.05]
            cells.append("—" if x["p95_1s"] is None else f"{x['p95_1s']} ({x['p95']})")
        L.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    sys.exit(main())
