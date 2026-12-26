"""Prescription loop: did the system measure the static knobs right, and how fast was it ready?"""

from __future__ import annotations

from pathlib import Path

from coach.eval import gt as gtm
from coach.eval.common import OUT, TBD, find_session, stats, table, write
from coach.eval.replay import live_summary, replay

# Agreement tolerance between the system's median and a tape/protractor measurement.
TOL = {"incline": 5.0, "width": 0.15, "contact": 0.1}


def evaluate(rows: list[gtm.GTRow], root: Path | None = None, out: Path = OUT,
             replayed: dict | None = None, use_replay: bool = False) -> dict:
    """Uses the live summary by default (the prescription is interactive: the user reacted to it)."""
    replayed = {} if replayed is None else replayed
    per, ready = [], []
    for r in rows:
        d = find_session(r.session, root)
        s = live_summary(d)
        if use_replay:
            s = replayed.get(r.session) or replay(d)
            replayed[r.session] = s
        p = s.get("prescription")
        if not p:
            continue
        rd = p.get("ready") or {}
        ready.append({"session": r.session, "card": p.get("variation"), "ok": rd.get("ok"),
                      "timeout": rd.get("timeout"), "t": rd.get("t"),
                      "compliance": p.get("compliance")})
        for k, truth in r.knobs.items():
            ks = (p.get("knobs") or {}).get(k) or {}
            med = ks.get("median")
            err = None if med is None else med - truth
            per.append({"session": r.session, "card": p.get("variation"), "knob": k, "truth": truth,
                        "measured": med, "error": err,
                        "within_tol": None if err is None else abs(err) <= TOL.get(k, float("inf"))})
    by_knob = {}
    for k in sorted({p["knob"] for p in per}):
        xs = [p for p in per if p["knob"] == k and p["error"] is not None]
        by_knob[k] = {"n": len(xs), "tol": TOL.get(k),
                      "mean_abs_error": None if not xs else round(sum(abs(p["error"]) for p in xs) / len(xs), 3),
                      "bias": None if not xs else round(sum(p["error"] for p in xs) / len(xs), 3),
                      "within_tol": None if not xs else round(sum(p["within_tol"] for p in xs) / len(xs), 3)}
    res = {"ready": ready, "ready_rate": None if not ready else round(sum(bool(x["ok"]) for x in ready) / len(ready), 3),
           "ready_t": stats([x["t"] for x in ready if x["ok"]]), "by_knob": by_knob, "rows": per,
           "compliance": stats([x["compliance"] for x in ready])}
    write("prescription", _markdown(res), res, out)
    return res


def _markdown(res: dict) -> list[str]:
    md = ["# Prescription loop", ""]
    if not res["ready"]:
        return md + [f"No recordings with a variation card yet. {TBD}"]
    md += table(["metric", "value"], [
        ["sets with a card", len(res["ready"])], ["prescription confirmed", res["ready_rate"]],
        ["time to confirm p50 (s)", res["ready_t"].get("p50")], ["time to confirm p95 (s)", res["ready_t"].get("p95")],
        ["per-rep knob compliance (mean)", res["compliance"].get("mean")]])
    md += ["", "## Static knobs vs. measured truth", ""]
    if not res["by_knob"]:
        md.append(f"No `knobs` column filled in ground_truth.csv yet. {TBD}")
    else:
        md += table(["knob", "n", "mean |error|", "bias", "tolerance", "within tolerance"],
                    [[k, v["n"], v["mean_abs_error"], v["bias"], v["tol"], v["within_tol"]]
                     for k, v in res["by_knob"].items()])
    return md
