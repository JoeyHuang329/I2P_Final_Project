"""K1 幾何掃描（v1 程式碼包 A；裁決 F4、F5）：身高 × 支撐高度 → support_incline_deg 的實際值。

    uv run python tools/k1_sweep.py                       # → docs/mvp/k1_sweep.md
    uv run python tools/k1_sweep.py --height 1.71 --chair 0.50   # 只看某個人、某張椅子

合成人偶的假設（寫進報告）：頂端時手臂鉛直（手腕在肩正下方）、腳尖踩地、身體打直。
真人在手撐椅子時手常常放得比肩前面一點，支撐線會比這裡低幾度——所以範圍兩端都留了餘裕。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from coach.catalog import load_catalog  # noqa: E402
from coach.features.core import FeatureContext, compute_all  # noqa: E402
from coach.perception.skeletons import MEDIAPIPE33 as J  # noqa: E402
from coach.sim.rig import RigParams, render  # noqa: E402

HEIGHTS = (1.55, 1.63, 1.71, 1.79, 1.87)
SETUPS = [("pu_std", "floor", 0.0, None), ("pu_knee", "knees", 0.0, None),
          ("pu_incline", "chair", 0.40, None), ("pu_incline", "chair", 0.45, None),
          ("pu_incline", "chair", 0.50, None), ("pu_wall", "wall", 0.0, 0.6),
          ("pu_wall", "wall", 0.0, 0.8), ("pu_wall", "wall", 0.0, 1.0),
          ("pu_decline", "box", 0.30, None)]


def k1(height: float, support: str, h: float, feet: float | None) -> dict[str, float]:
    p = RigParams(yaw_deg=90, pose="pushup", support=support, support_height_m=h,
                  feet_to_wall_m=feet or 0.8, height_m=height,
                  distance_m=3.0 if support == "wall" else 2.5)
    f = render(p)
    ctx = FeatureContext(px=f.kp2d_px(), vis=f.vis, J=J, kp3d=f.kp3d,
                         gravity_up=np.array([0.0, -1.0, 0.0]))
    out = compute_all(ctx, ["support_incline_deg", "incline_deg", "knee_floor_gap"])
    return {k: (None if v is None else round(v.value, 1)) for k, v in out.items()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--height", type=float)
    ap.add_argument("--chair", type=float)
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "mvp" / "k1_sweep.md")
    a = ap.parse_args(argv)
    if a.height:
        for card, sup, h, feet in SETUPS:
            if a.chair is not None and sup == "chair":
                h = a.chair
            print(card, sup, h, feet, k1(a.height, sup, h, feet))
        return 0
    cat = load_catalog()
    L = ["# K1 幾何掃描（合成人偶）", "",
         "> `tools/k1_sweep.py` 產生。表格數字 = `support_incline_deg`（腳尖或膝 → 手腕連線的仰角，度）。",
         "> 假設：頂端手臂鉛直、身體打直、側面拍攝。括號內 = 身體線 `incline_deg`（髖→肩），姿勢閘門用它。", "",
         "| 卡片 | 支撐 | 高度／腳離牆 | " + " | ".join(f"{x:.2f} m" for x in HEIGHTS) + " | 卡片範圍 |",
         "|---|---|---|" + "---|" * len(HEIGHTS) + "---|"]
    for card, sup, h, feet in SETUPS:
        cells = []
        for H in HEIGHTS:
            r = k1(H, sup, h, feet)
            cells.append(f"{r['support_incline_deg']} ({r['incline_deg']})")
        rng = "—"
        if card in cat:
            k = next((k for k in cat[card].knobs if k.knob == "incline"), None)
            rng = f"{list(k.expect)}" if k else "—"
        hdesc = f"{feet} m" if sup == "wall" else (f"{h:.2f} m" if h else "—")
        L.append(f"| `{card}` | {sup} | {hdesc} | " + " | ".join(cells) + f" | {rng} |")
    r = k1(1.71, "knees", 0.0, None)
    r2 = k1(1.71, "floor", 0.0, None)
    L += ["", "## 跪姿檢查 `knee_floor_gap`（身高 1.71 m）", "",
          f"跪姿 {r['knee_floor_gap']}、標準 {r2['knee_floor_gap']} → 卡片門檻 ≤ 0.25 可以分開兩者。", ""]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
