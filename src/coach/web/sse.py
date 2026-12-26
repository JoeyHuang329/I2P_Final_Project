"""串流端點：/events（SSE）與 /stream.mjpg（預覽影格）。

兩者都只讀 EngineService 已經準備好的東西，不做任何運算；用戶端斷線就結束。
max_s／max_frames 參數給測試用（真實瀏覽器不帶）。
"""

from __future__ import annotations

import asyncio
import json
import queue
import time

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from coach.web.gate import still, svc_for

router = APIRouter()
KEEPALIVE_S = 10.0
_PLACEHOLDER: bytes | None = None


def _placeholder() -> bytes:
    global _PLACEHOLDER
    if _PLACEHOLDER is None:
        import cv2
        import numpy as np

        img = np.full((360, 640, 3), 48, np.uint8)
        _PLACEHOLDER = cv2.imencode(".jpg", img)[1].tobytes()
    return _PLACEHOLDER


@router.get("/events")
async def events(request: Request, max_s: float | None = None):
    svc = svc_for(request)
    q = svc.subscribe()

    async def gen():
        t0 = last = checked = time.monotonic()
        try:
            while True:
                if time.monotonic() - checked > 1:
                    checked = time.monotonic()
                    if not still(request, svc):
                        break
                sent = False
                while True:
                    try:
                        ev = q.get_nowait()
                    except queue.Empty:
                        break
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
                    sent = True
                now = time.monotonic()
                if not sent and now - last > KEEPALIVE_S:
                    yield ": ping\n\n"
                    last = now
                if sent:
                    last = now
                if max_s is not None and now - t0 > max_s:
                    break
                if await request.is_disconnected():
                    break
                await asyncio.sleep(0.05)
        finally:
            svc.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/stream.mjpg")
async def stream(request: Request, max_frames: int | None = None):
    svc = svc_for(request)
    return mjpeg(request, svc, lambda: still(request, svc), max_frames)


def mjpeg(request: Request, svc, alive, max_frames: int | None = None) -> StreamingResponse:
    """svc 現在的預覽影格；alive() 變成 False 就結束。"""
    period = 1.0 / svc.cfg.web.mjpeg_fps

    async def gen():
        svc.watch(1)                                 # lazy_preview：有人在看才畫
        try:
            async for part in frames():
                yield part
        finally:
            svc.watch(-1)

    async def frames():
        last_seq, n, last_sent, checked = -1, 0, 0.0, time.monotonic()
        while True:
            if time.monotonic() - checked > 1:
                checked = time.monotonic()
                if not alive():
                    break
            seq, jpg = svc.latest_jpeg()
            now = time.monotonic()
            if jpg is not None and seq != last_seq:
                last_seq = seq
            elif now - last_sent > 1.0:
                jpg = jpg or _placeholder()          # 沒有新影格時每秒重送一次，避免瀏覽器逾時
            else:
                jpg = None
            if jpg is not None:
                last_sent = now
                n += 1
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(jpg)).encode() + b"\r\n\r\n" + jpg + b"\r\n")
                if max_frames is not None and n >= max_frames:
                    break
            if await request.is_disconnected():
                break
            await asyncio.sleep(period)

    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-cache"})
