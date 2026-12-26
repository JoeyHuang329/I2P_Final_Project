"""Finding → 文字與解說卡（文字全部在 i18n 的 explain.*）。

筆電頁、手機頁、OpenCV 疊圖都用這裡的結果，不各自組字串或挑關節。
"""

from __future__ import annotations

from coach import i18n
from coach.app.setup_text import joint_text
from coach.engine.explain import NEEDED_JOINTS, Finding, primary
from coach.features.core import LOST_TRACKING
from coach.perception.skeletons import EDGES, joints

# 關節 → 要標紅的肢段
CHAINS = {"knee": (("hip", "knee", "ankle"),), "knees": (("hip", "knee", "ankle"),),
          "elbow": (("shoulder", "elbow", "wrist"),), "hip": (("shoulder", "hip", "knee"),),
          "ankle": (("knee", "ankle"),), "wrist": (("elbow", "wrist"),),
          "shoulder": (("hip", "shoulder", "elbow"),), "trunk": (("shoulder", "hip"),),
          "arms_legs": (("shoulder", "elbow", "wrist"), ("hip", "knee", "ankle"))}
ANCHOR = {"knees": "knee", "trunk": "hip", "arms_legs": "wrist"}      # 文字放在哪個關節旁


def _numbers(d: dict) -> dict[str, str]:
    """量到的值、門檻、差距 → 顯示用的數字。兩者不同時，不會被四捨五入成一樣。"""
    k = 100.0 if d["code"] == "SQ_VALGUS" else 1.0
    m, lim = k * d["measured"], k * d["limit"]
    digits = 2 if k == 1 and (d["unit"] == "ratio" or (d["unit"] == "s" and lim < 5)) else 0
    for _ in range(2):
        if m == lim or f"{m:.{digits}f}" != f"{lim:.{digits}f}":
            break
        digits += 1
    return {"measured": f"{m:.{digits}f}", "limit": f"{lim:.{digits}f}", "gap": f"{abs(m - lim):.{digits}f}"}


def _as_dict(f: Finding | dict) -> dict:
    return f if isinstance(f, dict) else f.__dict__


def describe(f: Finding | dict) -> str:
    """完整的一句話。f 可以是 Finding，或從 events.jsonl 讀回來的 dict。"""
    d = _as_dict(f)
    kw = {"joint": joint_text(d["joint"]) if d["joint"] else ""}
    if d["measured"] is not None and d["limit"] is not None:
        kw |= _numbers(d)
    elif "{measured" in i18n.t(d["text_key"]):          # 沒有量到值（舊資料）：退回原因名稱
        return i18n.t(f"reason.{d['code']}")
    return i18n.t(d["text_key"], **kw)


def tracking_hint(exercise: str) -> str:
    names = i18n.t("joint.sep").join(joint_text(j) for j in NEEDED_JOINTS[exercise])
    return i18n.t("web.extension.tracking_hint", joints=names)


def _big(d: dict) -> tuple[str, bool]:
    """解說卡最大的那幾個字，以及它是不是數字。說不清楚的數字（像素、分數）就用文字。"""
    if d["code"] == LOST_TRACKING:                      # 看不到就沒有可信的角度，只說哪個關節
        return (joint_text(d["joint"]) if d["joint"] else i18n.t(f"reason.{LOST_TRACKING}")), False
    if d["measured"] is not None:
        v = _numbers(d)["measured"]
        if d["unit"] == "deg":
            return f"{v}\u00b0", True
        if d["unit"] == "s":
            return i18n.t("explain.card.seconds", v=v), True
        if d["code"] == "SQ_VALGUS":
            return f"{v}%", True
    if d["code"] == "HALF_REP" and d["joint"] is None:  # 波比跳：少了哪個階段
        return i18n.t(d["text_key"]), False
    return i18n.t(f"reason.{d['code']}"), False


def edges_for(joint: str | None, skeleton: str) -> list[tuple[int, int]]:
    """這個關節相關的肢段（關節索引對）。沒有分左右就兩側都標。"""
    if joint is None:
        return []
    base, _, side = joint.rpartition("_")
    base, sides = (base, (side,)) if side in ("left", "right") else (joint, ("left", "right"))
    J = joints(skeleton)
    pairs = {frozenset((f"{a}_{s}", f"{b}_{s}")) for chain in CHAINS.get(base, ()) for s in sides
             for a, b in zip(chain, chain[1:], strict=False)}
    return [(getattr(J, a), getattr(J, b)) for a, b in EDGES if frozenset((a, b)) in pairs]


def anchors_for(joint: str | None) -> list[str]:
    if joint is None:
        return []
    base, _, side = joint.rpartition("_")
    if side in ("left", "right"):
        return [joint]
    return [f"{ANCHOR.get(joint, joint)}_{s}" for s in ("left", "right")]


def card(explanation: dict) -> dict | None:
    """一張解說卡（只講最主要的一個原因）。有效的那一下只有一小行餘裕；沒有東西可講時回傳 None。"""
    d = primary(explanation["findings"])
    if d is None:
        return None
    if explanation["valid"]:
        if d["unit"] != "deg":                          # 開合跳的追蹤值不是使用者看得懂的單位
            return None
        gap = _numbers(d)["gap"]
        return {"index": explanation["index"], "valid": True, "text": i18n.t("explain.card.margin", v=f"{gap}\u00b0")}
    big, number = _big(d)
    text = describe(d)
    if d["status"] and d["status"] != "locked":
        text = i18n.t(f"tracking.{d['status']}")
    lowest = d["code"] == "HALF_REP"
    return {"index": explanation["index"], "valid": False, "number": number, "big": big,
            "title": i18n.t("explain.card.title", n=explanation["index"]),
            "text": "" if text == big else text,
            "label": i18n.t("explain.card.lowest" if lowest else "explain.card.this_rep", v=big) if number else big,
            "progress": explanation.get("progress") if lowest else None, "joint": d["joint"]}


def shown_card(session, skeleton: str = "mediapipe33") -> dict | None:
    """這一刻要顯示的卡；edges 只在標紅的那幾秒有內容。"""
    shown = session.shown_explanation()
    c = card(shown[1]) if shown else None
    if c is not None:
        red = not c["valid"] and shown[0] <= session.cfg.ui.explain_joint_s
        c["edges"] = [list(e) for e in edges_for(c["joint"], skeleton)] if red else []
    return c
