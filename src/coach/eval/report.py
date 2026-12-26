"""docs/mvp/MVP_REPORT.md: one English page per mentor promise, filled from the evaluators.

Everything that needs a real person in front of the camera shows ⟨TBD⟩ until ground_truth.csv
and the recordings exist. Re-run after every recording batch: the report is regenerated, never edited
by hand (hand-written discussion goes into docs/report/, which links here).
"""

from __future__ import annotations

import datetime as dt
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from coach import i18n
from coach.core.paths import REPO_ROOT
from coach.eval import counting, prescription, safety
from coach.eval import gt as gtm
from coach.eval.common import OUT, TBD, data_dir, find_session, stats, table

REPORT = REPO_ROOT / "docs" / "mvp" / "MVP_REPORT.md"


def junit_summary(path: Path | None) -> dict:
    if path is None or not Path(path).exists():
        return {}
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    tot = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")}
    tot["time_s"] = round(sum(float(s.get("time", 0)) for s in suites), 1)
    return tot


def git_rev() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                              text=True, timeout=5).stdout.strip() or "?"
    except (OSError, subprocess.SubprocessError):
        return "?"


def bilingual() -> dict:
    from coach.audio.bank import cache_dir, verify
    from coach.core.config import load_config

    cfg = load_config()
    out = {}
    ids = {lang: set(i18n.cues(lang)) for lang in ("zh_TW", "en")}
    out["cue_ids"] = {k: len(v) for k, v in ids.items()}
    out["parity_missing"] = sorted(ids["zh_TW"] ^ ids["en"])
    for lang in ("zh_TW", "en"):
        d = cache_dir(data_dir(), cfg.audio, lang)
        if not (d / "manifest.json").exists():          # not synthesized on this machine
            out[lang] = {k: None for k in ("ok", "missing", "stale", "corrupt", "too_long", "engine")}
            continue
        rep = verify(d, lang)
        out[lang] = {"ok": len(rep.ok), "missing": len(rep.missing), "stale": len(rep.stale),
                     "corrupt": len(rep.corrupt), "too_long": len(rep.too_long), "engine": rep.engine}
    return out


def live_audio(rows: list[gtm.GTRow], root: Path | None) -> dict:
    per, langs = [], {}
    for r in rows:
        try:
            m = json.loads((find_session(r.session, root) / "meta.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        a = (m.get("summary") or {}).get("audio") or {}
        langs[m.get("lang", "?")] = langs.get(m.get("lang", "?"), 0) + 1
        if (m.get("source") or {}).get("name", "").startswith("camera") and a.get("p50_ms"):
            per.append(a)
    def col(k):
        return stats([a["p50_ms"].get(k) for a in per])
    dropped = sum(sum(v for o, v in a.get("by_outcome", {}).items() if o not in ("played", "null")) for a in per)
    return {"sessions": len(per), "langs": langs, "dropped": dropped,
            "cues": sum(a.get("cues", 0) for a in per),
            "request_to_first_write": col("request_to_first_write"), "dac_delay": col("dac_delay")}


def build(gt_path: Path, root: Path | None = None, junit: Path | None = None, out: Path = OUT,
          report: Path = REPORT, figures: bool = True) -> Path:
    rows = gtm.load(gt_path)
    cache: dict = {}
    c = counting.evaluate(rows, root, figures=figures, out=out, replayed=cache)
    p = prescription.evaluate(rows, root, out=out, replayed=cache)
    s = safety.evaluate(rows, root, out=out, replayed=cache)
    b = bilingual()
    a = live_audio(rows, root)
    j = junit_summary(junit)
    md = _markdown(rows, c, p, s, b, a, j, gt_path)
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text("\n".join(md) + "\n", encoding="utf-8")
    return report


def _v(x, fmt="{}"):
    return TBD if x is None else fmt.format(x)


def _markdown(rows, c, p, s, b, a, j, gt_path) -> list[str]:
    o = c["overall"]
    lat = s["latency"]["confirm_to_sound_ms"]
    md = ["# MVP evaluation report (generated)", "",
          f"Generated {dt.datetime.now():%Y-%m-%d %H:%M} from commit `{git_rev()}` by `tools/eval.py report`. "
          "Do not edit by hand: re-run after each recording batch.", "",
          f"Ground truth: `{gt_path.name}` — {len(rows)} recordings listed, "
          f"{sum(r.has_counts for r in rows)} with rep counts, "
          f"{sum(bool(r.faults) for r in rows)} with fault labels, {sum(bool(r.knobs) for r in rows)} with knob truth.", "",
          "## Summary against the mentor promises", ""]
    md += table(["promise", "measure", "target", "result"], [
        ["Safety warning", "confirm→sound p95 (ms)", "≤ 200", _v(lat.get("p95"))],
        ["Safety warning", "warnings within 200 ms", "≥ 0.95", _v(s["within_target"])],
        ["Safety warning", "per-rep recall (PU_SAG / SQ_VALGUS)", "≥ 0.8",
         " / ".join(_v((s["by_code"].get(k) or {}).get("recall")) for k in ("PU_SAG", "SQ_VALGUS"))],
        ["Bilingual voice", "cue texts zh_TW / en", "equal sets",
         f"{b['cue_ids']['zh_TW']} / {b['cue_ids']['en']}" + (" ✓" if not b["parity_missing"] else " ✗")],
        ["Bilingual voice", "synthesized WAVs ok zh_TW / en", "all", f"{_v(b['zh_TW']['ok'])} / {_v(b['en']['ok'])}"],
        ["Bilingual voice", "listener intelligibility (5-pt)", "≥ 4", TBD],
        ["Counting", "exact valid count per set", "≥ 0.8", _v(o.get("exact_valid"))],
        ["Counting", "rep error rate", "≤ 0.1", _v(o.get("rep_error_rate"))],
        ["Prescription", "prescription confirmed", "≥ 0.9", _v(p["ready_rate"])],
        ["Prescription", "time to confirm p50 (s)", "≤ 5", _v(p["ready_t"].get("p50"))],
        ["Prescription", "incline within ±5°", "≥ 0.8", _v((p["by_knob"].get("incline") or {}).get("within_tol"))],
        ["Prescription", "width within ±0.15", "≥ 0.8", _v((p["by_knob"].get("width") or {}).get("within_tol"))],
    ])
    md += ["", "Targets were fixed before any real data was collected (decision I-5, docs/devlog/v1_pack_c.md); do not move them after seeing results.", ""]
    md += ["## 1. Safety warnings", "", "See [eval/safety.md](eval/safety.md).", ""]
    md += table(["code", "TP", "FP", "FN", "precision", "recall"],
                [[k, v["tp"], v["fp"], v["fn"], v["precision"], v["recall"]] for k, v in sorted(s["by_code"].items())]
                or [[TBD, "", "", "", "", ""]])
    md += ["", f"confirm→sound: n={lat.get('n', 0)}, p50={_v(lat.get('p50'))} ms, p95={_v(lat.get('p95'))} ms, "
           f"max={_v(lat.get('max'))} ms. High-speed camera end-to-end (tools/latency_hs.py): {TBD} ms.", ""]
    md += ["## 2. Bilingual voice", ""]
    md += table(["", "zh_TW", "en"], [
        ["cue texts", b["cue_ids"]["zh_TW"], b["cue_ids"]["en"]],
        *[[k, _v(b["zh_TW"][k]), _v(b["en"][k])] for k in ("ok", "missing", "stale", "corrupt", "too_long")],
        ["TTS engine", b["zh_TW"]["engine"] or TBD, b["en"]["engine"] or TBD]])
    md += ["", f"Live sets by language: {a['langs'] or TBD}. Cues in camera sets: {a['cues']}, "
           f"dropped: {a['dropped']}. request→first write p50 across sets: "
           f"{_v(a['request_to_first_write'].get('p50'))} ms; DAC p50: {_v(a['dac_delay'].get('p50'))} ms.", "",
           f"Listener check (2 listeners × 20 random cues, 5-point intelligibility): zh_TW {TBD}, en {TBD}.", ""]
    md += ["## 3. Counting", "", "See [eval/counting.md](eval/counting.md) and `eval/figs/`.", ""]
    md += table(["card", "sets", "exact valid", "MAE", "error rate"],
                [[k, v["n"], v["exact_valid"], v["mae_valid"], v["rep_error_rate"]] for k, v in c["by_card"].items()]
                or [[TBD, "", "", "", ""]])
    md += ["", "## 4. Prescription loop (4 knobs)", "", "See [eval/prescription.md](eval/prescription.md).", ""]
    md += table(["knob", "n", "mean |error|", "bias", "within tolerance"],
                [[k, v["n"], v["mean_abs_error"], v["bias"], v["within_tol"]] for k, v in p["by_knob"].items()]
                or [[TBD, "", "", "", ""]])
    md += ["", "K3 (ROM) and K4 (tempo) are checked per rep; their compliance is in the counting sessions' "
           f"prescription summaries (mean {_v(p['compliance'].get('mean'))}).", ""]
    md += ["## 5. Software quality", ""]
    if j:
        md += [f"pytest: {j['tests']} tests, {j['failures']} failures, {j['errors']} errors, "
               f"{j['skipped']} skipped ({j['time_s']} s). CI: windows-latest + ubuntu-latest.", ""]
    else:
        md += [f"pytest: {TBD} (run `tools/eval.py report --junit build/junit.xml`).", ""]
    md += ["## 6. Threats to validity", "",
           "* One subject (171 cm), one room, one laptop camera; results do not generalise to other bodies yet.",
           "* Ground truth is labelled by the same person who performed the reps.",
           "* Replay uses the recorded skeletons, so it measures the engine, not MediaPipe on new video.",
           f"* Additional notes: {TBD}", ""]
    return md
