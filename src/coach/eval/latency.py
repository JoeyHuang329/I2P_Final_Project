"""Pair detections with the cue they triggered and split the latency (moved from tools/latency_report.py)."""

from __future__ import annotations

import numpy as np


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
            # The ≤ 200 ms promise: from the frame that confirmed the fault to sound leaving the DAC.
            r["confirm_to_sound_ms"] = float(sum(parts[1:]))
        rows.append(r)
    return rows


def stats(xs: list[float]) -> dict:
    xs = [x for x in xs if x is not None]
    if not xs:
        return {"n": 0}
    a = np.asarray(xs)
    return {"n": len(xs), "p50": round(float(np.percentile(a, 50)), 1),
            "p95": round(float(np.percentile(a, 95)), 1), "max": round(float(a.max()), 1)}
