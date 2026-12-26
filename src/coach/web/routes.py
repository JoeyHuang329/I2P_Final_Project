"""頁面與 API（02 §4.4）。"""

from __future__ import annotations

import json
import time
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from coach import i18n
from coach.app.battle import MAX_LEVEL, with_totals
from coach.app.engine_service import EngineBusy
from coach.web.coach_analysis import start_without_analysis
from coach.web.gate import check_source, go, runner_for, svc_for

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
    svc = svc_for(request)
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
    from coach.web.plans import home_context
    svc = svc_for(request)
    cat = catalog()
    counts = {ex: len(cat.by_exercise(ex)) for ex in EXERCISES}
    calib = svc.calib_path
    calib_t = time.strftime("%Y-%m-%d %H:%M", time.localtime(calib.stat().st_mtime)) \
        if calib.exists() else None
    return render(request, "home.html", counts=counts, developing=[ex for ex in EXERCISES if all(c.id in svc.cfg.web.plan_exclude for c in cat.by_exercise(ex))],
                   calib_t=calib_t, msg=msg,
                  today=home_context(svc, cat, runner_for(request)),
                  replays=[] if svc.cfg.cloud.enabled else _replays(svc.data_dir / svc.cfg.recording.dir_name, svc.owns)[:8])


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
    runner = runner_for(request)
    if runner is not None and runner.running and runner.run.phase != "set":
        return RedirectResponse("/rest", status_code=303)
    return render(request, "live.html", plan=runner.snapshot() if runner is not None and runner.running else None)


def _busy_with_plan(request: Request) -> bool:
    """課表正在進行（包含休息）時，不接受另外開始一組。"""
    runner = runner_for(request)
    return runner is not None and runner.running


@router.get("/summary/{sid}", response_class=HTMLResponse)
def summary(request: Request, sid: str):
    svc = svc_for(request)
    s = svc.summaries.get(sid) or _summary_from_disk(svc.data_dir / svc.cfg.recording.dir_name, sid, svc.owns)
    if s is None:
        return render(request, "summary.html", s=None, sid=sid, card=None)
    if "calibration" in s and "reps_valid" not in s:
        ok = s["calibration"].get("status") == "ok"
        return RedirectResponse("/?msg=" + ("calib_ok" if ok else "calib_fail:" +
                                            s["calibration"].get("status", "")), status_code=303)
    cat = catalog()
    card = _card(cat[s["variation"]]) if s.get("variation") in cat else None
    if s.get("battle"):
        s = s | {"battle": with_totals(s["battle"])}
    from coach.web.plans import progress_view, xp_view
    from coach.web.review_routes import can_review
    return render(request, "summary.html", s=s, sid=sid, card=card, progress=progress_view(svc, cat, s, sid), xp=xp_view(svc, s),
                  review=can_review(svc, sid))


# ─────────────── API ───────────────
@router.post("/api/start")
def api_start(request: Request, variation: str = Form(...), source: str = Form("camera"),
              slow: str | None = Form(None), replay: str | None = Form(None),
              battle: bool = Form(False), battle_level: int | None = Form(None), stance_check: bool = Form(False)):
    svc = svc_for(request)
    if variation not in catalog():
        raise HTTPException(404, f"unknown variation {variation}")
    if source not in ("camera", "synthetic", "replay", "remote"):
        raise HTTPException(400, "bad source")
    check_source(request, source)
    if source == "remote" and not svc.cfg.features.phone_camera:
        raise HTTPException(400, "features.phone_camera is off")
    if source == "replay":
        # Use the validated replay endpoint instead of accepting arbitrary local paths.
        raise HTTPException(400, "Use Workout history or the replay endpoint.")
    if _busy_with_plan(request):
        return RedirectResponse(go(request, "/live"), status_code=303)
    card = catalog()[variation]
    level = card.difficulty if battle_level is None else battle_level
    if not 1 <= level <= MAX_LEVEL:
        raise HTTPException(400, "battle_level must be 1 to 5")
    side_only = card.exercise == "squat" and card.two_stage and not stance_check and source != "replay"
    try:
        start_without_analysis(svc, variation, lang=i18n.get_lang(), source=source, slow=bool(slow), replay=replay,
                               extra_cli=["session.side_only_squat=true"] if side_only else None,
                               battle_level=level if battle else 0)
    except EngineBusy:
        return RedirectResponse(go(request, "/live"), status_code=303)
    return RedirectResponse(go(request, "/live"), status_code=303)


@router.post("/api/replay")
def api_replay(request: Request, session: str = Form(...)):
    svc = svc_for(request)
    root = svc.data_dir / svc.cfg.recording.dir_name
    d = _recording_dir(root, session)
    meta = _read_meta(d) if d is not None else None
    if not meta or not d or not svc.owns(meta) or not (d / "tier1.npz").is_file() or (d / "tier1.npz").is_symlink() or (meta.get("stats") or {}).get("frames") == 0:
        raise HTTPException(404)
    v = (meta.get("session") or {}).get("variation")
    if not isinstance(v, str) or v not in catalog():
        raise HTTPException(400, "this recording has no valid variation card")
    if _busy_with_plan(request):
        return RedirectResponse("/live", status_code=303)
    try:
        start_without_analysis(svc, v, lang=i18n.get_lang(), source="replay", replay=str(d),
                  extra_cli=["session.side_only_squat=true"] if meta["session"].get("side_only_squat") else None,
                  slow=bool((meta.get("session") or {}).get("slow_eccentric")))
    except EngineBusy:
        pass
    return RedirectResponse("/live", status_code=303)


@router.post("/api/stop")
def api_stop(request: Request):
    svc = svc_for(request)
    if _busy_with_plan(request):
        runner_for(request).stop_set()
        return RedirectResponse("/live", status_code=303)
    svc.stop(wait=True)
    if svc.running:
        raise HTTPException(409, "Camera or recording is still stopping. Please wait and try again.")
    sid = svc.current_id
    return RedirectResponse(f"/summary/{sid}" if sid else "/", status_code=303)


@router.post("/api/skip-setup")
def api_skip_setup(request: Request, session_id: str = Form(...)):
    return _admin(request, "skip", session_id)


@router.post("/api/relock")
def api_relock(request: Request, session_id: str = Form(...)):
    return _admin(request, "relock", session_id)


def _admin(request: Request, what: str, session_id: str) -> dict:
    """SK1：只有本機頁面打得開（web/access.py 沒有列這兩條路徑，經 Tunnel 進來的一律 403）。"""
    svc = svc_for(request)
    if not svc.cfg.features.admin_skip:
        raise HTTPException(404)
    return {"ok": svc.request(what, session_id)}


@router.post("/api/calibrate")
def api_calibrate(request: Request):
    if _busy_with_plan(request):
        return RedirectResponse("/live", status_code=303)
    svc = svc_for(request)
    try:
        start_without_analysis(svc, None, lang=i18n.get_lang(), mode="calibrate")
    except EngineBusy:
        pass
    return RedirectResponse("/live?mode=calibrate", status_code=303)


def safe_back(back: str) -> str:
    """只回到本站的頁面。"""
    return back if back.startswith("/") and not back.startswith("//") and "\\" not in back else "/"


@router.post("/api/lang")
def api_lang(request: Request, lang: str | None = Form(None), back: str = Form("/")):
    svc = svc_for(request)
    new = lang or ("en" if i18n.get_lang() == "zh_TW" else "zh_TW")
    if new not in ("en", "zh_TW"):
        raise HTTPException(400, "Unsupported language")
    svc.set_lang(new)
    if svc.player is not None:                            # 引擎收掉再建、重開伺服器後還記得
        request.app.state.hub.players.change(svc.player, lang=new)
    return RedirectResponse(safe_back(back), status_code=303)


@router.get("/api/status")
def api_status(request: Request):
    return JSONResponse(svc_for(request).status())


@router.get("/health")
def health(request: Request, probe: int = 0):
    from coach.app.health import run_health

    svc = svc_for(request)
    out = run_health(svc.cfg, svc.data_dir, svc.calib_path, in_use=svc.running,
                     probe_camera=bool(probe))
    for c in out["checks"]:
        c["label"] = i18n.t(f"web.check.{c['id']}")
        c["fix_text"] = i18n.t(c["fix"]) if not c["ok"] else ""
        if str(c["detail"]).startswith("web."):
            c["detail"] = i18n.t(c["detail"])
    return JSONResponse(out)


# ─────────────── 錄檔 ───────────────
def _recording_dir(root: Path, sid: str) -> Path | None:
    if not sid or Path(sid).name != sid or sid in (".", "..") or "/" in sid or "\\" in sid:
        return None
    d = root / sid
    return d if d.is_dir() and not d.is_symlink() else None


def _read_meta(d: Path) -> dict | None:
    p = d / "meta.json"
    if not p.is_file() or p.is_symlink():
        return None
    try:
        value = json.loads(p.read_text(encoding="utf-8"))
        if (isinstance(value, dict) and value.get("status") == "complete" and value.get("schema_ver") == 1
                and isinstance(value.get("session") or {}, dict)
                and isinstance(value.get("stats") or {}, dict)):
            return value
    except (OSError, ValueError):
        pass
    return None


def _replays(root: Path, owns=lambda meta: True) -> list[dict]:
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir(), reverse=True):
        m = _read_meta(d) if d.is_dir() and not d.is_symlink() else None
        if (m and owns(m) and (d / "tier1.npz").is_file() and not (d / "tier1.npz").is_symlink()
                and isinstance(m.get("session"), dict) and m["session"].get("variation")
                and isinstance(m.get("summary"), dict) and (m.get("stats") or {}).get("frames") != 0):
            out.append({"dir": d.name, "variation": m["session"]["variation"],
                        "condition": m["session"].get("condition"),
                        "valid": m["summary"].get("reps_valid")})
    return out


def _summary_from_disk(root: Path, sid: str, owns=lambda meta: True) -> dict | None:
    d = _recording_dir(root, sid)
    m = _read_meta(d) if d else None
    if not m or not owns(m) or not isinstance(m.get("summary"), dict):
        return None
    return dict(m["summary"]) | {"session_id": sid}
