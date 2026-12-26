"""讀回錄檔（W5 ReplayBackend 的前身；W8 Colab 端也照這個格式讀）。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from coach.perception.types import PoseFrame
from coach.recording.recorder import SCHEMA_VER


@dataclass
class Session:
    dir: Path
    meta: dict
    tier1: dict[str, np.ndarray]
    events: list[dict]

    @property
    def n(self) -> int:
        return int(len(self.tier1.get("ts", ())))

    def pose_frames(self):
        t = self.tier1
        if not self.n:
            return
        wh = tuple(int(x) for x in t["image_wh"])
        sk = str(t["skeleton"])
        for i in range(self.n):
            ok = bool(t["ok"][i])
            yield PoseFrame(ts=float(t["ts"][i]), kp2d=t["kp2d"][i].astype(np.float64),
                            vis=t["vis"][i].astype(np.float64), skeleton=sk, ok=ok,
                            image_wh=wh,
                            kp3d=t["kp3d"][i].astype(np.float64) if t["has_kp3d"][i] else None,
                            frame_idx=int(t["frame_idx"][i]), backend="replay",
                            n_persons=int(t["n_persons"][i]),
                            tracking_status=str(t["tracking_status"][i]) if "tracking_status" in t else "")

    def rep_events(self) -> list[dict]:
        return [e["rep"] for e in self.events if e.get("kind") == "rep"]


def load_session(d: Path) -> Session:
    d = Path(d)
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    if meta.get("schema_ver") != SCHEMA_VER:
        raise ValueError(f"{d}: schema_ver {meta.get('schema_ver')} != {SCHEMA_VER}")
    with np.load(d / "tier1.npz", allow_pickle=False) as z:
        tier1 = {k: z[k] for k in z.files}
    events = []
    ev = d / "events.jsonl"
    if ev.exists():
        events = [json.loads(line) for line in ev.read_text(encoding="utf-8").splitlines() if line]
    return Session(d, meta, tier1, events)
