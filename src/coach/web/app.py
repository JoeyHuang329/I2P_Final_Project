"""FastAPI app 工廠。所有狀態都在 EngineService；這裡只有樣板與路由。"""

from __future__ import annotations

import math
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web import access
from coach.web.gate import LoginRequired, anyone_training, auth_of, expected_token, may_use, svc_for

WEB_DIR = Path(__file__).resolve().parent
# 不依賴 mimetypes：它在 Windows 上會讀登錄檔，別的軟體可能把 .js 改成 text/plain，
# 瀏覽器就會拒絕載入 ES module 與 WebAssembly
CONTENT_TYPES = {".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
                 ".wasm": "application/wasm"}


class CoachStaticFiles(StaticFiles):
    def file_response(self, full_path, *args, **kwargs):
        r = super().file_response(full_path, *args, **kwargs)
        p = Path(full_path)
        if p.suffix.lower() in CONTENT_TYPES:
            r.headers["content-type"] = CONTENT_TYPES[p.suffix.lower()]
        if "vendor" in p.parts:
            r.headers["cache-control"] = "public, max-age=86400"
        elif p.stem in ("cam", "explain", "voice"):
            r.headers["cache-control"] = "no-cache"       # Cloudflare 不要快取到舊版
        return r


@pass_context
def _level(ctx) -> dict:
    return svc_for(ctx["request"]).xp.level()


@pass_context
def _players(ctx) -> dict:
    request = ctx["request"]
    hub = request.app.state.hub
    if hub.cloud:                                         # 每個人只看得到自己
        p = hub.players.get(svc_for(request).player)
        row = {"id": p.id, "name": hub.players.name(p.id), "color": p.color, "google": bool(p.auth)}
        return {"now": row, "all": [row], "locked": False, "login": True, "signed_in": False}
    return hub.view() | {"login": auth_of(request.app) is not None, "signed_in": bool(hub.players.get(hub.host).auth) and may_use(request, hub.host)}


def create_app(service: EngineService) -> FastAPI:
    app = FastAPI(title="coach", docs_url=None, redoc_url=None)
    app.state.service = service
    app.state.phone_token = access.new_token()        # 每次啟動都不同
    app.state.hub = None                              # HUB1：多位玩家才有；runner 接好之後才建立
    app.state.rooms = None                            # RM1：房間
    app.state.auth = None                             # AU1：有設定 Google client ID 才有
    app.state.public_url = None                       # Tunnel 的網址（tools/tunnel.ps1 告訴我們）

    cloud = service.cfg.cloud.enabled
    if cloud:
        from coach.web.cloud import Guard
        guard = Guard(app)

    @app.middleware("http")
    async def reject_cross_site(request, call_next):
        # This also covers browser mode, not only the desktop wrapper.
        path, headers, given = request.url.path, request.headers, request.query_params.get("k")
        if not access.allowed(path, headers, expected_token(request, given), given,
                              service.cfg.features.phone_camera, service.cfg.features.rooms,
                              service.cfg.features.phone_voice, cloud):
            text = i18n.t("web.cam.bad_link") if path == "/cam" else "Forbidden"
            return PlainTextResponse(text, status_code=403)
        # 從聊天軟體或信件裡點開 /cam 連結也算 cross-site；它只是一個頁面，不會改任何狀態
        opening = request.method == "GET" and (path == "/cam" or access.JOIN.fullmatch(path) is not None or (cloud and path in ("/", "/login")))
        if headers.get("sec-fetch-site") == "cross-site" and not opening:
            return PlainTextResponse("Forbidden", status_code=403)
        if request.method not in ("GET", "HEAD", "OPTIONS") and headers.get("origin"):
            if not access.same_origin(headers, request.url.scheme):
                return PlainTextResponse("Forbidden", status_code=403)
        if cloud:
            return await guard(request, call_next)
        if app.state.hub is None:
            return await call_next(request)
        try:
            own = svc_for(request).own
        except LoginRequired:                             # 登入頁用目前這位玩家的語言
            own = app.state.hub.get(app.state.hub.host).service.own
        except HTTPException:                             # 手機頁的靜態檔：不屬於哪一位玩家，也沒有文字
            return await call_next(request)
        with i18n.using(own):
            return await call_next(request)

    templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    templates.env.globals.update(t=i18n.t, reason=i18n.reason, cue_text=i18n.cue_text, get_lang=i18n.get_lang,
                                 web=service.cfg.web, features=service.cfg.features, cloud=cloud,
                                 level=_level, players=_players)
    templates.env.filters.update(sin_=math.sin, cos_=math.cos, pct=lambda x: f"{100 * x:.0f}%")
    app.state.templates = templates
    app.mount("/static", CoachStaticFiles(directory=str(WEB_DIR / "static")), name="static")
    from coach.web import remote_routes, routes, sse

    app.include_router(routes.router)
    app.include_router(sse.router)
    app.include_router(remote_routes.router)
    from coach.web.coach_analysis import router as analysis_router
    app.include_router(analysis_router)
    from coach.web.insights_routes import router as insights_router
    app.include_router(insights_router)
    from coach.web.ai_setup import router as ai_setup_router
    app.include_router(ai_setup_router)
    from coach.web.workout_plan import router as planner_router
    app.include_router(planner_router)
    from coach.web.plans import router as plans_router
    app.include_router(plans_router)
    from coach.web.phone_link import router as phone_router
    app.include_router(phone_router)
    from coach.web.review_routes import Reviews
    from coach.web.review_routes import router as review_router
    app.state.reviews = Reviews(service.data_dir, lambda: anyone_training(app))
    app.include_router(review_router)
    from coach.web.hub import EngineHub
    from coach.web.hub import router as player_router
    app.include_router(player_router)
    from coach.web import auth
    app.include_router(auth.router)
    from coach.web.cloud import router as cloud_router
    app.include_router(cloud_router)
    app.add_exception_handler(LoginRequired, auth.login_required)
    from coach.web.goal_chat_routes import router as chat_router
    app.include_router(chat_router)
    from coach.web.rooms import Rooms, join_router
    from coach.web.rooms import router as rooms_router
    app.include_router(rooms_router)
    app.include_router(join_router)
    from coach.web.plan_runner import PlanRunner
    from coach.web.plans import dose_for

    def runner_of(svc: EngineService) -> PlanRunner | None:
        svc.default_dose = dose_for(svc, routes.catalog)
        return PlanRunner(svc, routes.catalog) if svc.cfg.features.plan_runner else None

    if service.cfg.features.players:
        app.state.hub = EngineHub(service, app.state.phone_token, runner_of)
        app.state.runner = app.state.hub.get(app.state.hub.first).runner
        google = auth.client_id(service.cfg) if service.cfg.features.google_login else ""
        if google or cloud:                               # 雲端一定要有登入狀態，沒有 client ID 時只有訪客
            app.state.auth = auth.Auth(service.data_dir / "auth", google, service.cfg.auth.session_days)
        if cloud:
            app.state.hub.keep_clean()
        if service.cfg.features.rooms:
            app.state.rooms = Rooms(app.state.hub, routes.catalog)
    else:
        app.state.runner = runner_of(service)
    return app
