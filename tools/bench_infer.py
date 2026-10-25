"""量 Tier-1 推論耗時：num_poses 1 vs 2、lite / full / heavy（取代 runbook_w2 那個「按 p 抄數字」的作業）。

    uv run python tools/bench_infer.py --session "$env:COACH_DATA_DIR\\sessions\\<有 video.mp4 的錄檔>"
    uv run python tools/bench_infer.py --video D:\\proj\\data\\clips\\squat.mp4 --frames 300
    uv run python tools/bench_infer.py --session <目錄> --models lite full heavy --num-poses 1 2
    → docs/devlog/w3_bench/infer_<時間>.json / .md

同一段影片、同一台機器、背景沒有其他程式時，逐一跑每個組合（前 30 幀暖機不計），
報 mean / p50 / p95（ms）。用錄好的影片而不是即時鏡頭：輸入完全相同，比較才公平。

判斷（runbook_w3 T3.0）：num_poses=2 的 p95 比 1 多 > 8 ms → 維持 1（預設）；
背景確實會有人（例如 Demo 現場）時再改 2，並把這份結果寫進 devlog。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

from coach.core.config import load_config
from coach.core.paths import REPO_ROOT
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.plugins import load_all

OUT = REPO_ROOT / "docs" / "devlog" / "w3_bench"


def frames_of(video: Path, n: int):
    load_all()
    cfg = load_config(profile="headless_eval", cli=[f"source.video.path={video}"])
    src = FRAME_SOURCES.build(cfg.source)
    out = []
    for raw in src:
        out.append(raw)
        if len(out) >= n:
            break
    src.close()
    return out


def bench(frames, backend_name: str, model: str, num_poses: int, warmup: int = 30) -> dict:
    cfg = load_config(cli=[f"perception.tier1.backend={backend_name}",
                           f"perception.tier1.model={model}",
                           f"perception.tier1.num_poses={num_poses}"])
    be = POSE_BACKENDS.build(cfg.perception.tier1, models_dir=cfg.paths.models_dir)
    ms, ok = [], 0
    try:
        for i, raw in enumerate(frames):
            t0 = time.perf_counter()
            p = be.infer(raw)
            dt = (time.perf_counter() - t0) * 1000
            if i >= warmup:
                ms.append(dt)
                ok += int(p.ok)
    finally:
        be.close()
    a = np.asarray(ms) if ms else np.zeros(1)
    return {"backend": backend_name, "model": model, "num_poses": num_poses, "frames": len(ms),
            "pose_ok": ok, "mean": round(float(a.mean()), 2), "p50": round(float(np.percentile(a, 50)), 2),
            "p95": round(float(np.percentile(a, 95)), 2)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--session", type=Path, help="session dir containing video.mp4")
    src.add_argument("--video", type=Path)
    ap.add_argument("--frames", type=int, default=330)
    ap.add_argument("--models", nargs="+", default=["full"])
    ap.add_argument("--num-poses", nargs="+", type=int, default=[1, 2])
    ap.add_argument("--backend", default="mediapipe")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args(argv)
    video = a.video or (a.session / "video.mp4")
    if not video.exists():
        print(f"video not found: {video} (record with recording.save_video: true)")
        return 1
    frames = frames_of(video, a.frames)
    print(f"[bench] {len(frames)} frames from {video}")
    rows = []
    for m in a.models:
        for k in a.num_poses:
            r = bench(frames, a.backend, m, k)
            rows.append(r)
            print(f"  {m:6s} num_poses={k}: mean {r['mean']:6.2f}  p50 {r['p50']:6.2f}  p95 {r['p95']:6.2f} ms"
                  f"  (pose ok {r['pose_ok']}/{r['frames']})")
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    (a.out / f"infer_{stamp}.json").write_text(json.dumps({"video": str(video), "rows": rows}, indent=2),
                                               encoding="utf-8")
    lines = ["| model | num_poses | mean | p50 | p95 (ms) |", "|---|---|---|---|---|"]
    lines += [f"| {r['model']} | {r['num_poses']} | {r['mean']} | {r['p50']} | {r['p95']} |" for r in rows]
    by = {(r["model"], r["num_poses"]): r for r in rows}
    for m in a.models:
        if (m, 1) in by and (m, 2) in by:
            d = by[(m, 2)]["p95"] - by[(m, 1)]["p95"]
            lines.append(f"\n{m}: num_poses 2 − 1 = {d:+.1f} ms p95 → "
                         f"{'keep 1 (> 8 ms)' if d > 8 else 'either is fine (≤ 8 ms)'}")
    (a.out / f"infer_{stamp}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
