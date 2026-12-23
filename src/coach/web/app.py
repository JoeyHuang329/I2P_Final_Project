"""FastAPI app 工廠。所有狀態都在 EngineService；這裡只有樣板與路由。"""

from __future__ import annotations

import math
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from coach import i18n
from coach.app.engine_service import EngineService

WEB_DIR = Path(__file__).resolve().parent


def create_app(service: EngineService) -> FastAPI:
    app = FastAPI(title="coach", docs_url=None, redoc_url=None)
    app.state.service = service

    @app.middleware("http")
    async def reject_cross_site(request, call_next):
        # This also covers browser mode, not only the desktop wrapper.
        if request.headers.get("sec-fetch-site") == "cross-site":
            return PlainTextResponse("Forbidden", status_code=403)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD", "OPTIONS") and origin:
            if origin != f"{request.url.scheme}://{request.url.netloc}":
                return PlainTextResponse("Forbidden", status_code=403)
        return await call_next(request)

    templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    templates.env.globals.update(t=i18n.t, cue_text=i18n.cue_text, get_lang=i18n.get_lang,
                                 web=service.cfg.web)
    templates.env.filters.update(sin_=math.sin, cos_=math.cos, pct=lambda x: f"{100 * x:.0f}%")
    app.state.templates = templates
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")
    from coach.web import routes, sse

    app.include_router(routes.router)
    app.include_router(sse.router)
    from coach.web.coach_analysis import router as analysis_router
    app.include_router(analysis_router)
    from coach.web.insights_routes import router as insights_router
    app.include_router(insights_router)
    from coach.web.ai_setup import router as ai_setup_router
    app.include_router(ai_setup_router)
    from coach.web.workout_plan import router as planner_router
    app.include_router(planner_router)
    return app
