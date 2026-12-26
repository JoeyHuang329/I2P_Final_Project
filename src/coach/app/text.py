"""在 OpenCV 影像上畫中文（W3：語言切換）。

cv2.putText 只有 Hershey 字型，畫不出中文。這裡：
* 純 ASCII → 直接 cv2.putText（最快）
* 含非 ASCII → 用 Pillow + 系統的 CJK 字型把字畫成小圖（sprite），快取起來再貼上
  （同一句字每幀都一樣，快取命中後成本只剩一次 alpha 貼圖，約 0.05 ms）

字型搜尋順序：ui.font（config）→ Windows 微軟正黑體 → Linux Noto Sans CJK → 找不到就退回英文。
退回英文只影響畫在影像上的字（`@drawn`）；網頁、語音與事件的語言不變。
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache, wraps
from pathlib import Path

import cv2
import numpy as np

CANDIDATES = [
    r"C:\Windows\Fonts\msjh.ttc", r"C:\Windows\Fonts\msjhbd.ttc", r"C:\Windows\Fonts\mingliu.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]
PLAIN = str.maketrans({"\u00b0": " deg", "\u2013": "-", "\u2014": "-", "\u00d7": "x", "\u2192": "->", "\u2019": "'"})
_state: dict = {"font_path": None, "searched": False}


def set_font(path: str | None) -> None:
    _state["font_path"] = path if path and Path(path).exists() else None
    _state["searched"] = path is not None and _state["font_path"] is not None
    _sprite.cache_clear()
    _font.cache_clear()


def font_path() -> str | None:
    if not _state["searched"]:
        _state["searched"] = True
        env = os.environ.get("COACH_FONT")
        for p in ([env] if env else []) + CANDIDATES:
            if p and Path(p).exists():
                _state["font_path"] = p
                break
    return _state["font_path"]


def cjk_available() -> bool:
    """有 CJK 字型、而且 Pillow 載得起來（Smart App Control 理論上可能擋它的 DLL）→ True。"""
    if "pil_ok" not in _state:
        try:
            from PIL import Image, ImageDraw, ImageFont  # noqa: F401
            _state["pil_ok"] = True
        except Exception:                                   # noqa: BLE001
            _state["pil_ok"] = False
            print("[ui] Pillow unavailable -> on-screen text falls back to English")
    return _state["pil_ok"] and font_path() is not None


def drawn(fn):
    """疊圖函式：沒有中文字型時，這個函式裡翻譯的字都用英文，不要畫出問號。"""
    @wraps(fn)
    def wrapper(*a, **k):
        from coach import i18n

        if i18n.get_lang() == "en" or cjk_available():
            return fn(*a, **k)
        with i18n.using("en"):
            return fn(*a, **k)
    return wrapper


@lru_cache(maxsize=16)
def _font(size_px: int):
    from PIL import ImageFont

    return ImageFont.truetype(font_path(), size_px)


@lru_cache(maxsize=512)
def _sprite(text: str, size_px: int, color: tuple[int, int, int]) -> tuple[np.ndarray, int]:
    """回傳 (BGRA sprite, ascent)。"""
    from PIL import Image, ImageDraw

    f = _font(size_px)
    ascent, descent = f.getmetrics()
    x0, y0, x1, y1 = f.getbbox(text)
    w, h = max(x1, 1) + 2, ascent + descent + 2
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((0, 0), text, font=f, fill=(color[2], color[1], color[0], 255))
    rgba = np.asarray(im)
    return rgba[:, :, [2, 1, 0, 3]].copy(), ascent


def scale_to_px(scale: float) -> int:
    """cv2 FONT_HERSHEY_SIMPLEX 的 fontScale → 像素字高（視覺上大致相當）。"""
    return max(int(round(30 * scale)), 8)


def put_text(img: np.ndarray, text: str, org: tuple[int, int], scale: float,
             color: tuple[int, int, int], thickness: int = 1) -> None:
    """與 cv2.putText 相同的座標約定：org = 左下（基線）。"""
    if not text.isascii() and not cjk_available():
        text = text.translate(PLAIN).encode("ascii", "replace").decode()     # 最後防線；疊圖函式用 @drawn，字串本來就會是英文
    if text.isascii():
        cv2.putText(img, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thickness, cv2.LINE_AA)
        return
    spr, ascent = _sprite(text, scale_to_px(scale), tuple(int(c) for c in color))
    x, y = int(org[0]), int(org[1]) - ascent
    h, w = spr.shape[:2]
    H, W = img.shape[:2]
    xa, ya, xb, yb = max(x, 0), max(y, 0), min(x + w, W), min(y + h, H)
    if xa >= xb or ya >= yb:
        return
    s = spr[ya - y:yb - y, xa - x:xb - x]
    a = s[:, :, 3:4].astype(np.float32) / 255.0
    roi = img[ya:yb, xa:xb]
    roi[:] = (roi * (1 - a) + s[:, :, :3] * a).astype(img.dtype)


def text_width(text: str, scale: float, thickness: int = 1) -> int:
    if text.isascii() or not cjk_available():
        return cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thickness)[0][0]
    return _sprite(text, scale_to_px(scale), (255, 255, 255))[0].shape[1]


def platform_hint() -> str:
    return "Windows: C:\\Windows\\Fonts\\msjh.ttc" if sys.platform == "win32" else \
        "Linux: apt install fonts-noto-cjk"
