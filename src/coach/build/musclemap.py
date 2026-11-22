"""肌群圖（03 §5.3；D5、D6）：assets/bodymap/{front,back}.json → 每張卡的正面／背面 PNG。

    主要 = 深紅 #D7263D、次要 = 淺紅 #F4A3AE、未用 = 灰 #D9D9D9
    basis: practice（沒有直接研究）→ 該區塊加 2 px 虛線外框（D6），卡片上可點開說明

只畫「這個版本相對更常用到的肌肉」，兩種深淺，沒有百分比（07 §3.1）。
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from coach.build import BODYMAP_DIR

PRIMARY, SECONDARY, UNUSED = (215, 38, 61), (244, 163, 174), (217, 217, 217)
BODY, OUTLINE, DASH = (238, 238, 238), (176, 176, 176), (70, 70, 70)
SCALE = 2                                    # 200×420 → 400×840（網頁縮小顯示，邊緣清楚）


def load_map(view: str, bodymap_dir: Path = BODYMAP_DIR) -> dict:
    return json.loads((bodymap_dir / f"{view}.json").read_text(encoding="utf-8"))


def _polys(item: dict, w: int) -> list[list[tuple[float, float]]]:
    if "ellipse" in item:
        return []
    pts = [(x * SCALE, y * SCALE) for x, y in item["poly"]]
    out = [pts]
    if item.get("mirror"):
        out.append([(w - x, y) for x, y in pts])
    return out


def _dashed(draw: ImageDraw.ImageDraw, pts, color, width=2 * SCALE // 2, dash=6, gap=4) -> None:
    closed = list(pts) + list(pts[:1])
    for (x0, y0), (x1, y1) in zip(closed[:-1], closed[1:], strict=True):
        L = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
        n = max(int(L // (dash + gap)), 1)
        for i in range(n + 1):
            a, b = i * (dash + gap) / L, min((i * (dash + gap) + dash) / L, 1.0)
            if a >= 1:
                break
            draw.line([(x0 + (x1 - x0) * a, y0 + (y1 - y0) * a),
                       (x0 + (x1 - x0) * b, y0 + (y1 - y0) * b)], fill=color, width=width)


def render(view: str, roles: dict[str, tuple[str, str]], muscles: dict[str, dict],
           bodymap_dir: Path = BODYMAP_DIR, debug: bool = False) -> Image.Image:
    """roles：muscle_id → (role, basis)。回傳 RGBA 圖。"""
    m = load_map(view, bodymap_dir)
    W, H = m["canvas"][0] * SCALE, m["canvas"][1] * SCALE
    img = Image.new("RGBA", (W, H), (255, 255, 255, 0))
    d = ImageDraw.Draw(img)
    for item in m["silhouette"].values():
        if "ellipse" in item:
            cx, cy, rx, ry = (v * SCALE for v in item["ellipse"])
            d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill=BODY, outline=OUTLINE, width=2)
        for p in _polys(item, W):
            d.polygon(p, fill=BODY, outline=OUTLINE)
    region_color: dict[str, tuple] = {}
    dashed: list[str] = []
    for mid, (role, basis) in roles.items():
        for r in muscles.get(mid, {}).get("regions", []):
            region_color[r] = PRIMARY if role == "primary" else SECONDARY
            if basis == "practice":
                dashed.append(r)
    for name, item in m["regions"].items():
        col = region_color.get(name, UNUSED)
        if debug:
            col = PRIMARY if hash(name) % 2 else SECONDARY
        for p in _polys(item, W):
            d.polygon(p, fill=col, outline=(255, 255, 255))
    for name in dashed:
        if name in m["regions"]:
            for p in _polys(m["regions"][name], W):
                _dashed(d, p, DASH)
    return img


def card_roles(spec) -> dict[str, tuple[str, str]]:
    return {m["id"]: (m["role"], m["basis"]) for m in spec.muscles}


def build(catalog, out_dir: Path, debug: bool = False) -> list[Path]:
    from coach.kb.schema import load_muscles

    muscles = load_muscles()
    out_dir.mkdir(parents=True, exist_ok=True)
    out: list[Path] = []
    for spec in catalog.values():
        roles = card_roles(spec)
        for view in ("front", "back"):
            p = out_dir / f"{spec.id}_{view}.png"
            render(view, roles, muscles).save(p, optimize=True)
            out.append(p)
    if debug:
        for view in ("front", "back"):
            render(view, {}, muscles, debug=True).save(out_dir / f"_debug_{view}.png")
    return out
