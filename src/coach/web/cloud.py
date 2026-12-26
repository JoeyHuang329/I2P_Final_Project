"""雲端模式（v4 DP1；docs/v4/E15 §4）：公開網址上的額外限制。

誰可以開哪一頁在 access.py，這個請求是哪一位玩家在 gate.py；這裡只有次數與大小的限制、
語言、安全標頭、給平台檢查的 /api/alive，以及「用這台裝置的鏡頭」。
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from coach import i18n
from coach.web import access
from coach.web.auth import login_required
from coach.web.gate import LoginRequired, me, svc_for, token_for

router = APIRouter()
MAX_BODY = 200_000                       # 最大的表單是 ID token 與一週計畫，都只有幾 KB
LOGINS = {"/auth/google", "/auth/guest"}
STARTS = {"/api/start", "/api/plan/start", "/api/plan/resume", "/api/chat/start", "/api/chat/say", "/api/workout-plan"}


class Limit:
    """同一個來源在一段時間內最多幾次。"""

    def __init__(self, most: int, clock=time.monotonic, within_s: float = 60):
        self.most, self.clock, self.within_s = most, clock, within_s
        self._lock = threading.Lock()
        self._seen: OrderedDict[str, list[float]] = OrderedDict()

    def ok(self, who: str) -> bool:
        with self._lock:
            now = self.clock()
            times = [t for t in self._seen.pop(who, []) if now - t < self.within_s]
            allowed = len(times) < self.most
            self._seen[who] = [*times, now] if allowed else times
            while len(self._seen) > 5000:
                self._seen.popitem(last=False)
            return allowed


def who(request: Request) -> str:
    """連線來源。平台會把真正的位址加在 X-Forwarded-For 的**最後面**；前面的可能是使用者自己寫的。"""
    return request.headers.get("x-forwarded-for", "").split(",")[-1].strip() or (request.client.host if request.client else "?")


def lang_of(request: Request) -> str:
    """還沒登入的人：網址指定的語言，不然看瀏覽器。"""
    asked = request.query_params.get("lang")
    if asked in i18n.LANGS:
        return asked
    return "zh_TW" if request.headers.get("accept-language", "zh").lower().startswith("zh") else "en"


def no_sign_in_needed(path: str) -> bool:
    """這幾個以外的路徑，沒登入就不會走到路由。/cam 與 /ws/cam 看的是通行碼（access.allowed）。"""
    return path in {"/login", "/auth/google", "/auth/guest", "/api/alive"} | access.TOKEN_PATHS or path.startswith(("/static/", "/models/", "/voice/"))


class Guard:
    def __init__(self, app):
        cfg = app.state.service.cfg.cloud
        self.limits = [(LOGINS, Limit(cfg.logins_per_minute)), (STARTS, Limit(cfg.starts_per_minute)),
                       ({"/auth/guest"}, Limit(cfg.guests_per_day, within_s=86400))]

    async def __call__(self, request: Request, call_next):
        path = request.url.path
        try:
            own = svc_for(request).own if path in access.TOKEN_PATHS or me(request) is not None else lang_of(request)
        except HTTPException:
            own = lang_of(request)
        with i18n.using(own):
            r = self.refuse(request)
            if r is None:
                r = await call_next(request) if no_sign_in_needed(path) or me(request) is not None else login_required(request, LoginRequired())
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("X-Frame-Options", "DENY")
        r.headers.setdefault("Referrer-Policy", "same-origin")
        if "cache-control" not in r.headers and not request.url.path.startswith("/static/"):
            r.headers["Cache-Control"] = "no-store"
        return r

    def refuse(self, request: Request):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        size = request.headers.get("content-length", "")
        if not size.isdigit() or int(size) > MAX_BODY:
            return PlainTextResponse("too large", status_code=413)
        for paths, limit in self.limits:
            if request.url.path in paths and not limit.ok(who(request)):
                return PlainTextResponse(i18n.t("cloud.slow"), status_code=429)
        return None


def _cloud(request: Request) -> None:
    if not request.app.state.service.cfg.cloud.enabled:
        raise HTTPException(404)


@router.get("/api/alive")
def alive(request: Request):
    """給平台檢查。不用 /healthz：Cloud Run 建議避開 z 結尾的路徑。"""
    _cloud(request)
    return JSONResponse({"ok": True})


@router.get("/my-camera")
def my_camera(request: Request):
    """用這台裝置的鏡頭：帶著自己的通行碼打開 /cam。"""
    _cloud(request)
    return RedirectResponse(f"/cam?k={token_for(request)}&lang={i18n.get_lang()}", status_code=303, headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
