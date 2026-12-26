"""Safety warnings: per-rep detection quality (replay) and warning latency (live camera recordings)."""

from __future__ import annotations

from pathlib import Path

from coach.engine.detectors import BUILDERS
from coach.eval import gt as gtm
from coach.eval.common import OUT, TBD, find_session, table, write
from coach.eval.latency import pair_events, stats
from coach.eval.replay import meta, replay
from coach.recording.session_io import load_session

TARGET_MS = 200.0
SAFETY_CODES = set(BUILDERS)      # PU_SAG, SQ_VALGUS, PL_SAG


def evaluate(rows: list[gtm.GTRow], root: Path | None = None, out: Path = OUT,
             replayed: dict | None = None) -> dict:
    replayed = {} if replayed is None else replayed
    codes: dict[str, dict[str, int]] = {}
    per = []
    lat_rows = []
    for r in rows:
        d = find_session(r.session, root)
        m = meta(d)
        if (m.get("source") or {}).get("name", "").startswith("camera"):
            lat_rows += [x | {"session": r.session} for x in pair_events(load_session(d).events)]
        if not r.has_counts or (m.get("session") or {}).get("exercise") == "plank":
            continue
        rp = replayed.get(r.session) or replay(d)
        replayed[r.session] = rp
        got = {p["index"]: {v for v in p.get("violations") or [] if v in SAFETY_CODES} for p in rp.get("reps") or []}
        n = max([0, *got, *r.faults])
        for i in range(1, n + 1):
            t, g = r.faults.get(i, set()) & SAFETY_CODES, got.get(i, set())
            for c in t | g:
                s = codes.setdefault(c, {"tp": 0, "fp": 0, "fn": 0})
                s["tp" if (c in t and c in g) else ("fn" if c in t else "fp")] += 1
            if t or g:
                per.append({"session": r.session, "rep": i, "truth": sorted(t), "detected": sorted(g)})
    for s in codes.values():
        s["precision"] = None if s["tp"] + s["fp"] == 0 else round(s["tp"] / (s["tp"] + s["fp"]), 3)
        s["recall"] = None if s["tp"] + s["fn"] == 0 else round(s["tp"] / (s["tp"] + s["fn"]), 3)
    lat = {k: stats([x.get(k) for x in lat_rows]) for k in
           ("onset_to_confirm_ms", "confirm_to_decided_ms", "decided_to_request_ms", "request_to_write_ms",
            "dac_ms", "confirm_to_sound_ms", "internal_total_ms")}
    ok = [x["confirm_to_sound_ms"] <= TARGET_MS for x in lat_rows if x.get("confirm_to_sound_ms") is not None]
    res = {"by_code": codes, "rows": per, "latency": lat, "latency_rows": lat_rows,
           "within_target": None if not ok else round(sum(ok) / len(ok), 3), "target_ms": TARGET_MS}
    write("safety", _markdown(res), res, out)
    return res


def _markdown(res: dict) -> list[str]:
    md = ["# Safety warnings", "", "## Per-rep detection (replay vs. human labels)", ""]
    if not res["by_code"]:
        md.append(f"No labelled faults yet (fill the `faults` column). {TBD}")
    else:
        md += table(["code", "TP", "FP", "FN", "precision", "recall"],
                    [[c, s["tp"], s["fp"], s["fn"], s["precision"], s["recall"]] for c, s in sorted(res["by_code"].items())])
    md += ["", f"## Warning latency (live camera recordings, target ≤ {res['target_ms']:.0f} ms)", "",
           "`confirm→sound` = from the camera frame that confirmed the fault to the first audio sample "
           "leaving the driver (incl. DAC buffer). The confirm window itself is listed separately: it is "
           "a deliberate debounce, not processing delay.", ""]
    lat = res["latency"]
    if not lat["confirm_to_sound_ms"].get("n"):
        md.append(f"No camera recording with a warning yet. {TBD}")
    else:
        names = {"onset_to_confirm_ms": "onset→confirm (debounce window)",
                 "confirm_to_decided_ms": "confirm→decided (inference+filter+rules)",
                 "decided_to_request_ms": "decided→request", "request_to_write_ms": "request→first write",
                 "dac_ms": "write→DAC", "confirm_to_sound_ms": "**confirm→sound**",
                 "internal_total_ms": "onset→sound (total)"}
        md += table(["segment", "n", "p50 ms", "p95 ms", "max ms"],
                    [[names[k], v.get("n"), v.get("p50"), v.get("p95"), v.get("max")] for k, v in lat.items()])
        md += ["", f"Warnings within {res['target_ms']:.0f} ms: {res['within_target']}"]
    return md
