"""頁面與 API（02 §4.4）。"""

from __future__ import annotations

import json
import time
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from coach import i18n
from coach.app.engine_service import EngineBusy
from coach.web.coach_analysis import start_without_analysis

router = APIRouter()
EXERCISES = ("pushup", "squat", "plank", "burpee", "leg_raise", "jack")
CAMERA_HEIGHT = {"pushup": "web.camera.h.low", "plank": "web.camera.h.low",
                 "squat": "web.camera.h.waist", "burpee": "web.camera.h.waist",
                 "leg_raise": "web.camera.h.low", "jack": "web.camera.h.waist"}
CAMERA_ANGLE = {"lateral": 90, "oblique": 45, "oblique_lateral": 60, "frontal": 0}


@lru_cache(maxsize=1)
def _catalog_cached(stamp: float):
    from coach.kb import load_catalog_with_knowledge
    return load_catalog_with_knowledge()


def catalog():
    """catalog／知識包改了就重讀（看檔案時間），不用重開伺服器。"""
    from coach.core.paths import REPO_ROOT
    files = [*(REPO_ROOT / "catalog").glob("*.yaml"), *(REPO_ROOT / "knowledge" / "packs").glob("*.yaml")]
    return _catalog_cached(max(f.stat().st_mtime for f in files))


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    svc = request.app.state.service
    return request.app.state.templates.TemplateResponse(
        request, name, {"running": svc.running, "status": svc.status(), **ctx})


def _card(spec) -> dict:
    n = spec.names or {}
    return {"spec": spec, "name": n.get(i18n.get_lang()) or n.get("en") or spec.id,
            "img_front": f"/static/generated/muscles/{spec.id}_front.png",
            "img_back": f"/static/generated/muscles/{spec.id}_back.png",
            "gif": f"/static/generated/mannequin/{spec.id}.gif"}


# ─────────────── 頁面 ───────────────
@router.get("/", response_class=HTMLResponse)
def home(request: Request, msg: str | None = None):
    svc = request.app.state.service
    cat = catalog()
    counts = {ex: len(cat.by_exercise(ex)) for ex in EXERCISES}
    calib = svc.calib_path
    calib_t = time.strftime("%Y-%m-%d %H:%M", time.localtime(calib.stat().st_mtime)) \
        if calib.exists() else None
    return render(request, "home.html", counts=counts, calib_t=calib_t, msg=msg,
                  replays=_replays(svc.data_dir)[:8])


@router.get("/exercise/{ex}", response_class=HTMLResponse)
def exercise(request: Request, ex: str):
    if ex not in EXERCISES:
        raise HTTPException(404)
    cards = [_card(s) for s in catalog().by_exercise(ex)]
    rows = {"difficulty": [c for c in cards if c["spec"].axis in ("base", "difficulty")],
            "muscle": [c for c in cards if c["spec"].axis == "muscle"]}
    return render(request, "exercise.html", ex=ex, rows=rows)


@router.get("/variation/{vid}", response_class=HTMLResponse)
def variation(request: Request, vid: str):
    cat = catalog()
    if vid not in cat:
        raise HTTPException(404)
    spec = cat[vid]
    lang = i18n.get_lang()
    dist = spec.demo.get("distance_m") or (3.0 if spec.exercise in ("squat", "burpee", "jack") else 2.3)
    return render(request, "variation.html", card=_card(spec), spec=spec, lang=lang,
                  cam_angle=CAMERA_ANGLE[spec.view],
                  cam_angle0=None if not spec.two_stage else CAMERA_ANGLE[spec.setup_view],
                  cam_text=i18n.t(f"web.camera.{spec.view}"),
                  cam_dist=i18n.t("web.camera.distance", d=f"{dist:.1f}",
                                  h=i18n.t(CAMERA_HEIGHT[spec.exercise])),
                  has_tempo=any(k.knob == "tempo" for k in spec.knobs))


@router.get("/live", response_class=HTMLResponse)
def live(request: Request):
    return render(request, "live.html")


@router.get("/summary/{sid}", response_class=HTMLResponse)
def summary(request: Request, sid: str):
    svc = request.app.state.service
    s = svc.summaries.get(sid) or _summary_from_disk(svc.data_dir, sid)
    if s is None:
        return render(request, "summary.html", s=None, sid=sid, card=None)
    if "calibration" in s and "reps_valid" not in s:
        ok = s["calibration"].get("status") == "ok"
        return RedirectResponse("/?msg=" + ("calib_ok" if ok else "calib_fail:" +
                                            s["calibration"].get("status", "")), status_code=303)
    cat = catalog()
    card = _card(cat[s["variation"]]) if s.get("variation") in cat else None
    return render(request, "summary.html", s=s, sid=sid, card=card)


# ─────────────── API ───────────────
@router.post("/api/start")
def api_start(request: Request, variation: str = Form(...), source: str = Form("camera"),
              slow: str | None = Form(None), replay: str | None = Form(None),
              battle: bool = Form(False), stance_check: bool = Form(False)):
    svc = request.app.state.service
    if variation not in catalog():
        raise HTTPException(404, f"unknown variation {variation}")
    if source not in ("camera", "synthetic", "replay"):
        raise HTTPException(400, "bad source")
    card = catalog()[variation]
    side_only = card.exercise == "squat" and card.two_stage and not stance_check and source != "replay"
    try:
        start_without_analysis(svc, variation, lang=i18n.get_lang(), source=source, slow=bool(slow), replay=replay,
                               extra_cli=["session.side_only_squat=true"] if side_only else None,
                               battle_level=card.difficulty if battle and source != "replay" else 0)
    except EngineBusy:
        return RedirectResponse("/live", status_code=303)
    return RedirectResponse("/live", status_code=303)


@router.post("/api/replay")
def api_replay(request: Request, session: str = Form(...)):
    svc = request.app.state.service
    d = svc.data_dir / svc.cfg.recording.dir_name / Path(session).name
    meta = _read_meta(d)
    if meta is None:
        raise HTTPException(404)
    v = (meta.get("session") or {}).get("variation")
    if v is None:
        raise HTTPException(400, "this recording has no variation card")
    try:
        start_without_analysis(svc, v, lang=i18n.get_lang(), source="replay", replay=str(d),
                  extra_cli=["session.side_only_squat=true"] if meta["session"].get("side_only_squat") else None,
                  slow=bool((meta.get("session") or {}).get("slow_eccentric")))
    except EngineBusy:
        pass
    return RedirectResponse("/live", status_code=303)


@router.post("/api/stop")
def api_stop(request: Request):
    svc = request.app.state.service
    svc.stop(wait=True)
    sid = svc.current_id
    return RedirectResponse(f"/summary/{sid}" if sid else "/", status_code=303)


@router.post("/api/calibrate")
def api_calibrate(request: Request):
    svc = request.app.state.service
    try:
        start_without_analysis(svc, None, lang=i18n.get_lang(), mode="calibrate")
    except EngineBusy:
        pass
    return RedirectResponse("/live?mode=calibrate", status_code=303)


@router.post("/api/lang")
def api_lang(request: Request, lang: str | None = Form(None), back: str = Form("/")):
    svc = request.app.state.service
    new = lang or ("en" if i18n.get_lang() == "zh_TW" else "zh_TW")
    svc.set_lang(new)
    return RedirectResponse(back if back.startswith("/") else "/", status_code=303)


@router.get("/api/status")
def api_status(request: Request):
    return JSONResponse(request.app.state.service.status())


@router.get("/health")
def health(request: Request, probe: int = 0):
    from coach.app.health import run_health

    svc = request.app.state.service
    out = run_health(svc.cfg, svc.data_dir, svc.calib_path, in_use=svc.running,
                     probe_camera=bool(probe))
    for c in out["checks"]:
        c["label"] = i18n.t(f"web.check.{c['id']}")
        c["fix_text"] = i18n.t(c["fix"]) if not c["ok"] else ""
        if str(c["detail"]).startswith("web."):
            c["detail"] = i18n.t(c["detail"])
    return JSONResponse(out)


# ─────────────── 錄檔 ───────────────
def _read_meta(d: Path) -> dict | None:
    p = d / "meta.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _replays(data_dir: Path) -> list[dict]:
    root = data_dir / "sessions"
    if not root.exists():
        return []
    out = []
    for d in sorted(root.iterdir(), reverse=True):
        m = _read_meta(d) if d.is_dir() else None
        if m and m.get("status") == "complete" and (m.get("session") or {}).get("variation"):
            out.append({"dir": d.name, "variation": m["session"]["variation"],
                        "condition": m["session"].get("condition"),
                        "valid": (m.get("summary") or {}).get("reps_valid")})
    return out


def _summary_from_disk(data_dir: Path, sid: str) -> dict | None:
    m = _read_meta(data_dir / "sessions" / Path(sid).name)
    if m is None or not m.get("summary"):
        return None
    return dict(m["summary"]) | {"session_id": sid}
