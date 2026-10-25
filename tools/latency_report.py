"""T3.6 的「程式內部」延遲拆解：從一段錄檔的 events.jsonl 算出每一次 L0 提示的各段時間。

    uv run python tools/latency_report.py "$env:COACH_DATA_DIR\\sessions\\<目錄>"
    uv run python tools/latency_report.py --latest               # 最新一段錄檔
    → docs/devlog/w3_latency/internal_<目錄名>.md / .json

每一次提示的時間線（括號內 = 用哪個時鐘量）：

    t_onset        第一個超標的幀被擷取（相機擷取執行緒的 perf_counter）
    t_confirm      確認窗滿足的那一幀被擷取                     ← onset→confirm = 確認窗 + 幀間隔
    t_decided      那一幀處理完、偵測器做出決定                 ← confirm→decided = 推論 + 濾波 + 特徵 + 規則
    t_request      交給音訊引擎                                  ← decided→request（通常 < 1 ms）
    t_first_write  第一個樣本寫進音訊驅動的緩衝                  ← request→write = 等下一個 callback（≤ 1 個 blocksize）
    dac_delay      驅動回報「這批樣本還要多久才到喇叭」          ← 音訊硬體緩衝

程式內部看不到的兩段：相機曝光到擷取（約 1–2 幀）、喇叭到耳朵（可忽略）。
所以高速攝影（tools/latency_hs.py）量到的總延遲 − 這裡的內部延遲 ≈ 相機那一段。

只有「camera」來源的錄檔有意義（合成／重播來源的時間戳是影片時間，不是 perf_counter）。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from coach.core.paths import REPO_ROOT, resolve_dir
from coach.recording.session_io import load_session

OUT = REPO_ROOT / "docs" / "devlog" / "w3_latency"


def pair_events(events: list[dict]) -> list[dict]:
    dets = [e for e in events if e.get("kind") == "detection"]
    cues = [e for e in events if e.get("kind") == "cue"]
    rows = []
    for d in dets:
        info = d["info"]
        c = next((c for c in cues if c.get("code") == info["code"]
                  and abs(c.get("t_frame", -1) - info["t_confirm"]) < 1e-6), None)
        r = {"code": info["code"], "level": info["level"], "value": info["value"],
             "threshold": info["threshold"], "view_mode": info["view_mode"],
             "onset_to_confirm_ms": 1000 * (info["t_confirm"] - info["t_onset"]),
             "confirm_to_decided_ms": 1000 * (info["t_decided"] - info["t_confirm"]),
             "cue": None if c is None else c["cue_id"],
             "outcome": None if c is None else c["outcome"]}
        if c is not None and c.get("t_first_write") is not None:
            r["decided_to_request_ms"] = 1000 * (c["t_request"] - c["t_decided"])
            r["request_to_write_ms"] = 1000 * (c["t_first_write"] - c["t_request"])
            r["dac_ms"] = None if c.get("dac_delay_s") is None else 1000 * c["dac_delay_s"]
            parts = [r["onset_to_confirm_ms"], r["confirm_to_decided_ms"], r["decided_to_request_ms"],
                     r["request_to_write_ms"], r["dac_ms"] or 0.0]
            r["internal_total_ms"] = float(sum(parts))
        rows.append(r)
    return rows


def stats(xs: list[float]) -> dict:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    a = np.asarray(xs)
    return {"n": len(xs), "p50": round(float(np.percentile(a, 50)), 1),
            "p95": round(float(np.percentile(a, 95)), 1), "max": round(float(a.max()), 1)}


COLS = [("onset_to_confirm_ms", "onset→confirm（確認窗）"),
        ("confirm_to_decided_ms", "confirm→decided（推論＋濾波＋規則）"),
        ("decided_to_request_ms", "decided→request"),
        ("request_to_write_ms", "request→first write（等 callback）"),
        ("dac_ms", "write→DAC（音訊硬體緩衝）"),
        ("internal_total_ms", "內部合計")]


def report(session_dir: Path, out_dir: Path = OUT) -> dict:
    s = load_session(session_dir)
    src = (s.meta.get("source") or {}).get("name", "")
    rows = pair_events(s.events)
    if not src.startswith("camera"):
        for r in rows:                     # 影片時間 vs perf_counter：這兩段在非相機來源沒有意義
            r["confirm_to_decided_ms"] = None
            r["internal_total_ms"] = None
    summary = {k: stats([r.get(k) for r in rows]) for k, _ in COLS}
    res = {"session": session_dir.name, "source": src, "valid_clock": src.startswith("camera"),
           "audio": (s.meta.get("audio") or {}), "n_detections": len(rows), "summary": summary,
           "rows": rows}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"internal_{session_dir.name}.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = [f"# 內部延遲拆解：{session_dir.name}", "",
             f"來源：`{src}`（{'時間戳可用' if res['valid_clock'] else '⚠ 非相機來源：時間戳不是 perf_counter，數字無意義'}）",
             f"音訊：{res['audio'].get('device', '?')}", "",
             "| 段落 | n | P50 (ms) | P95 (ms) | max (ms) |", "|---|---|---|---|---|"]
    for k, name in COLS:
        st = summary[k]
        lines.append(f"| {name} | {st.get('n', 0)} | {st.get('p50', '–')} | {st.get('p95', '–')} | "
                     f"{st.get('max', '–')} |")
    lines += ["", "相機曝光→擷取不在其中：高速攝影總延遲（tools/latency_hs.py）減去內部合計即為該段。"]
    (out_dir / f"internal_{session_dir.name}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return res


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("session", nargs="?", type=Path)
    ap.add_argument("--latest", action="store_true")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    d = a.session
    if a.latest or d is None:
        root = resolve_dir("data", "COACH_DATA_DIR") / "sessions"
        cands = sorted(root.glob("*/events.jsonl"), key=lambda p: p.stat().st_mtime)
        if not cands:
            print(f"no sessions under {root}")
            return 1
        d = cands[-1].parent
    report(d, a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
