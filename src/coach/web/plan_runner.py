"""整場課表的執行（v4 A2；docs/v4/E05 §2.2）。

流程由這裡的一條執行緒推進，瀏覽器與手機只顯示、不計時：

    set   ──達標／使用者結束這組──►  rest  ──倒數完／跳過──►  set …  ──最後一組──►  done
     │                                                                （使用者結束整場 → done）
     └─ 引擎出錯、鏡頭打不開、伺服器重開 ──►  paused：等使用者按「繼續」，從同一組重來

* 狀態在每次轉換「之前」就寫進 plans/run.json，所以當機後知道是哪一組沒做完。
* 每個按鈕都帶著畫面上那一步的編號 `step`；重複按、舊分頁送來的請求編號對不上，直接忽略。
* 休息結束只是開始下一組的架機檢核：人不在畫面內就停在那裡等，不會算成完成。
* 伺服器重開後不會自己打開鏡頭，一定要有人按「繼續」。
"""

from __future__ import annotations

import logging
import math
import threading
import time
from collections.abc import Callable
from datetime import datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from coach import i18n
from coach.app.engine_service import EngineFull
from coach.recording.recorder import write_json_atomic
from coach.web.plans import Item, card_name, item_problem

log = logging.getLogger("coach.plan")
Source = Literal["camera", "remote", "synthetic"]
SYNTHETIC_S = 600               # 合成來源要夠長，才會由「達標」而不是「影格用完」結束
VOICE_LEAD_S = 3.0              # 休息結束前這麼久說「準備下一組」
VOICE_MAX_S = 6.0               # 組與組之間的語音最多等這麼久


class SetResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: int
    set: int
    card: str
    end: Literal["target", "stopped", "session_ended", "interrupted"]
    sid: str | None = None                       # 錄檔資料夾；合成來源沒有錄檔
    valid: int = 0
    attempted: int = 0
    hold_s: float | None = None
    reasons: dict[str, int] = {}
    started: str
    ended: str


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_ver: Literal[1] = 1
    id: str
    plan_id: str
    weekday: str
    source: Source
    created: str
    ended: str | None = None
    status: Literal["active", "completed", "ended"] = "active"
    phase: Literal["set", "rest", "paused", "done"] = "set"
    item: int = Field(0, ge=0)                   # 正在做，或休息之後要做的那一組
    set: int = Field(0, ge=0)
    rest_until: float | None = None              # Unix 時間：重開後才算得出還剩多久
    set_started: str | None = None
    items: list[Item] = Field(min_length=1)
    sets: list[SetResult] = []


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class PlanRunner:
    def __init__(self, svc, catalog: Callable):
        self.svc = svc
        self.catalog = catalog
        self.dir = svc.plans_dir
        self.path = self.dir / "run.json"
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._intent: str | None = None          # 使用者要結束這組／整場，或伺服器要關
        self._sid: str | None = None             # 這一組真的開始了才有
        self._note = ""                          # 目前在等什麼（i18n key）
        self.run = self._load()
        svc.plan_event = self.current

    # ─────────────── 狀態檔 ───────────────
    def _load(self) -> Run | None:
        if not self.path.is_file():
            return None
        try:
            run = Run.model_validate_json(self.path.read_text(encoding="utf-8"))
            cat = self.catalog()
            bad = next(filter(None, (item_problem(i, cat) for i in run.items)), None)
            if not bad and run.status == "active" and not (run.item < len(run.items)
                                                           and run.set < run.items[run.item].sets):
                bad = "position outside the plan"
        except (OSError, ValidationError, UnicodeDecodeError) as e:
            bad = str(e)
        if bad:
            log.warning("Ignoring unusable plans/run.json: %s", bad)
            return None
        if run.status == "active":
            # 只改記憶體，按「繼續」才寫檔：同一台電腦不小心開了第二個伺服器時，不會動到正在跑的那一場
            if run.phase == "set" and run.set_started:
                self._record(run, "interrupted", None)
            run.phase = "paused"
        return run

    def _save(self) -> None:
        """存不進去（磁碟滿、檔案被鎖住）也不中斷訓練：記憶體裡的狀態才是準的，下一次轉換會整份重寫。"""
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.path, self.run.model_dump())
        except OSError:
            log.exception("could not save plans/run.json")

    @staticmethod
    def _record(run: Run, end: str, summ: dict | None) -> None:
        s = summ or {}
        run.sets.append(SetResult(
            item=run.item, set=run.set, card=run.items[run.item].card, end=end,
            sid=s.get("session_id") if s.get("recording_dir") else None,
            valid=s.get("reps_valid", 0), attempted=s.get("reps_attempted", 0),
            hold_s=round(s["hold"]["effective_s"], 1) if s.get("hold") else None,
            reasons=s.get("invalid_reasons") or (s.get("hold") or {}).get("break_reasons") or {}, started=run.set_started or run.created, ended=_now()))
        run.set_started = None

    # ─────────────── 查詢 ───────────────
    @property
    def running(self) -> bool:
        """正在自動進行（做組或休息）；這時不接受另外開始一組。"""
        return self.run is not None and self.run.status == "active" and self.run.phase != "paused"

    @property
    def unfinished(self) -> bool:
        return self.run is not None and self.run.status == "active"

    @property
    def step(self) -> int:
        """每做完（或中斷）一組就加一；按鈕帶著它，過期的請求才認得出來。"""
        return len(self.run.sets) if self.run else -1

    def snapshot(self) -> dict | None:
        """給頁面與手機的 plan 事件。文字都在這裡翻好；不含路徑與錄檔編號。"""
        with self._lock:
            run = self.run
            if run is None:
                return None
            cat = self.catalog()
            out = {"type": "plan", "status": run.status, "phase": run.phase, "step": self.step,
                   "note": i18n.t(self._note) if self._note else "", "last": self._last_text(run, cat)}
            if run.status == "active":
                it = run.items[run.item]
                out |= {"card": it.card, "name": card_name(cat, it.card), "ready": i18n.t(f"ready.{it.card}"),
                        "goal": i18n.t(f"plan.goal.{it.unit}", n=it.target),
                        "where": i18n.t("plan.where", item=run.item + 1, items=len(run.items),
                                        set=run.set + 1, sets=it.sets)}
            if run.phase == "rest":
                out["rest_left_s"] = math.ceil(self._rest_left())
            return out

    def current(self) -> dict | None:
        """剛連上（或重連）的頁面與手機要看到的狀態；做完的、或正在自由練習時沒有。"""
        with self._lock:
            return self.snapshot() if self.running or (self.unfinished and not self.svc.running) else None

    def results(self) -> list[dict]:
        """每一組的結果（/rest 頁）。"""
        cat = self.catalog()
        return [{"name": card_name(cat, r.card), "end": r.end, "set": r.set + 1,
                 "text": self._result_text(r)} for r in (self.run.sets if self.run else [])]

    def _result_text(self, r: SetResult) -> str:
        it = self.run.items[r.item]
        text = (i18n.t("plan.result.seconds", n=round(r.hold_s or 0), target=it.target)
                if it.unit == "seconds" else i18n.t("plan.result.reps", n=r.valid, target=it.target))
        if r.reasons:
            code, n = max(r.reasons.items(), key=lambda x: x[1])
            text += i18n.t("joint.sep") + i18n.t("plan.result.reason", n=n, reason=i18n.reason(code, self.catalog()[r.card].exercise))
        return text

    def _last_text(self, run: Run, cat) -> str:
        r = next((r for r in reversed(run.sets) if r.end != "interrupted"), None)
        return "" if r is None else f"{card_name(cat, r.card)}: {self._result_text(r)}"

    def _rest_left(self) -> float:
        """系統時鐘被調整時，也不會超過這一組原本的休息時間。"""
        prev = self.run.sets[-1]
        most = self.run.items[prev.item].rest_s
        return min(max(0.0, (self.run.rest_until or 0) - time.time()), most)

    def _publish(self) -> None:
        ev = self.snapshot()
        if ev is not None:
            self.svc.publish(ev)

    # ─────────────── 使用者的動作（都可以重複呼叫）───────────────
    def start(self, plan_id: str, weekday: str, items: list[Item], source: str) -> bool:
        """開始新的一場。已經有沒做完的一場就不動它，回傳 False。"""
        with self._lock:
            if self.unfinished or self.svc.running:
                return False
            if self.path.is_file():              # 上一場留底，不直接覆蓋
                try:
                    old = self.run.id if self.run else f"unreadable_{time.strftime('%Y%m%d_%H%M%S')}"
                    (self.dir / "runs").mkdir(parents=True, exist_ok=True)
                    self.path.replace(self.dir / "runs" / f"{old}.json")
                except OSError as e:
                    log.warning("could not archive the previous run: %s", e)
            self.run = Run(id=datetime.now().strftime("%Y%m%d_%H%M%S_%f"), plan_id=plan_id, weekday=weekday,
                           source=source, created=_now(), items=items)
            self._spawn()
            return True

    def resume(self) -> bool:
        with self._lock:
            if not self.unfinished or self.run.phase != "paused" or self.svc.running:
                return False
            # 休息到一半重開：還沒休息完就接著休息
            self.run.phase = "rest" if self.run.sets and self.run.rest_until and self._rest_left() > 0 else "set"
            self._spawn()
            return True

    def _spawn(self) -> None:
        self._intent, self._note = None, ""
        self._wake.clear()
        self._save()
        self._thread = threading.Thread(target=self._main, args=(self.run,), name="plan", daemon=True)
        self._thread.start()

    def skip_rest(self, step: int) -> bool:
        with self._lock:
            if not self.running or self.run.phase != "rest" or step != self.step:
                return False
            self.run.rest_until = 0.0
            self._wake.set()
            return True

    def stop_set(self, step: int | None = None) -> bool:
        """提早結束這一組，接著休息、做下一組。"""
        with self._lock:
            if not self.running or self.run.phase != "set" or step not in (None, self.step):
                return False
            self._intent = self._intent or "stopped"
            self.svc.stop(wait=False)
            return True

    def end(self) -> bool:
        """結束整場。"""
        with self._lock:
            if not self.unfinished:
                return False
            if self.run.phase != "set":
                self._finish("ended")
            else:
                self._intent = "session_ended"
                self.svc.stop(wait=False)
            self._wake.set()
        self._join()
        return True

    def shutdown(self) -> None:
        """伺服器要關：做到一半的那組記成中斷，下次從它繼續。休息中就讓檔案停在 rest。"""
        with self._lock:
            if self.running:
                self._intent = "interrupted"
                self.svc.stop(wait=False)
                self._wake.set()
        self._join()

    def _join(self) -> None:
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout=15)

    # ─────────────── 執行緒 ───────────────
    def _main(self, run: Run) -> None:
        i18n.follow(self.svc.own)                                  # 新執行緒不會繼承語言
        try:
            self._publish()
            while run.status == "active" and run.phase in ("set", "rest"):
                if not (self._rest(run) if run.phase == "rest" else self._one_set(run)):
                    return
        except Exception:                                          # noqa: BLE001
            log.exception("plan runner stopped")
            with self._lock:
                if run.status == "active":
                    run.phase, self._note = "paused", "web.error.engine"
                    self._save()
            self._publish()

    def _finish(self, status: str) -> None:
        self.run.status, self.run.phase, self.run.ended = status, "done", _now()
        self.run.rest_until = None
        self._note = ""
        if status == "completed" and self.svc.xp is not None:        # XP1：整份做完的加成，一場只給一次
            self.svc.xp.add_plan(self.run.id, [s.sid for s in self.run.sets if s.sid])
        self._save()
        self._publish()

    def _one_set(self, run: Run) -> bool:
        if not self._begin(run):
            return False
        summ = self.svc.wait() if self._sid else None            # 沒有真的開始就不要拿到上一組的結果
        with self._lock:
            reached = bool((summ or {}).get("target", {}).get("reached")) and not (summ or {}).get("interrupted")
            self._record(run, "target" if reached else self._intent or "interrupted", summ)
            intent, self._note = self._intent, ""
            closing = intent == "interrupted"                    # 伺服器要關：意圖留著，不可以接著開始下一組
            if not closing:
                self._intent = None
            if intent == "session_ended":
                self._finish("ended")
                return False
            if not reached and intent != "stopped":              # 出錯、鏡頭打不開、伺服器要關
                run.phase = "paused"
                if intent is None:
                    self._note = "plan.interrupted"
                self._save()
                self._publish()
                return False
            rest = run.items[run.item].rest_s
            run.set += 1
            if run.set >= run.items[run.item].sets:
                run.item, run.set = run.item + 1, 0
            if run.item >= len(run.items):
                run.item, run.set = len(run.items) - 1, run.items[-1].sets - 1
                self._finish("completed")
            else:
                run.phase = "rest" if rest > 0 else "set"
                run.rest_until = time.time() + rest if rest > 0 else None
                self._save()
                self._publish()
                return not closing
        if not closing:
            self._drain(self._speak("cue_session_done"))
        return False

    def _begin(self, run: Run) -> bool:
        """開始這一組。AI 正在用顯示卡時等它做完。False = 伺服器要關或引擎開不起來。"""
        from coach.web.coach_analysis import start_without_analysis

        self._sid = None
        while True:
            with self._lock:
                if self._intent:                                 # 還沒開始就被結束
                    return True
                if run.set_started is None:
                    run.set_started = _now()
                    self._save()
                it = run.items[run.item]
                spec = self.catalog()[it.card]
                goal = "target_hold_s" if it.unit == "seconds" else "target_reps"
                cli = [f"session.{goal}={it.target}"]
                if spec.exercise == "squat" and spec.two_stage:
                    cli.append("session.side_only_squat=true")   # 與動作頁的預設相同
                if run.source == "synthetic":
                    cli.append(f"source.synthetic.seconds={SYNTHETIC_S}")
                try:
                    if self.svc.running:
                        raise HTTPException(409)
                    if run.source == "remote" and not self.svc.cfg.features.phone_camera:
                        run.phase, run.set_started, self._note = "paused", None, "plan.phone_off"
                        self._save()
                        self._publish()
                        return False
                    self._sid = start_without_analysis(self.svc, it.card, lang=i18n.get_lang(),
                                                       source=run.source, extra_cli=cli)
                    if self._note:
                        self._note = ""
                        self._publish()
                    return True
                except HTTPException as e:
                    if isinstance(e.__cause__, EngineFull):      # 鏡頭換別人用了：不要一直重試，等使用者按繼續
                        run.phase, run.set_started, self._note = "paused", None, "cloud.full" if self.svc.cfg.cloud.enabled else "player.full"
                        self._save()
                        self._publish()
                        return False
                    if self._note != "plan.busy":
                        self._note = "plan.busy"
                        self._publish()
            self._wake.wait(0.5)
            self._wake.clear()

    def _rest(self, run: Run) -> bool:
        voice, shown = None, None
        try:
            while True:
                with self._lock:
                    if self._intent or run.phase != "rest":       # 伺服器要關（檔案停在 rest）／整場已結束
                        return False
                    left = self._rest_left()
                    if left <= 0:
                        run.phase, run.rest_until = "set", None
                        self._save()
                        break
                if math.ceil(left) != shown:
                    shown = math.ceil(left)
                    self._publish()
                if voice is None and left <= VOICE_LEAD_S:
                    voice = self._speak("cue_rest_over")
                self._wake.wait(min(0.2, left))
                self._wake.clear()
            self._publish()
            return True
        finally:
            self._drain(voice, run)

    # ─────────────── 組與組之間的語音 ───────────────
    def _speak(self, cue_id: str):
        """這時沒有引擎在跑，所以自己開一次音效裝置。開不起來就不出聲，流程照走。"""
        from coach.app.live import make_audio
        from coach.app.session import CueRequest
        from coach.core.config import load_config

        try:
            cfg = load_config(profile=self.svc.profile,
                              cli=[*self.svc.base_cli, f"run.lang={i18n.get_lang()}"])
            audio = make_audio(cfg, self.svc.data_dir, headless=not self.svc.audible(self.run.source))
            now = time.perf_counter()
            audio.request(CueRequest(cue_id, "cognitive", "PLAN", now, now))
        except Exception:                                          # noqa: BLE001
            log.exception("could not play %s", cue_id)
            return None
        self.svc.publish({"type": "cue", "cue_id": cue_id, "level": "cognitive", "text": i18n.cue_text(cue_id)})
        return audio

    def _drain(self, audio, run: Run | None = None) -> None:
        """放開音效裝置：等這一句播完，但有上限；使用者結束整場或伺服器要關就不等。"""
        if audio is None:
            return
        end = time.monotonic() + VOICE_MAX_S
        while (audio.busy and time.monotonic() < end and not self._intent
               and (run is None or run.status == "active")):
            time.sleep(0.02)
        audio.stop()
