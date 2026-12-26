"""EngineService（v1 程式碼包 B；02 §4.3）：網頁背後的引擎。

一個背景執行緒跑「擷取 → 推論 → 引擎 → 語音」，與 `live.run()` 是同一個迴圈（同樣的 Tier1Pipeline、
SetSession、AudioEngine、SessionRecorder）；網頁只讀取：

    latest_jpeg()  → /stream.mjpg（伺服器端畫骨架與疊圖，瀏覽器不跑任何影像處理）
    subscribe()    → /events（SSE：計數、相位、提示文字、旋鈕、偵測、結束）
    status()       → /api/status、/health

**網頁永遠不會阻塞引擎**：影格與事件都是「放了就走」（佇列滿了丟最舊的）。

Robustness（02 §8）：
* 鏡頭中斷：每 web.camera_retry_s 秒重新開一次；這段期間這一組不會結束、計數保留
* 手機鏡頭（v4）：骨架佇列 self.remote 屬於 service 而不是來源，手機重連後接著同一組
* 例外：記 log、送 {"type": "error"}、自動結束這一組並存檔（錄檔照常收尾）
* 站立校準：首頁「校準」按鈕 → mode="calibrate"，存到 data/calib/last_standing.json；
  之後網頁開的每一組自動載入（CLI 仍需 --calib，裁決 G7）
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from coach import i18n
from coach.core.config import AppCfg, load_config
from coach.core.paths import resolve_dir
from coach.engine.standards import default_dose
from coach.progress import Progress, XpLog

log = logging.getLogger("coach.engine_service")

SUB_QUEUE = 512                 # 每個 SSE 訂閱者的佇列長度（滿了丟最舊的）
TICK_HZ = 5.0                   # 「狀態」事件的頻率（計數、相位、架機清單、旋鈕即時值）
CALIB_TIMEOUT_S = 20.0
RETRY_KINDS = ("camera", "remote")  # 中斷後會重試、計數保留的即時來源


class EngineBusy(RuntimeError):
    pass


class EngineFull(EngineBusy):
    """v4 HUB1：同時訓練的人數已滿，或筆電鏡頭是別人在用。"""


def _source_cli(source: str, cfg: AppCfg, replay: str | None) -> list[str]:
    if source == "synthetic":
        return ["source.kind=synthetic", "perception.tier1.backend=synthetic",
                f"source.synthetic.seconds={cfg.web.synthetic_seconds}", "recording.enabled=false"]
    if source == "replay":
        if not replay:
            raise ValueError("replay source needs a recording directory")
        return ["source.kind=replay", "perception.tier1.backend=replay",
                f"source.replay.session={Path(replay).as_posix()}", "source.replay.realtime=true",
                "source.replay.with_video=true", "recording.enabled=false"]
    if source == "remote":
        # 手機只送一個人的骨架、沒有影像 → 單人模式、不錄影片（骨架照錄，可重播）
        return ["source.kind=remote", "perception.tier1.backend=remote",
                "perception.tier1.num_poses=1", "recording.save_video=false"]
    return []


class EngineService:
    def __init__(self, profile: str | None = None, cli: list[str] | None = None,
                 source_factory: Callable | None = None, realtime: bool = True,
                 audio: bool = True):
        """profile／cli：與 `python -m coach` 相同的設定層。source_factory：測試用（模擬拔鏡頭）。"""
        self.profile = profile
        self.base_cli = list(cli or [])
        self.cfg = load_config(profile=profile, cli=self.base_cli)
        self.source_factory = source_factory
        self.realtime = realtime
        self.audio_enabled = audio
        self.data_dir = resolve_dir(self.cfg.paths.data_dir, "COACH_DATA_DIR")
        self.calib_path = self.data_dir / "calib" / "last_standing.json"
        from coach.source.remote import RemoteChannel
        self.remote = RemoteChannel(self.cfg.source.remote)
        # v4 HUB1（web/hub.py 設定）。player=None：只有一位使用者，看得到全部錄檔，語言是整個程式共用的
        self.player: str | None = None
        self.own: i18n.Own | None = None
        self.gate: Callable = lambda source: nullcontext()          # 不能開始時丟 EngineFull
        self.room_event: Callable[[], dict | None] = lambda: None   # RM2：剛連上的手機要看到的比分
        self.on_step: Callable | None = None        # RM1：房間在每一幀看結果；回傳要說的話（list[CueRequest]）
        self.muted = False                          # 筆電的喇叭換成別人用：這一組接下來不出聲
        self.plans_dir = self.data_dir / "plans"
        self._viewers = 0                           # 幾個人在看 /stream.mjpg
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._jpeg: bytes | None = None
        self._jpeg_seq = 0
        self._subs: list[queue.Queue] = []
        self._lang_req: str | None = None
        self._skip_req = self._relock_req = False   # SK1：網頁只設旗標，由引擎執行緒在下一幀處理
        self._status: dict = {"state": "idle"}
        self.summaries: dict[str, dict] = {}
        self.current_id: str | None = None
        self.last_error: str | None = None
        self._finish_by: float | None = None        # A2：達標後最晚什麼時候結束（monotonic）
        self.progress = Progress(self.data_dir, self.cfg.session.subject_id, self.cfg.progress) \
            if self.cfg.features.standards else None                # PG1：標準值
        self.xp = XpLog(self.data_dir, self.cfg.session.subject_id, self.cfg.xp) if self.cfg.features.xp else None   # XP1
        self.default_dose: Callable[[str, str], int] = lambda card, exercise: default_dose(exercise, "beginner")
        self.plan_event: Callable[[], dict | None] = lambda: None   # A2：PlanRunner 接上；重連的頁面也拿得到

    # ─────────────── 對外 API ───────────────
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, variation: str | None, lang: str = "zh_TW", source: str = "camera",
              slow: bool = False, replay: str | None = None, mode: str = "session",
              extra_cli: list[str] | None = None, battle_level: int = 0) -> str:
        if self.running:
            raise EngineBusy("a set is already running; stop it first")
        with self.gate(source):                    # 檢查名額到執行緒開始為止，中間不能換玩家
            return self._start(variation, lang, source, slow, replay, mode, extra_cli, battle_level)

    def _start(self, variation, lang, source, slow, replay, mode, extra_cli, battle_level) -> str:
        cli = list(self.base_cli) + [f"run.lang={lang}"] + _source_cli(source, self.cfg, replay)
        if mode == "session":
            from coach.catalog import variation_cli
            if variation is None:
                raise ValueError("variation is required")
            cli += variation_cli(variation)
            if slow:
                cli.append("session.slow_eccentric=true")
        cli += list(extra_cli or [])
        cfg = load_config(profile=self.profile, cli=cli)
        sid = datetime.now().strftime("%Y%m%d_%H%M%S_%f") + f"_{mode if mode != 'session' else variation}_{source}"
        from coach.app.battle import Battle
        self._battle = Battle(battle_level, **cfg.battle.model_dump()) if battle_level else None
        self.current_id = sid
        self._stop.clear()
        self._skip_req = self._relock_req = False                    # 上一組的請求不會帶到下一組
        self._finish_by = None
        self.remote.clear()
        self._jpeg, self.last_error = None, None
        self._status = {"state": "starting", "session_id": sid, "variation": variation,
                        "mode": mode, "source": source, "lang": lang}
        if self._battle:
            self._status["battle"] = self._battle.snapshot()
        self._thread = threading.Thread(target=self._run_safe, args=(cfg, sid, mode),
                                        name="engine", daemon=True)
        self._thread.start()
        return sid

    def stop(self, wait: bool = True, timeout: float = 15.0) -> dict | None:
        self._stop.set()
        if wait and self._thread is not None:
            self._thread.join(timeout=timeout)
        return self.summaries.get(self.current_id or "")

    def wait(self, timeout: float | None = None) -> dict | None:
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        return self.summaries.get(self.current_id or "")

    def set_lang(self, lang: str) -> None:
        self._use_lang(lang)           # 網頁文字立刻換；語音在引擎執行緒內換（避免跨執行緒碰音效卡）
        self._lang_req = lang

    def _use_lang(self, lang: str) -> None:
        if self.own is None:
            i18n.set_lang(lang)
        else:
            self.own.lang = i18n._known(lang)

    def owns(self, meta: dict) -> bool:
        """這份錄檔是不是這位玩家的。"""
        return self.player is None or (meta.get("session") or {}).get("subject_id") == self.player

    def request(self, what: str, session_id: str) -> bool:
        """SK1："skip"（跳過架機檢查）或 "relock"（重新鎖定主角）。畫面不是目前這一組的就忽略。"""
        if not self.running or self._status.get("state") != "running" or session_id != self.current_id:
            return False
        if what == "skip":
            self._skip_req = True
        else:
            self._relock_req = True
        return True

    def latest_jpeg(self) -> tuple[int, bytes | None]:
        return self._jpeg_seq, self._jpeg

    def audible(self, source: str) -> bool:
        """這一組由筆電出聲嗎。用手機鏡頭而且手機會播提示時（PA1），筆電就不重複。"""
        return self.audio_enabled and not (source == "remote" and self.cfg.features.phone_voice)

    def watch(self, change: int) -> None:
        """有人打開（+1）或離開（−1）/stream.mjpg。"""
        with self._lock:
            self._viewers += change

    @property
    def watched(self) -> bool:
        """有頁面或手機連著。"""
        return bool(self._subs) or self._viewers > 0

    def _show(self, cfg: AppCfg, draw: Callable) -> None:
        if cfg.features.lazy_preview and self._viewers <= 0:
            self._jpeg = None                       # 沒有人在看：不畫。下一位不會先看到舊畫面
        else:
            self._encode(draw(), cfg)

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=SUB_QUEUE)
        with self._lock:
            self._subs.append(q)
        q.put_nowait({"type": "status", **self._status})
        with i18n.using(self.own) if self.own else nullcontext():       # 手機的連線不經過網頁的語言設定
            first = [self.plan_event(), self.room_event()]
        for ev in first:
            if ev is not None:
                q.put_nowait(ev)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subs:
                self._subs.remove(q)

    def status(self) -> dict:
        return dict(self._status) | {"running": self.running, "error": self.last_error}

    # ─────────────── 內部 ───────────────
    def publish(self, ev: dict) -> None:
        self._publish(ev)

    def _publish(self, ev: dict) -> None:
        with self._lock:
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(ev)
            except queue.Full:
                try:
                    q.get_nowait()
                    q.put_nowait(ev)
                except (queue.Empty, queue.Full):
                    pass

    def _open_source(self, cfg: AppCfg, attempt: int):
        if self.source_factory is not None:
            return self.source_factory(cfg, attempt)
        if cfg.source.kind == "remote":
            from coach.source.remote import RemoteSource
            if attempt > 0 and not self.remote.pending():
                raise ConnectionError("no landmarks from the phone yet")
            return RemoteSource(cfg.source, channel=self.remote, stop=self._stop)
        from coach.app.live import build
        source, _, _ = build(cfg, realtime_synthetic=self.realtime)
        return source

    def _run_safe(self, cfg: AppCfg, sid: str, mode: str) -> None:
        i18n.follow(self.own)
        try:
            if mode == "calibrate":
                self._run_calibrate(cfg, sid)
            else:
                self._run_session(cfg, sid)
        except Exception as e:                                     # noqa: BLE001
            log.exception("engine crashed")
            self.last_error = f"{e.__class__.__name__}: {e}"
            self._status |= {"state": "error"}
            self._publish({"type": "error", "message_key": "web.error.engine",
                           "detail": self.last_error})

    def _encode(self, img, cfg: AppCfg) -> None:
        import cv2

        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, cfg.web.jpeg_quality])
        if ok:
            self._jpeg = buf.tobytes()
            self._jpeg_seq += 1

    def _backend(self, cfg: AppCfg):
        from coach.core.registry import POSE_BACKENDS
        from coach.plugins import load_all

        load_all()
        return POSE_BACKENDS.build(cfg.perception.tier1, models_dir=cfg.paths.models_dir)

    def _frames(self, cfg: AppCfg, first_source, deadline=None):
        """Own each camera source until it is closed, including reconnects."""
        source, attempt = first_source, 0
        def finished():
            now = time.monotonic()
            return (self._stop.is_set() or (deadline is not None and now >= deadline)
                    or (self._finish_by is not None and now >= self._finish_by))
        while True:
            try:
                if finished():
                    return
                for raw in source:
                    if finished():
                        return
                    yield raw
            finally:
                source.close()
            if finished() or cfg.source.kind not in RETRY_KINDS:
                return
            self._status |= {"camera": "retrying"}
            self._publish({"type": "camera", "status": "retrying"})
            while not finished():
                delay = cfg.web.camera_retry_s
                if deadline is not None:
                    delay = min(delay, max(0, deadline - time.monotonic()))
                self._wait_retry(cfg, delay)
                if finished():
                    return
                attempt += 1
                try:
                    source = self._open_source(cfg, attempt)
                    break
                except Exception as e:                             # noqa: BLE001
                    log.info("camera reopen failed: %s", e)
            else:
                return
            self._status |= {"camera": "ok"}
            self._publish({"type": "camera", "status": "ok"})

    def _wait_retry(self, cfg: AppCfg, delay: float) -> None:
        """兩次重試之間的等待；手機一恢復傳送就提早結束，不必等滿。"""
        if cfg.source.kind != "remote":
            self._stop.wait(delay)
            return
        end = time.monotonic() + delay
        while time.monotonic() < end and not self.remote.pending():
            if self._stop.wait(0.05):
                return

    # ─────────────── 一組訓練 ───────────────
    def _run_session(self, cfg: AppCfg, sid: str) -> None:
        from coach.app.live import _calib_dict, audio_stats, make_audio, make_recorder
        from coach.app.pipeline import Tier1Pipeline
        from coach.app.session import SetSession, drop_trailing
        from coach.core.capabilities import PerceptionCapabilities
        from coach.core.profiler import FpsMeter
        from coach.geometry.calibration import Calibration
        from coach.kb import load_catalog_with_knowledge

        self._use_lang(cfg.run.lang)
        catalog = load_catalog_with_knowledge()
        backend = self._backend(cfg)
        try:
            source = self._open_source(cfg, 0)
        except Exception:
            backend.close()
            raise
        audio = recorder = None
        try:
            pipe = Tier1Pipeline(cfg, backend)
            calib_loaded = False
            if self.calib_path.exists() and cfg.source.kind == "camera":
                try:
                    pipe.set_calibration(Calibration.load(self.calib_path))
                    calib_loaded = True
                except (OSError, ValueError, TypeError, KeyError):
                    log.warning("Ignoring unreadable standing calibration; recalibrate from home.")
            audio = make_audio(cfg, self.data_dir, headless=not self.audible(cfg.source.kind))
            recorder = None
            if cfg.recording.enabled:
                caps = PerceptionCapabilities.probe(backend)
                recorder = make_recorder(cfg, source, caps, pipe, self.data_dir, audio)
                sid = recorder.dir.name
                self.current_id = sid
            session = SetSession(cfg, recorder=recorder, catalog=catalog)
        except Exception:
            source.close()
            backend.close()
            if audio is not None:
                audio.stop()
            if recorder is not None:
                recorder.finalize({"summary": None, "interrupted": True})
            raise
        self._status |= {"state": "running", "session_id": sid, "calib_loaded": calib_loaded,
                         "camera": "ok", "recording_dir": None if recorder is None else str(recorder.dir)}
        self._publish({"type": "status", **self._status})
        cue_log: list[dict] = []
        fps_meter = FpsMeter()
        last_tick = last_jpeg = 0.0
        last_card = None
        frames = pose_ok = 0
        t0 = time.perf_counter()
        stream = self._frames(cfg, source)
        interrupted = ending = False
        try:
            for raw in stream:
                if self._lang_req is not None:
                    lang, self._lang_req = self._lang_req, None
                    self._use_lang(lang)
                    audio.set_lang(lang)
                    self._publish({"type": "lang", "lang": lang})
                if audio.muted != self.muted:
                    audio.muted = self.muted
                backend.allow_relock(session.nothing_counted)
                if self._relock_req:
                    self._relock_req = False
                    backend.release_subject()
                st = pipe.step(raw)
                frames += 1
                pose_ok += int(st.pose_raw.ok)
                fps = fps_meter.tick()
                roll = pipe.calibration.roll_deg if pipe.calibration else None
                if self._skip_req:                       # 還看不到人時保留請求；已經在計數就忽略
                    self._skip_req = not session.skip_setup(raw.ts, st) and session.state != "counting"
                tick = session.step(st, roll)
                if self._battle:
                    self._battle.update(tick.events, session.hold.effective_s if session.is_hold else None)
                for cues in (lambda: tick.cues, lambda: self._watcher(session, tick, raw.ts)):    # noqa: B023  安全提示先送出，才去等房間
                    for c in cues():
                        audio.request(c)
                        self._publish({"type": "cue", "cue_id": c.cue_id, "level": c.level,
                                       "text": i18n.cue_text(c.cue_id)})
                for e in audio.poll_events():
                    cue_log.append(e)
                    if recorder is not None:
                        recorder.log_event(e)
                for e in tick.events:
                    ev = _event_to_web(e, session.exercise)
                    if ev is not None:
                        self._publish(ev)
                now = time.perf_counter()
                shown = session.shown_explanation()
                card = (shown and (shown[1]["index"], shown[0] <= cfg.ui.explain_joint_s),
                        session.control is not None and session.control.phase)
                if now - last_tick >= 1.0 / TICK_HZ or card != last_card:      # 解說卡出現與收掉都不等下一拍
                    last_tick, last_card = now, card
                    message = _tick_to_web(session, tick, fps)
                    if self._skip_req:
                        message["skip_waiting"] = True
                    if self._battle:
                        self._status["battle"] = message["battle"] = self._battle.snapshot()
                    self._publish(message)
                if now - last_jpeg >= 1.0 / cfg.web.mjpeg_fps:
                    last_jpeg = now
                    self._show(cfg, lambda: self._draw(cfg, st, fps, session, tick, roll))      # noqa: B023
                if session.control is not None and session.control.phase in ("waiting", "overtime"):
                    # 達標後鏡頭斷了、再也沒有新影格：由 _frames 準時結束。每一幀往後延，正常時不會用到
                    self._finish_by = time.monotonic() + cfg.overtime.stuck_s + cfg.session.finish_max_s
                elif session.control is not None and session.control.finished_at is not None:
                    if not ending:                           # 之後就算沒有新影格，_frames 也會準時結束
                        ending = True
                        self._finish_by = time.monotonic() + cfg.session.finish_max_s
                    if not audio.busy:
                        break
        except Exception:
            interrupted = True
            raise
        finally:
            stream.close()
            audio.stop()
            time.sleep(0.02)
            for e in audio.poll_events():
                cue_log.append(e)
                if recorder is not None:
                    recorder.log_event(e)
            backend.close()
            summ = session.summary().as_dict()
            if self._stop.is_set() and session.control is None and not interrupted:
                drop_trailing(summ, session.t_last, cfg.session.trailing_s)
            if self._battle:
                self._status["battle"] = summ["battle"] = self._battle.snapshot()
            summ["audio"] = audio_stats(cue_log)
            summ["frames"], summ["pose_ok"] = frames, pose_ok
            summ["wall_s"] = round(time.perf_counter() - t0, 2)
            summ["session_id"] = sid
            summ["source"] = cfg.source.kind
            summ["lang"] = cfg.run.lang
            summ["interrupted"] = interrupted
            if session.setup_skipped is not None:
                summ["setup_skipped"] = True
            if session.control is not None:
                summ["target"] = session.control.as_dict()
            if self.progress is not None and cfg.session.variation:
                try:
                    summ["progress"] = self._record_progress(cfg, summ)
                    if self.xp is not None:
                        summ["xp"] = self.xp.add_set(sid, cfg.session.variation, summ["exercise"], summ["progress"], summ.get("battle"))
                except Exception:                                  # noqa: BLE001
                    log.exception("could not update the personal standard or XP")
            if recorder is not None:
                recorder.finalize({"summary": {k: v for k, v in summ.items() if k != "reps"},
                                   "calibration": _calib_dict(pipe), "ui": "web"})
                summ["recording_dir"] = str(recorder.dir)
            self.summaries[sid] = summ
            if not interrupted:
                self._status |= {"state": "done", "session_id": sid}
                self._publish({"type": "done", "session_id": sid})

    def _watcher(self, session, tick, t: float) -> list:
        """房間的比分出錯不可以影響這一組的計數與安全提示。"""
        if self.on_step is None:
            return []
        try:
            return self.on_step(session, tick, t)
        except Exception:                                          # noqa: BLE001
            log.exception("the match could not follow this set")
            self.on_step = None
            return []

    def finish_in(self, seconds: float) -> None:
        """最晚這麼久之後結束這一組，就算沒有新的影格。"""
        self._finish_by = time.monotonic() + seconds

    def _record_progress(self, cfg: AppCfg, summ: dict) -> dict | None:
        unit = "seconds" if summ["exercise"] == "plank" else "reps"
        return self.progress.record(cfg.session.variation, unit, summ,
                                    self.default_dose(cfg.session.variation, summ["exercise"]))

    def _draw(self, cfg: AppCfg, st, fps: float, session, tick, roll):
        from coach.app.overlay import (
            base_image,
            draw_explanation,
            draw_figure,
            draw_session,
            draw_skeleton,
            render,
        )

        mirror = cfg.geometry.mirror_display
        if cfg.web.preview == "skeleton":
            img = base_image(st, mirror)
            if st.pose_raw.ok:
                if st.raw.bgr is None:
                    draw_figure(img, st.pose.kp2d_px(), st.pose.vis, st.pose.skeleton, mirror)
                draw_skeleton(img, st.pose.kp2d_px(), st.pose.vis, st.pose.skeleton, mirror)
            draw_explanation(img, st, session, mirror)
            return img
        img = render(st, fps, 0, mirror, False, roll)
        if session is not None:
            draw_session(img, session, tick, mirror, now=st.raw.ts)
            draw_explanation(img, st, session, mirror)
        return img

    # ─────────────── 站立校準 ───────────────
    def _run_calibrate(self, cfg: AppCfg, sid: str) -> None:
        from coach.app.overlay import render
        from coach.app.pipeline import Tier1Pipeline
        from coach.core.profiler import FpsMeter

        backend = self._backend(cfg)
        try:
            source = self._open_source(cfg, 0)
        except Exception:
            backend.close()
            raise
        pipe = Tier1Pipeline(cfg, backend)
        self._status |= {"state": "calibrating", "session_id": sid}
        self._publish({"type": "status", **self._status})
        fps_meter, started, t_start = FpsMeter(), False, time.perf_counter()
        result = {"status": "timeout", "warnings": []}
        last_jpeg = 0.0
        stream = self._frames(cfg, source, deadline=time.monotonic() + CALIB_TIMEOUT_S)
        try:
            for raw in stream:
                st = pipe.step(raw)
                fps = fps_meter.tick()
                if not started and st.pose_raw.ok:
                    pipe.start_calibration(raw.ts)
                    started = True
                    self._publish({"type": "calib", "status": "collecting"})
                if started and pipe.calib_status != "collecting":
                    ok = pipe.calibration is not None and pipe.calib_status == "ok"
                    if ok:
                        pipe.calibration.save(self.calib_path)
                    result = {"status": pipe.calib_status,
                              "warnings": list(getattr(pipe.calibration, "warnings", []) or [])}
                    break
                now = time.perf_counter()
                if now - last_jpeg >= 1.0 / cfg.web.mjpeg_fps:
                    last_jpeg = now
                    self._show(cfg, lambda: render(st, fps, 0, cfg.geometry.mirror_display, False, None))      # noqa: B023
                if now - t_start > CALIB_TIMEOUT_S:
                    break
        finally:
            stream.close()
            backend.close()
            self.summaries[sid] = {"calibration": result, "path": str(self.calib_path)}
            self._status |= {"state": "done", "session_id": sid, "calibration": result}
            self._publish({"type": "calib", **result})
            self._publish({"type": "done", "session_id": sid})


# ─────────────── 事件 → 網頁 ───────────────
def _event_to_web(e, exercise=None) -> dict | None:
    from coach.engine.explain import UNMEASURED_CODES

    if e.kind == "rep" and e.rep is not None:
        r = e.rep
        return {"type": "rep", "index": r.index, "valid": r.valid,
                "reasons": [i18n.reason(x, exercise) for x in r.reasons],
                "rom": None if UNMEASURED_CODES & set(r.reasons) else round(r.rom_min, 1),     # 沒量完就不給角度
                "rom_unit": "" if exercise == "jack" else "°", "ecc_s": round(r.ecc_s, 2)}
    if e.kind == "phase":
        return {"type": "phase", "from": e.phase_from, "to": e.phase_to, "t": round(e.t, 3)}
    if e.kind in ("prescription_start", "prescription_cue", "prescription_ready", "knob_check",
                  "variation_mismatch", "hold_break"):
        info = dict(e.info or {})
        if "knob" in info:
            info["label"] = i18n.t(f"knob.{info['knob']}")
        if info.get("cue"):
            info["text"] = i18n.cue_text(info["cue"])
        return {"type": e.kind, **info}
    if e.kind == "detection":
        d = e.info or {}
        return {"type": "detection", "code": d.get("code"), "level": d.get("level"),
                "text": i18n.t(f"reason.{d.get('code')}")}
    return None


def _tick_to_web(session, tick, fps: float) -> dict:
    from coach.app.explain_text import describe as describe_finding
    from coach.app.explain_text import shown_card, tracking_hint
    from coach.engine.explain import from_missing

    out = {"type": "tick", "state": session.state, "phase": session.phase,
           "phase_text": i18n.t(f"phase.{session.phase_label}"), "fps": round(fps, 1),
           "in_position": bool(tick.in_position)}
    if session.spec is not None and session.state != "counting":
        # 要先面向鏡頭量站距的卡：轉身之前不能說「側對鏡頭」
        turn_later = session.spec.two_stage and session.state == "setup"
        out["ready"] = {"card": session.spec.id,
                        "text": i18n.t("web.camera.two_stage" if turn_later else f"ready.{session.spec.id}")}
    if session.control is not None:
        out["target"] = session.control.as_dict()
        out["target"]["text"] = (i18n.t(f"plan.over.{session.control.unit}", n=session.control.over)
                                 if session.control.over and session.control.rules
                                 else i18n.t("plan.over.waiting") if session.control.phase in ("waiting", "overtime")
                                 else i18n.t("plan.end.target") if out["target"]["reached"]
                                 else i18n.t(f"plan.left.{session.control.unit}", n=session.control.left))
    status = tick.tracking_status
    out["tracking_hint"] = (i18n.t(f"tracking.{status}")
                            if status and status != "locked" else "")
    if session.exercise in ("leg_raise", "jack", "burpee") and session.state == "counting":
        # 看不到 → 提醒這個動作需要的關節；看得到但姿勢不符 → 直接說是哪個條件
        out["exercise_tracking_hint"] = ("" if tick.why is None
                                         else tracking_hint(session.exercise) if tick.why.tracking
                                         else describe_finding(from_missing(tick.why)))
    if session.is_hold:
        h = session.hold
        out |= {"hold_total_s": round(h.total_s, 1), "hold_effective_s": round(h.effective_s, 1)}
    else:
        out |= {"valid": session.fsm.reps_valid, "attempted": session.fsm.reps_attempted,
                "card": shown_card(session)}
    if session.state in ("setup", "turn") and tick.setup is not None:
        from coach.app.setup_text import describe
        out["setup"] = [{"name": c.name, "status": c.status, "label": i18n.t(f"check.{c.name}"),
                         "hint": describe(c) if c.status == "fail" else ""}
                        for c in tick.setup.checks]
        out["setup_held_s"] = round(tick.setup.held_s, 1)
    if session.presc is not None and session.state == "prescribe":
        out["waiting_position"] = session.presc._t_in_pos is None
        out["knobs"] = [{"knob": k, "label": i18n.t(f"knob.{k}"),
                         "value": None if v is None else round(v, 2), "lo": lo, "hi": hi, "ok": ok}
                        for k, v, (lo, hi), ok in session.presc.live_values()]
    return out
