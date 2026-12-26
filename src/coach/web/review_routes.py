"""檢討影片（RV1；docs/v4/E13 §1）：逐下播放器的頁面與資料。

後端送「每一下前後 0.4 秒」的影格與座標，標註由瀏覽器畫，所以可以開關、慢放、切換語言。
整理一段錄檔要重播一次，很吃 CPU：引擎在跑時一律不做，做到一半有人開始訓練就停下來，結束後再重來。
"""

from __future__ import annotations

import json
import logging
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from coach import i18n
from coach.app.explain_text import _numbers, describe
from coach.app.setup_text import joint_text
from coach.engine.explain import UNMEASURED_CODES
from coach.recording import review
from coach.recording.recorder import write_json_atomic
from coach.web.gate import needs, svc_for

router = APIRouter(dependencies=needs("highlights"))
log = logging.getLogger("coach.review")
CLIPS = 4                       # 記憶體裡留幾段影格（一段約 6 MB）


class Reviews:
    """一次只整理一件事。結果存在 `<資料夾>/reviews/<錄檔>/`，之後打開就是現成的。"""

    def __init__(self, data_dir: Path, busy):
        self.root = data_dir / "reviews"
        self.busy = busy                              # () -> 有沒有人正在訓練
        self._work = threading.Lock()
        self._lock = threading.Lock()
        self._jobs: dict[tuple, str] = {}             # (錄檔, 要做什麼) → working | failed
        self._data: OrderedDict[str, dict] = OrderedDict()
        self._clips: OrderedDict[tuple, dict[int, bytes]] = OrderedDict()
        self._decode = threading.Lock()

    # ─────────────── 資料 ───────────────
    def data(self, d: Path) -> tuple[str, dict | None]:
        """(ready | busy | working | failed, 資料)。"""
        try:
            key = review.stamp(d)
        except Exception:                                          # noqa: BLE001
            log.warning("cannot review %s", d.name, exc_info=True)
            return "failed", None
        with self._lock:
            hit = self._data.get(d.name)
            if hit is not None and hit["stamp"] == key:
                self._data.move_to_end(d.name)
                return "ready", hit
        try:
            saved = json.loads((self.root / d.name / "player.json").read_text(encoding="utf-8"))
            if saved.get("stamp") == key:
                return "ready", self._keep(d.name, saved)
        except (OSError, ValueError, AttributeError):
            pass
        return self._job((d.name, "data", key), lambda: self._build(d, key)), None

    def _keep(self, name: str, data: dict) -> dict:
        with self._lock:
            self._data[name] = data
            while len(self._data) > 2:
                self._data.popitem(last=False)
        return data

    def _build(self, d: Path, key: str) -> None:
        data = review.build(review.replay(d, self.busy)) | {"stamp": key}
        out = self.root / d.name
        out.mkdir(parents=True, exist_ok=True)
        write_json_atomic(out / "player.json", data)
        self._keep(d.name, data)

    def movie(self, d: Path) -> tuple[str, Path | None]:
        """有標註的 .webm：瀏覽器與手機都能直接播放。"""
        lang = i18n.get_lang()
        try:
            key = review.stamp(d)
        except Exception:                                          # noqa: BLE001
            return "failed", None
        path = self.root / d.name / f"review_{lang}_{key}.webm"
        if path.is_file():
            return "ready", path

        def work():
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_name(f"part_{path.name}")
            with i18n.using(lang):
                clip = review.replay(d, self.busy)
                review.movie(clip, part, fourcc="VP80", stop=self.busy)
            part.replace(path)

        return self._job((path.name, d.name), work), None

    def _job(self, key: tuple, work) -> str:
        """開始（或查詢）一件背景工作。"""
        with self._lock:
            state = self._jobs.get(key)
            if state is not None:
                return state
            if self.busy():
                return "busy"
            self._jobs[key] = "working"

        def run():
            state = None
            try:
                with self._work:
                    work()
            except review.Stopped:
                pass                                                # 有人開始訓練了：下次詢問時再重來
            except Exception:                                       # noqa: BLE001
                log.warning("review failed: %s", key, exc_info=True)
                state = "failed"
            with self._lock:
                self._jobs.pop(key, None)
                if state:
                    self._jobs[key] = state

        threading.Thread(target=run, name="review", daemon=True).start()
        return "working"

    # ─────────────── 影格 ───────────────
    def loaded(self, d: Path) -> dict | None:
        """播放中一次要幾十張影格：用已經在記憶體裡的資料，不必每張都重算設定指紋（約 40 ms）。"""
        with self._lock:
            hit = self._data.get(d.name)
        return hit if hit is not None else self.data(d)[1]

    def frame(self, d: Path, data: dict, idx: int) -> bytes | None:
        """影格編號只接受某一下的範圍內。一次把那一下整段解出來，播放才會順。"""
        item = next((i for i in data["items"] if any(f["v"] == idx for f in i["frames"])), None)
        if item is None:
            return None
        key = (d.name, data["stamp"], item["index"])
        with self._decode:
            clip = self._clips.get(key)
            if clip is None:
                clip = self._clips[key] = review.read_frames(d, sorted({f["v"] for f in item["frames"] if f["v"] >= 0}))
                while len(self._clips) > CLIPS:
                    self._clips.popitem(last=False)
            self._clips.move_to_end(key)
            return clip.get(idx)


# ─────────────── 文字 ───────────────
def _advice(code: str | None, exercise: str) -> str:
    from coach.recording.insights import tracking_tip
    if code == "LOST_TRACKING":
        return tracking_tip(exercise)
    key = {"SAG": "PL_SAG", "PIKE": "breaks", "VALID": "none", None: "none"}.get(code, code)
    if code == "HALF_REP" and f"coach.range.{exercise}" in i18n.strings("en"):
        return i18n.t(f"coach.range.{exercise}")
    return i18n.t(f"coach.tip.{key}") if f"coach.tip.{key}" in i18n.strings("en") else i18n.t("coach.tip.none")


def three_lines(it: dict, data: dict) -> list[str]:
    """看到什麼 → 差多少 → 下次怎麼做。數字與計數時的 explain 完全相同。"""
    code, f = it["code"], it["finding"]
    if it.get("range"):                                             # 棒式撐得最久的一段
        band = dict(data["limits"])
        return [i18n.t("review.see.range", lo=round(it["range"][0]), hi=round(it["range"][1])),
                i18n.t("review.need.range", lo=round(band["review.limit.low"]), hi=round(band["review.limit.high"])), i18n.t("review.sign")]
    tip = i18n.t("review.next_time", tip=_advice(code, data["exercise"]))
    if code in ("SAG", "PIKE") and it["measured"] is not None:
        n = _numbers({"code": code, "unit": "deg", "measured": abs(it["measured"]), "limit": abs(it["limit"])})
        return [i18n.t("review.see.sag" if code == "SAG" else "review.see.pike", v=n["measured"]),
                i18n.t("review.need.line", limit=n["limit"], gap=n["gap"]), tip]
    if f is None:
        return [i18n.t(f"reason.{code}") if code else i18n.t("rep.valid"), i18n.t("review.need.unmeasured" if code else "review.need.no_line"), tip]
    if f["unit"] == "deg" and code in ("HALF_REP", "VALID") and f["measured"] is not None:
        n = _numbers(f)
        return [i18n.t("review.see.low", joint=joint_text(f["joint"]), v=n["measured"]),
                i18n.t("review.need.low" if code == "HALF_REP" else "review.margin.low", limit=n["limit"], gap=n["gap"]), tip]
    need = "unmeasured" if code in UNMEASURED_CODES else "see_above" if data["arc"] and not data["solid"] else "no_line"
    return [describe(f), i18n.t(f"review.need.{need}"), tip]


def view(data: dict, live: dict | None) -> dict:
    """播放器要的資料，加上目前語言的文字。live：當時的結算，結果不同時要說明。"""
    from coach.web.routes import catalog
    cat, exercise = catalog(), data["exercise"]
    items = []
    for it in data["items"]:
        title = (i18n.t("review.item.stretch", n=round(it["t1"] - it["t0"])) if it.get("range") else i18n.t("review.item.break", n=it["index"], reason=i18n.reason(it["code"], exercise)) if data["hold"]
                 else i18n.t("review.item.good" if it["valid"] else "review.item.bad", n=it["index"]))
        items.append({k: v for k, v in it.items() if k not in ("finding", "explain")} | {"title": title, "lines": three_lines(it, data)})
    r = data["result"]
    changed = bool(live) and (abs((live.get("hold") or {}).get("effective_s", 0) - (r["hold_s"] or 0)) > 0.5 if data["hold"]
                              else (live.get("reps_valid"), live.get("reps_attempted", 0) + bool(live.get("trailing"))) != (r["valid"], r["attempted"]))
    name = cat[data["card"]].names.get(i18n.get_lang(), data["card"]) if data["card"] in cat else data["card"]
    notes = [i18n.t(k) for k, on in (("review.no_video", not data["video"]), ("review.changed", changed),
                                     ("review.need.no_line", not data["arc"])) if on]
    if not items:
        notes.append(i18n.t("review.none.hold" if data["hold"] else "review.none.reps"))
    return data | {"status": "ready", "items": items, "name": name, "notes": notes,
                   "limits": [{"label": i18n.t(k), "value": v} for k, v in data["limits"]]}


# ─────────────── 路由 ───────────────
def _find(request: Request, sid: str) -> Path:
    from coach.web.routes import _read_meta, _recording_dir
    svc = svc_for(request)
    d = _recording_dir(svc.data_dir / svc.cfg.recording.dir_name, sid)
    if d is None or (m := _read_meta(d)) is None or not svc.owns(m) or not (d / "tier1.npz").is_file():
        raise HTTPException(404)
    return d


def can_review(svc, sid: str) -> bool:
    """結算頁要不要出現「檢討這一組」：有錄檔才有。"""
    from coach.web.routes import _read_meta, _recording_dir
    if not svc.cfg.features.highlights:
        return False
    d = _recording_dir(svc.data_dir / svc.cfg.recording.dir_name, sid)
    return d is not None and (d / "tier1.npz").is_file() and svc.owns(_read_meta(d) or {})


@router.get("/review/{sid}", response_class=HTMLResponse)
def page(request: Request, sid: str):
    from coach.web.routes import render
    _find(request, sid)
    return render(request, "review.html", sid=sid)


@router.get("/api/review/{sid}")
def data(request: Request, sid: str):
    from coach.web.routes import _read_meta
    d = _find(request, sid)
    state, out = request.app.state.reviews.data(d)
    if out is None:
        return JSONResponse({"status": state, "text": i18n.t(f"review.{state}")})
    return JSONResponse(view(out, (_read_meta(d) or {}).get("summary")))


@router.get("/api/review/{sid}/frame/{idx}.jpg")
def frame(request: Request, sid: str, idx: int):
    d, reviews = _find(request, sid), request.app.state.reviews
    if reviews.busy():
        raise HTTPException(409)                                    # 解影片會搶計數的 CPU
    out = reviews.loaded(d)
    jpg = reviews.frame(d, out, idx) if out is not None and idx >= 0 else None
    if jpg is None:
        raise HTTPException(404)
    return Response(jpg, media_type="image/jpeg", headers={"cache-control": "private, max-age=3600"})


@router.get("/api/review/{sid}/video.webm")
def video(request: Request, sid: str):
    state, path = request.app.state.reviews.movie(_find(request, sid))
    if path is None:
        return JSONResponse({"status": state, "text": i18n.t(f"review.{state}")}, status_code=202)
    return FileResponse(path, media_type="video/webm", filename=f"{sid}.webm")
