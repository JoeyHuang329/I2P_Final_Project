"""SessionRecorder（T2.5；附錄 B §10）：每次跑都自動產生一段可重播的錄檔。

session 目錄（格式規格：docs/en/recording_format.md）：
    meta.json      受試者/動作/視角/條件、完整 config 快照、感知能力、校準、RIR、統計
    tier1.npz      逐幀原始姿態（未濾波；重播時濾波會重新算）+ frame_idx + video_idx
    events.jsonl   FSM 相位/次數事件（W4 起加偵測器事件）
    video.mp4      原始影像（未翻轉、未疊圖）

相對附錄 B 範例的修正（docs/NEEDS_FROM_YOU_v2.md §3）：
1. 事件寫入改成 put_nowait；佇列滿時先暫存在記憶體、收尾時補寫——不阻塞主迴圈，也不丟事件。
   （範例的 self.q.put(("event", e)) 是阻塞呼叫，與它自己的設計原則矛盾。）
2. 影片掉幀時記錄 video_idx = -1，tier1.npz 的每一列都知道自己對應 video.mp4 的第幾幀。
   這一次就解決附錄 C §4.1 的「影片與 npz 錯開」與 §6.1 的「用浮點時間戳當 key」兩個問題：
   W8 的 Colab 端一律以 video_idx 對齊，不用浮點比較。
3. 影片 fps 用來源實際 fps，不寫死 30。
4. _pack（範例中未定義）在此實作；陣列形狀固定、缺值為 NaN，讀取端不用猜。
5. meta.json 開始時寫一次（status=recording），收尾時原子性覆寫（status=complete）。
   程式中途崩潰時，看 status 就知道這段錄檔不完整。
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import numpy as np

SCHEMA_VER = 1


def write_json_atomic(path: Path, obj: dict) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=_json_default),
                   encoding="utf-8")
    for left in range(20, -1, -1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:          # Windows：別的程式（防毒、索引、讀檔的人）正開著它，等一下就好
            if left == 0:
                raise
            time.sleep(0.025)


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    if isinstance(o, tuple | set | frozenset):
        return list(o)
    return str(o)


def session_dir_name(subject: str, exercise: str | None, view: str) -> str:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    return f"{stamp}_{uuid4().hex}_{subject}_{exercise or 'free'}_{view}"

class SessionRecorder:
    def __init__(self, out_dir: Path, meta: dict, fps: float, save_video: bool = True,
                 fourcc: str = "mp4v", queue_size: int = 256):
        self.dir = Path(out_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta = {"schema_ver": SCHEMA_VER, "status": "recording",
                     "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                     **meta}
        write_json_atomic(self.dir / "meta.json", self.meta)
        self.fps = float(fps) if fps and fps > 0 else 30.0
        self.save_video = save_video
        self.fourcc = fourcc
        self.q: queue.Queue = queue.Queue(maxsize=queue_size)
        self._rows: list[tuple] = []
        self._skeleton: str | None = None
        self._image_wh: tuple[int, int] | None = None
        self._n_joints = 0
        self._video_written = 0           # 已送進佇列（=將被寫入）的影格數 → 下一張的 video_idx
        self.video_dropped = 0
        self._overflow_events: list[dict] = []
        self.n_events = 0
        self._events_fh = (self.dir / "events.jsonl").open("w", encoding="utf-8")
        self._vw = None
        self._stop = threading.Event()
        self._closed = False
        self._t0 = time.perf_counter()
        self._w = threading.Thread(target=self._writer, name="recorder", daemon=True)
        self._w.start()

    # ─────────────── 背景寫入 ───────────────
    def _writer(self) -> None:
        import cv2

        while not self._stop.is_set() or not self.q.empty():
            try:
                kind, payload = self.q.get(timeout=0.1)
            except queue.Empty:
                continue
            if kind == "frame":
                if self._vw is None:
                    h, w = payload.shape[:2]
                    self._vw = cv2.VideoWriter(str(self.dir / "video.mp4"),
                                               cv2.VideoWriter_fourcc(*self.fourcc), self.fps,
                                               (w, h))
                self._vw.write(payload)
            elif kind == "event":
                self._events_fh.write(json.dumps(payload, ensure_ascii=False,
                                                 default=_json_default) + "\n")

    # ─────────────── 主迴圈呼叫（不可阻塞） ───────────────
    def add(self, raw, pose, events: list[dict] | None = None) -> None:
        if self._closed:
            return
        video_idx = -1
        if self.save_video and raw.bgr is not None:      # 手機鏡頭沒有影像 → video_idx 維持 -1
            try:
                self.q.put_nowait(("frame", raw.bgr))
                video_idx = self._video_written
                self._video_written += 1
            except queue.Full:
                self.video_dropped += 1          # ★ 錄製掉幀不能影響主迴圈
        if self._skeleton is None:
            self._skeleton, self._image_wh = pose.skeleton, tuple(pose.image_wh)
            self._n_joints = pose.n_joints
        k = self._n_joints
        kp3d = pose.kp3d if pose.kp3d is not None else np.full((k, 3), np.nan)
        kp2d = pose.kp2d
        if tuple(pose.image_wh) != self._image_wh:       # 手機中途轉向：npz 只存一個尺寸，換算成同樣的像素
            kp2d = pose.kp2d_px() / np.asarray(self._image_wh, dtype=np.float64)
        self._rows.append((pose.ts, raw.frame_idx, video_idx, bool(pose.ok), kp2d,
                           pose.vis, kp3d, pose.kp3d is not None, int(pose.n_persons),
                           pose.tracking_status))
        for e in events or ():
            self.log_event(e)

    def log_event(self, e: dict) -> None:
        self.n_events += 1
        try:
            self.q.put_nowait(("event", e))
        except queue.Full:
            self._overflow_events.append(e)       # 不丟：收尾時補寫

    # ─────────────── 收尾 ───────────────
    def _pack(self) -> dict[str, np.ndarray]:
        n, k = len(self._rows), self._n_joints
        if n == 0:
            return {"schema_ver": np.array(SCHEMA_VER), "n": np.array(0)}
        ts, fidx, vidx, ok, kp2d, vis, kp3d, has3d, npers, tracking = zip(*self._rows, strict=True)
        return {
            "schema_ver": np.array(SCHEMA_VER),
            "skeleton": np.array(self._skeleton),
            "image_wh": np.array(self._image_wh, dtype=np.int32),
            "ts": np.asarray(ts, dtype=np.float64),
            "frame_idx": np.asarray(fidx, dtype=np.int64),
            "video_idx": np.asarray(vidx, dtype=np.int64),
            "ok": np.asarray(ok, dtype=bool),
            "kp2d": np.stack(kp2d).astype(np.float32).reshape(n, k, 2),
            "vis": np.stack(vis).astype(np.float32).reshape(n, k),
            "kp3d": np.stack(kp3d).astype(np.float32).reshape(n, k, 3),
            "has_kp3d": np.asarray(has3d, dtype=bool),
            "n_persons": np.asarray(npers, dtype=np.int16),
            "tracking_status": np.asarray(tracking, dtype=str),
        }

    def finalize(self, extra_meta: dict | None = None) -> Path:
        if self._closed:
            return self.dir
        self._closed = True
        self._stop.set()
        self._w.join(timeout=30.0)
        for e in self._overflow_events:
            self._events_fh.write(json.dumps(e, ensure_ascii=False, default=_json_default) + "\n")
        self._events_fh.close()
        if self._vw is not None:
            self._vw.release()
        packed = self._pack()
        np.savez_compressed(self.dir / "tier1.npz", **packed)
        self.meta.update(extra_meta or {})
        self.meta["status"] = "complete"
        self.meta["stats"] = {
            "frames": len(self._rows),
            "frames_with_pose": int(sum(r[3] for r in self._rows)),
            "video_frames": self._video_written if self.save_video else 0,
            "video_dropped": self.video_dropped,
            "events": self.n_events,
            "events_overflow": len(self._overflow_events),
            "wall_s": round(time.perf_counter() - self._t0, 2),
            "video_fps_nominal": self.fps,
        }
        write_json_atomic(self.dir / "meta.json", self.meta)
        return self.dir

    def update_meta(self, **kw) -> None:
        """收尾後補寫欄位（例如結束時才問的 RIR）。"""
        self.meta.update(kw)
        write_json_atomic(self.dir / "meta.json", self.meta)
