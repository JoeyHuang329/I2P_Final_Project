"""手機鏡頭（v4 W1；docs/v4/E01）：/cam 頁、/ws/cam、模型檔。

/ws/cam 是雙向的：手機往上送骨架，計數／相位／提示從同一條連線送回去。
不用 SSE 回傳，因為 Cloudflare Quick Tunnel 不支援 SSE。

手機 → 筆電  {"t":"hello","w":1280,"h":720}
             {"t":"lm","ts":<ms>,"k":[[x,y,v]×33]|null,"w3":[[x,y,z]×33]|null,"luma":118|null}
             {"t":"ping","c0":<ms>}
筆電 → 手機  {"t":"pong","c0":<ms>}
             {"t":"ev","e":{…}}      與 /events 相同的事件，去掉本機路徑與錯誤細節
"""

from __future__ import annotations

import asyncio
import json
import logging
import queue

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse

from coach import i18n
from coach.core.paths import resolve_dir
from coach.source.remote import parse_landmarks, parse_size
from coach.web import access
from coach.web.gate import expected_token, svc_for

log = logging.getLogger("coach.phone")
router = APIRouter()
MAX_MESSAGE = 16_384            # 一則 lm 約 2–3 KB
CLOSE_REPLACED = 4409           # 另一支手機接手；手機端看到這個碼就不再自動重連
EVENT_TYPES = {"tick", "rep", "cue", "phase", "detection", "status", "camera", "done", "error", "lang", "plan"}
PRIVATE_KEYS = {"recording_dir", "detail", "session_id"}


def _enabled(app) -> bool:
    return app.state.service.cfg.features.phone_camera


def phone_event(ev: dict) -> dict | None:
    if ev.get("type") not in EVENT_TYPES:
        return None
    return {k: v for k, v in ev.items() if k not in PRIVATE_KEYS}


@router.get("/cam", response_class=HTMLResponse)
def cam(request: Request, k: str = "", lang: str | None = None):
    if not _enabled(request.app):
        raise HTTPException(404)
    lang = lang if lang in i18n.LANGS else i18n.get_lang()
    svc = svc_for(request)
    r = request.app.state.templates.TemplateResponse(request, "cam.html", {
        "lang": lang, "other": "en" if lang == "zh_TW" else "zh_TW", "token": k,
        "rc": svc.cfg.source.remote, "pc": svc.cfg.perception.tier1})
    # MediaPipe 的 JS 會把使用統計傳給 Google；手機頁只准連回這台筆電，沒有網路時也不會卡
    host = request.headers["host"]
    r.headers["Content-Security-Policy"] = f"connect-src 'self' ws://{host} wss://{host}"
    r.headers["Referrer-Policy"] = "no-referrer"          # 網址裡有 token
    r.headers["Cache-Control"] = "no-store"
    return r


@router.get("/models/{name}")
def model(request: Request, name: str):
    if not _enabled(request.app) or name not in access.POSE_MODELS:
        raise HTTPException(404)
    path = resolve_dir(request.app.state.service.cfg.paths.models_dir, "COACH_MODELS_DIR") / name
    if not path.is_file():
        raise HTTPException(404, "model file missing; run: uv run python tools/fetch_models.py")
    return FileResponse(path, media_type="application/octet-stream",
                        headers={"Cache-Control": "public, max-age=86400"})


@router.websocket("/ws/cam")
async def ws_cam(ws: WebSocket):
    # http middleware 管不到 WebSocket，這裡要自己檢查 Host、token 與 Origin
    ok = (_enabled(ws.app)
          and access.allowed("/ws/cam", ws.headers, expected_token(ws, ws.query_params.get("k")),
                             ws.query_params.get("k"), True)
          and access.same_origin(ws.headers, ws.url.scheme))
    if not ok:
        await ws.close(1008)
        return
    await ws.accept()
    svc = svc_for(ws)
    channel, conn = svc.remote, svc.remote.new_connection()
    events = svc.subscribe()
    lock = asyncio.Lock()

    async def send(obj: dict) -> None:
        async with lock:
            await ws.send_text(json.dumps(obj, ensure_ascii=False, default=str))

    async def forward() -> None:
        claimed = False
        while True:
            claimed = claimed or channel.owns(conn)
            if claimed and not channel.owns(conn):
                async with lock:
                    await ws.close(CLOSE_REPLACED)
                return
            try:
                ev = phone_event(events.get_nowait())
            except queue.Empty:
                await asyncio.sleep(0.05)
                continue
            if ev is not None:
                await send({"t": "ev", "e": ev})

    sender = asyncio.create_task(forward())
    bad = 0
    try:
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                break
            try:
                await _handle(m.get("text"), channel, conn, send)
            except (ValueError, TypeError, RecursionError) as e:
                bad += 1
                if bad == 1:
                    log.warning("ignored a malformed phone message: %s", e)
    except (WebSocketDisconnect, RuntimeError):             # RuntimeError：對方已關、還在送
        pass
    finally:
        svc.unsubscribe(events)
        sender.cancel()
        await asyncio.gather(sender, return_exceptions=True)


async def _handle(text: str | None, channel, conn: int, send) -> None:
    if text is None or len(text) > MAX_MESSAGE:
        raise ValueError("not a short text message")
    msg = json.loads(text)
    if not isinstance(msg, dict):
        raise ValueError("not an object")
    kind = msg.get("t")
    if kind == "lm":
        channel.push(conn, parse_landmarks(msg))
    elif kind == "hello":
        channel.hello(conn, parse_size(msg))
    elif kind == "ping":
        c0 = msg.get("c0")
        if isinstance(c0, bool) or not isinstance(c0, int | float):
            raise ValueError("bad c0")
        await send({"t": "pong", "c0": c0})
    else:
        raise ValueError("unknown message type")
