"""`python -m coach` 的主迴圈：來源 → Tier-1 管線 → 疊圖視窗（或 headless）。

兩種模式：
* 幾何檢視（W1）：沒有 --exercise。骨架、方位角、膝角、校準。
* 一組訓練（W2–W3）：--exercise squat|pushup|plank。架機檢核 → 計數（RepFSM）或計時（HoldFSM）
  → L0 偵測器（W3：棒式塌腰）→ 反射軌語音 → 自動錄檔 → 結束時問 RIR。

按鍵：
* c：3 秒站立校準（翻滾角、重力、參考肩寬比），結果存 data/calib/last_standing.json
* p：印出 Profiler（infer < 25 ms 是 W1 驗收條件）
* r：同時畫未濾波骨架（紅細線），截圖即為「濾波前後疊圖」
* m：鏡像開關（只影響顯示）    s：截圖    e / q / Esc：結束這一組（錄檔會正常收尾）
* l：切換語言（畫面與語音一起換）    a：聲音開關
* --log-csv：逐幀寫出方位角、膝角、面向向量…，給 tools/plot_trace.py 畫轉圈與 0/45/90 驗證
"""

from __future__ import annotations

import csv
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from coach.app.pipeline import CSV_COLUMNS, FrameState, Tier1Pipeline, csv_row
from coach.core.capabilities import PerceptionCapabilities
from coach.core.config import AppCfg, snapshot
from coach.core.paths import resolve_dir
from coach.core.profiler import PROF, FpsMeter
from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
from coach.geometry.calibration import Calibration

log = logging.getLogger("coach")


@dataclass
class RunSummary:
    frames: int = 0
    pose_ok: int = 0
    drops: int = 0
    wall_s: float = 0.0
    profiler: dict = field(default_factory=dict)
    calib_status: str = "none"
    session: dict | None = None
    recording_dir: str | None = None

    def as_dict(self) -> dict:
        return self.__dict__ | {"pose_ok_ratio": self.pose_ok / max(self.frames, 1)}


def build(cfg: AppCfg, realtime_synthetic: bool = True):
    from coach.plugins import load_all

    load_all()

    variation = None
    if cfg.session.variation and cfg.source.kind == "synthetic":
        from coach.catalog import load_catalog, synthetic_overrides
        spec = load_catalog()[cfg.session.variation].for_setup(cfg.session.side_only_squat)
        variation = synthetic_overrides(spec, cfg.source.synthetic)
    source = FRAME_SOURCES.build(cfg.source, seed=cfg.run.seed, realtime=realtime_synthetic,
                                 exercise=cfg.session.exercise, variation=variation)
    backend = POSE_BACKENDS.build(cfg.perception.tier1, models_dir=cfg.paths.models_dir)
    caps = PerceptionCapabilities.probe(backend)
    return source, backend, caps


def run(cfg: AppCfg, headless: bool = False, log_csv: Path | None = None,
        max_frames: int | None = None, calib_path: Path | None = None) -> RunSummary:
    from coach import i18n
    from coach.app import text

    i18n.set_lang(cfg.run.lang)
    if cfg.ui.font:
        text.set_font(cfg.ui.font)
    source, backend, caps = build(cfg, realtime_synthetic=not headless)
    print(caps.banner(cfg.engine.detectors))
    print(f"[source] {source.meta.name} {source.meta.width}x{source.meta.height} "
          f"@{source.meta.fps:.1f}fps  {getattr(source, 'actual', '')}")
    pipe = Tier1Pipeline(cfg, backend)

    data_dir = resolve_dir(cfg.paths.data_dir, "COACH_DATA_DIR")
    default_calib = data_dir / "calib" / "last_standing.json"
    if calib_path is not None:
        pipe.set_calibration(Calibration.load(calib_path))
        print(f"[calib] loaded {calib_path}")

    writer = None
    fh = None
    if log_csv is not None:
        log_csv.parent.mkdir(parents=True, exist_ok=True)
        fh = log_csv.open("w", newline="", encoding="utf-8")
        writer = csv.writer(fh)
        writer.writerow(CSV_COLUMNS)
        (log_csv.with_suffix(".config.json")).write_text(snapshot(cfg), encoding="utf-8")

    session, recorder, audio = None, None, None
    if cfg.session.exercise is not None:
        from coach.app.session import SetSession

        audio = make_audio(cfg, data_dir, headless)
        if cfg.recording.enabled:
            recorder = make_recorder(cfg, source, caps, pipe, data_dir, audio)
            print(f"[record] {recorder.dir}")
        session = SetSession(cfg, recorder=recorder)
        print(f"[session] exercise={cfg.session.exercise} view={cfg.session.view} "
              f"subject={cfg.session.subject_id} condition={cfg.session.condition} "
              f"detectors={sorted(session.detectors)}")

    cv2 = None
    if not headless:
        import cv2  # noqa: F811
        win = "coach (debug)"
        cv2.namedWindow(win, cv2.WINDOW_NORMAL)

    mirror = cfg.geometry.mirror_display
    show_raw = cfg.ui.show_raw
    fps_meter = FpsMeter()
    summ = RunSummary()
    cue_log: list[dict] = []
    flash_frames = 0
    last_idx = None
    prev_status = pipe.calib_status
    t_start = time.perf_counter()
    try:
        for raw in source:
            with PROF["frame"]:
                if last_idx is not None and raw.frame_idx > last_idx + 1:
                    summ.drops += raw.frame_idx - last_idx - 1
                last_idx = raw.frame_idx
                if session is not None:
                    backend.allow_relock(session.nothing_counted)
                st: FrameState = pipe.step(raw)
                summ.frames += 1
                summ.pose_ok += int(st.pose_raw.ok)
                fps = fps_meter.tick()
                roll = pipe.calibration.roll_deg if pipe.calibration else None
                tick = session.step(st, roll) if session is not None else None
                if tick is not None:
                    _print_events(tick)
                    if audio is not None:
                        with PROF["audio"]:
                            for c in tick.cues:
                                if audio.request(c) is not None and cfg.ui.flash_on_cue:
                                    flash_frames = 2
                            for e in audio.poll_events():
                                cue_log.append(e)
                                if recorder is not None:
                                    recorder.log_event(e)
                if writer is not None:
                    writer.writerow(csv_row(st, roll))
                if prev_status == "collecting" and pipe.calib_status != "collecting":
                    if pipe.calibration is not None and pipe.calib_status == "ok":
                        pipe.calibration.save(default_calib)
                        print(f"[calib] ok -> {default_calib}  {pipe.calibration.warnings}")
                    else:
                        print(f"[calib] {pipe.calib_status}")
                prev_status = pipe.calib_status

                if cv2 is not None:
                    from coach.app.overlay import (
                        draw_explanation,
                        draw_flash,
                        draw_session,
                        draw_status_line,
                        render,
                    )
                    with PROF["overlay"]:
                        img = render(st, fps, summ.drops, mirror, show_raw, roll)
                        if session is not None:
                            draw_session(img, session, tick, mirror, now=raw.ts)
                            draw_explanation(img, st, session, mirror)
                            draw_status_line(img, None if audio is None else not audio.muted,
                                             0 if audio is None else audio.bank().report.problems)
                        if flash_frames > 0:
                            draw_flash(img)
                            flash_frames -= 1
                    if cfg.ui.window_scale != 1.0:
                        img = cv2.resize(img, None, fx=cfg.ui.window_scale, fy=cfg.ui.window_scale)
                    with PROF["ui"]:
                        cv2.imshow(win, img)
                        k = cv2.waitKey(1) & 0xFF
                    if k in (ord("q"), 27, ord("e")):
                        break
                    if k == ord("p"):
                        print(PROF.report())
                    if k == ord("c"):
                        pipe.start_calibration(raw.ts)
                        print("[calib] stand still, facing the camera, arms relaxed ...")
                    if k == ord("r"):
                        show_raw = not show_raw
                    if k == ord("m"):
                        mirror = not mirror
                    if k == ord("l"):
                        lang = i18n.toggle()
                        if audio is not None:
                            audio.set_lang(lang)
                            print(audio.bank().report.short())
                        print(f"[lang] {lang}")
                    if k == ord("a") and audio is not None:
                        audio.muted = not audio.muted
                        print(f"[audio] {'muted' if audio.muted else 'on'}")
                    if k == ord("s"):
                        out = data_dir / "screens" / f"{time.strftime('%Y%m%d_%H%M%S')}.png"
                        out.parent.mkdir(parents=True, exist_ok=True)
                        cv2.imwrite(str(out), img)
                        print(f"[screen] {out}")
            if max_frames is not None and summ.frames >= max_frames:
                break
    finally:
        summ.wall_s = time.perf_counter() - t_start
        summ.profiler = PROF.as_dict()
        summ.calib_status = pipe.calib_status
        source.close()
        backend.close()
        if fh is not None:
            fh.close()
        if cv2 is not None:
            cv2.destroyAllWindows()
        if audio is not None:
            time.sleep(0.05)
            for e in audio.poll_events():
                cue_log.append(e)
                if recorder is not None:
                    recorder.log_event(e)
            audio.stop()
        if session is not None:
            summ.session = session.summary().as_dict()
            summ.session["audio"] = audio_stats(cue_log)
        if recorder is not None:
            recorder.finalize({"summary": summ.session,
                               "calibration": _calib_dict(pipe),
                               "camera_drops": summ.drops})
            summ.recording_dir = str(recorder.dir)
            if cfg.recording.ask_rir and not headless:
                ask_post_set(recorder)
    out = summ.as_dict()
    if out.get("session"):
        out["session"] = {k: v for k, v in out["session"].items() if k != "reps"}
    print(json.dumps(out, indent=2, default=str))
    return summ


def _print_events(tick) -> None:
    for e in tick.events:
        if e.kind == "rep":
            r = e.rep
            print(f"[rep {r.index}] {'VALID' if r.valid else 'INVALID'} "
                  f"{','.join(r.reasons)} min={r.rom_min:.0f} "
                  f"ecc={r.ecc_s:.2f}s pause={r.pause_s:.2f}s con={r.con_s:.2f}s")
        elif e.kind == "phase" and e.phase_from == "SETUP_CHECK":
            fv = tick.frozen_view
            print(f"[setup] passed at t={e.t:.1f}s; view frozen at "
                  f"{fv.phi if fv else float('nan'):.0f} deg -> {e.phase_to}")
        elif e.kind == "phase" and e.phase_to == "TURN":
            print(f"[prescription] stance measured; turn side-on to the camera (t={e.t:.1f}s)")
        elif e.kind == "phase" and e.phase_from == "TURN":
            fv = tick.frozen_view
            print(f"[setup] counting view frozen at {fv.phi if fv else float('nan'):.0f} deg "
                  f"(t={e.t:.1f}s)")
        elif e.kind == "prescription_start":
            ks = ", ".join(f"{k['knob']}{k['expect']}" for k in e.info["knobs"])
            print(f"[prescription] {e.info['variation']} slow={e.info['slow_eccentric']}  {ks}")
        elif e.kind == "prescription_cue":
            print(f"[prescription] fix {e.info['knob']} -> {e.info['cue']} (t={e.t:.1f}s)")
        elif e.kind == "prescription_ready":
            i = e.info
            print(f"[prescription] ready ok={i['ok']} timeout={i['timeout']} at t={e.t:.1f}s")
        elif e.kind == "knob_check":
            i = e.info
            v = "n/a" if i["value"] is None else f"{i['value']:.2f}"
            tag = f"rep {i['rep']}" if "rep" in i else i["phase"]
            ok = {True: "OK", False: "MISS", None: "UNDETERMINED"}[i["ok"]]
            print(f"[knob] {tag:7s} {i['knob']:8s} {v:>7s} expect={i['expect']} {ok} ({i['mode']})")
        elif e.kind == "variation_mismatch":
            print(f"[prescription] {e.info['knob']} off for consecutive reps -> {e.info['cue']}")
        elif e.kind == "hold_break":
            print(f"[hold] break #{e.info['index']} {e.info['reason']} at t={e.info['t_start']:.1f}s")
        elif e.kind == "phase" and e.phase_to in ("HOLD", "BROKEN") and e.phase_from == "SETUP":
            print(f"[hold] started at t={e.t:.1f}s")
        elif e.kind == "detection":
            d = e.info
            print(f"[detect] {d['code']} {d['level']} value={d['value']:.1f} thr={d['threshold']:.1f} "
                  f"view={d['view_mode']} confirm={1000 * (d['t_confirm'] - d['t_onset']):.0f}ms")


def make_audio(cfg: AppCfg, data_dir: Path, headless: bool):
    """組一個 AudioEngine。headless（測試、批次重播）或 audio.enabled=false → null backend：
    不碰音效卡，但「本來會播哪一句」的事件照樣寫進錄檔（延遲拆解、回歸測試都需要）。"""
    from coach.audio.engine import AudioEngine

    silent = headless or not cfg.audio.enabled
    acfg = cfg.audio.model_copy(update={"backend": "null"}) if silent else cfg.audio
    try:
        eng = AudioEngine(acfg, data_dir, cfg.run.lang).start()
    except Exception as e:                                     # noqa: BLE001
        print(f"[audio] cannot open output device ({e.__class__.__name__}: {e}); continuing silent")
        eng = AudioEngine(cfg.audio.model_copy(update={"backend": "null"}), data_dir,
                          cfg.run.lang).start()
    print(eng.describe())
    rep = eng.bank().report
    print(rep.short())
    print(f"[audio] cognitive cues with voice: {eng.bank().cognitive_loaded} "
          f"(others = beep; synthesize with tools/synth_cues.py --scope all)")
    if rep.problems:
        print("        → build the voice cache: uv run python tools/synth_cues.py --lang all "
              "(see docs/runbook_w3.md T3.4)")
    return eng


def audio_stats(cue_log: list[dict]) -> dict:
    """內部延遲拆解（T3.6）：幀時間 → 決策 → request → 第一個樣本寫進驅動 → 驅動回報的 DAC 延遲。"""
    import numpy as np

    played = [e for e in cue_log if e.get("outcome") in ("played", "null") and e.get("t_first_write")]
    out: dict = {"cues": len(cue_log), "played": len(played),
                 "by_outcome": {}}
    for e in cue_log:
        out["by_outcome"][e["outcome"]] = out["by_outcome"].get(e["outcome"], 0) + 1
    if played:
        def ms(a, b):
            return [1000 * (e[b] - e[a]) for e in played if e.get(a) is not None and e.get(b) is not None]

        def p50(xs):
            return round(float(np.median(xs)), 1) if xs else None

        out["p50_ms"] = {"decide_to_request": p50(ms("t_decided", "t_request")),
                         "request_to_first_write": p50(ms("t_request", "t_first_write")),
                         "dac_delay": p50([1000 * e["dac_delay_s"] for e in played
                                           if e.get("dac_delay_s") is not None])}
    return out


def _calib_dict(pipe) -> dict | None:
    from dataclasses import asdict

    return asdict(pipe.calibration) if pipe.calibration is not None else None


def make_recorder(cfg: AppCfg, source, caps, pipe, data_dir: Path, audio=None):
    from coach.core.version import app_version
    from coach.recording.recorder import SessionRecorder, session_dir_name

    s = cfg.session
    out = data_dir / cfg.recording.dir_name / session_dir_name(s.subject_id, s.exercise, s.view)
    meta = {
        "app_version": app_version(),
        "session": s.model_dump(mode="json"),
        "source": {"name": source.meta.name, "fps": source.meta.fps,
                   "width": source.meta.width, "height": source.meta.height,
                   "camera": getattr(source, "actual", None)},
        "perception_caps": sorted(caps.available),
        "calibration_at_start": _calib_dict(pipe),
        "config_snapshot": json.loads(snapshot(cfg)),
        "lang": cfg.run.lang,
        "audio": None if audio is None else {
            "device": audio.describe(), "bank_engine": audio.bank().report.engine,
            "bank_problems": audio.bank().report.problems},
        "rir": None,                         # 結束時詢問；事後補請用 tools/session_meta.py（會標記 late）
        "spontaneous_decline_last3": None,   # 裁決 8：標準組最後 3 下是否自發衰退（y/n）
    }
    return SessionRecorder(out, meta, fps=source.meta.fps, save_video=cfg.recording.save_video,
                           fourcc=cfg.recording.video_fourcc, queue_size=cfg.recording.queue_size)


def ask_post_set(recorder) -> None:
    """結束時在終端機問：自評 RIR、組末自發衰退、備註。這三個欄位事後補不回來。"""
    print("\n--- post-set questions (Enter = skip) ---")
    try:
        rir = input("Self-rated RIR / reps in reserve (0-5): ").strip()
        dec = input("Spontaneous form decline in the last 3 reps? (y/n): ").strip().lower()
        note = input("Notes: ").strip()
    except EOFError:
        return
    upd: dict = {}
    if rir.isdigit():
        upd["rir"] = int(rir)
    if dec in ("y", "n"):
        upd["spontaneous_decline_last3"] = dec == "y"
    if note:
        upd["notes_post"] = note
    if upd:
        recorder.update_meta(**upd)
        print(f"[record] meta updated: {upd}")
