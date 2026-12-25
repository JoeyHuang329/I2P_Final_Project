"""Counting accuracy: replayed (current code) and live (what was heard) vs. ground truth."""

from __future__ import annotations

from pathlib import Path

from coach.eval import gt as gtm
from coach.eval.common import OUT, TBD, card_thresholds, find_session, stats, table, write
from coach.eval.replay import live_summary, meta, replay


def live_attempted(summary: dict) -> int | None:
    """The web page leaves out the attempt cut off when the user left to end the set; replay still sees it."""
    n = summary.get("reps_attempted")
    return n if n is None else n + bool(summary.get("trailing"))


def evaluate(rows: list[gtm.GTRow], root: Path | None = None, figures: bool = True,
             out: Path = OUT, replayed: dict | None = None) -> dict:
    """replayed: {session: summary} cache shared with the other evaluators."""
    replayed = {} if replayed is None else replayed
    per = []
    for r in rows:
        if not r.has_counts:
            continue
        d = find_session(r.session, root)
        m = meta(d)
        if (m.get("session") or {}).get("exercise") == "plank":
            continue
        rp = replayed.get(r.session) or replay(d)
        replayed[r.session] = rp
        lv = live_summary(d)
        row = {"session": r.session, "card": r.card or rp.get("variation") or "", "condition": r.condition,
               "true_attempted": r.true_attempted, "true_valid": r.true_valid,
               "replay_attempted": rp.get("reps_attempted"), "replay_valid": rp.get("reps_valid"),
               "live_attempted": live_attempted(lv), "live_valid": lv.get("reps_valid")}
        row["err_valid"] = row["replay_valid"] - r.true_valid
        row["err_attempted"] = row["replay_attempted"] - r.true_attempted
        per.append(row)
        if figures:
            _figure(d, r, rp, out / "figs")
    agg = _aggregate(per)
    by_card = {}
    for c in sorted({p["card"] for p in per}):
        by_card[c] = _aggregate([p for p in per if p["card"] == c])
    res = {"n_sessions": len(per), "overall": agg, "by_card": by_card, "rows": per}
    write("counting", _markdown(res), res, out)
    return res


def _aggregate(per: list[dict]) -> dict:
    if not per:
        return {"n": 0}
    tv = sum(p["true_valid"] for p in per)
    return {"n": len(per),
            "exact_valid": round(sum(p["err_valid"] == 0 for p in per) / len(per), 3),
            "exact_attempted": round(sum(p["err_attempted"] == 0 for p in per) / len(per), 3),
            "mae_valid": round(sum(abs(p["err_valid"]) for p in per) / len(per), 3),
            "rep_error_rate": round(sum(abs(p["err_valid"]) for p in per) / max(tv, 1), 3),
            "live_exact_valid": round(sum(p["live_valid"] == p["true_valid"] for p in per) / len(per), 3),
            "replay_vs_live_same": round(sum(p["live_valid"] == p["replay_valid"] for p in per) / len(per), 3),
            "err_valid": stats([p["err_valid"] for p in per])}


def _markdown(res: dict) -> list[str]:
    o = res["overall"]
    md = ["# Counting accuracy", "",
          "Replay = current code on the recorded skeletons; live = what the user heard during the set.", ""]
    if not res["rows"]:
        return md + [f"No ground-truth rows with counts yet. {TBD}"]
    md += table(["metric", "value"], [
        ["sessions", o["n"]], ["exact valid count (replay)", o["exact_valid"]],
        ["exact attempted count (replay)", o["exact_attempted"]], ["MAE valid reps", o["mae_valid"]],
        ["rep error rate |Δvalid| / true valid", o["rep_error_rate"]],
        ["exact valid count (live)", o["live_exact_valid"]], ["replay == live", o["replay_vs_live_same"]]])
    md += ["", "## By card", ""]
    md += table(["card", "n", "exact valid", "MAE", "error rate"],
                [[c, a["n"], a["exact_valid"], a["mae_valid"], a["rep_error_rate"]]
                 for c, a in res["by_card"].items()])
    md += ["", "## Sessions", ""]
    md += table(["session", "card", "condition", "true A/V", "replay A/V", "live A/V", "Δvalid"],
                [[p["session"], p["card"], p["condition"], f"{p['true_attempted']}/{p['true_valid']}",
                  f"{p['replay_attempted']}/{p['replay_valid']}", f"{p['live_attempted']}/{p['live_valid']}",
                  p["err_valid"]] for p in res["rows"]])
    md += ["", "Per-rep figures: `figs/<session>_rom.png` (bottom angle per rep vs. the card's threshold)."]
    return md


def _figure(d: Path, r: gtm.GTRow, rp: dict, figs: Path) -> None:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return
    reps = rp.get("reps") or []
    if not reps:
        return
    th = card_thresholds(rp.get("variation"), rp.get("exercise"))
    figs.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(6.4, 3.2), dpi=110)
    x = [p["index"] for p in reps]
    y = [p["rom_min"] for p in reps]
    col = ["#2a7" if p["valid"] else "#d44" for p in reps]
    ax.bar(x, y, color=col)
    for p in reps:
        if p["reasons"]:
            ax.text(p["index"], p["rom_min"] + 2, ",".join(p["reasons"]), ha="center", fontsize=7, rotation=90)
    if th["bottom_enter"] is not None:
        ax.axhline(th["bottom_enter"], color="#333", ls="--", lw=1, label=f"bottom_enter {th['bottom_enter']:g}°")
    if th["rom_expect"]:
        ax.axhspan(*th["rom_expect"], color="#48c", alpha=0.12, label=f"K3 rom {th['rom_expect']}")
    ax.set_xlabel("rep")
    ax.set_ylabel(f"min {th['signal'] or 'signal'} (deg)")
    ax.set_title(f"{d.name}\ntrue {r.true_valid}/{r.true_attempted} · replay "
                 f"{rp.get('reps_valid')}/{rp.get('reps_attempted')}", fontsize=8)
    ax.legend(fontsize=7, loc="upper right")
    fig.tight_layout()
    fig.savefig(figs / f"{d.name}_rom.png")
    plt.close(fig)
