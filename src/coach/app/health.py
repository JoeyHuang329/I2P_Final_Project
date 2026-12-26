"""開機自檢（v1 程式碼包 B；02 §8、06 T10.6）：/health 與首頁共用。

每一項回傳 {id, ok, level, detail, fix}：
    level = "error"（Demo 前必須解決）| "warn"（可以跑，但效果打折）| "info"
fix 是 i18n 鍵（web.fix.<id>），首頁顯示中文修復步驟。

鏡頭檢查會真的開一次鏡頭（MSMF 約 1 秒），所以只在 probe_camera=True 時做；
一組正在進行時不碰鏡頭，直接回報「使用中」。
"""

from __future__ import annotations

import json
import time
from pathlib import Path


def _item(id_: str, ok: bool, detail: str = "", level: str = "error") -> dict:
    return {"id": id_, "ok": bool(ok), "level": "ok" if ok else level, "detail": detail,
            "fix": f"web.fix.{id_}"}


def check_catalog() -> tuple[dict, object | None]:
    try:
        from coach.kb import load_catalog_with_knowledge
        cat = load_catalog_with_knowledge()
    except Exception as e:                                         # noqa: BLE001
        return _item("catalog", False, f"{e.__class__.__name__}: {str(e)[:300]}"), None
    return _item("catalog", True, f"{len(cat)} cards"), cat


def check_knowledge(cat) -> dict:
    if cat is None:
        return _item("knowledge", False, "catalog failed")
    rep = cat.knowledge_report
    statuses = [s.review_status for s in cat.values()]
    missing = [k for k, s in cat.items() if not s.names]
    detail = (f"packs={rep.packs} reviewed={statuses.count('reviewed')} "
              f"draft={statuses.count('draft')} pending={statuses.count('pending')}")
    if missing:
        return _item("knowledge", False, detail + f" no knowledge: {missing}")
    if statuses.count("pending"):
        return _item("knowledge", False, detail, level="warn")
    return _item("knowledge", True, detail)


def check_assets(cat) -> dict:
    from coach.build import GENERATED_DIR, inputs_hash

    if cat is None:
        return _item("assets", False, "catalog failed")
    need = [GENERATED_DIR / "muscles" / f"{c}_{v}.png" for c in cat for v in ("front", "back")]
    need += [GENERATED_DIR / "mannequin" / f"{c}.gif" for c in cat]
    missing = [p.name for p in need if not p.exists()]
    if missing:
        return _item("assets", False, f"missing {len(missing)}: {missing[:4]}")
    man = GENERATED_DIR / "manifest.json"
    try:
        stale = not man.exists() or json.loads(man.read_text("utf-8")).get("inputs_hash") != inputs_hash()
    except (OSError, ValueError, AttributeError):
        stale = True
    if stale:
        return _item("assets", False, "images are older than catalog/knowledge (rebuild)", level="warn")
    return _item("assets", True, f"{len(need)} files")


def check_voice(cfg, data_dir: Path) -> dict:
    from coach import i18n
    from coach.audio.bank import cache_dir, verify

    total_cog = sum(1 for v in i18n.cues("zh_TW").values() if v.get("track") == "cognitive")
    parts, bad = [], False
    for lang in ("zh_TW", "en"):
        d = cache_dir(data_dir, cfg.audio, lang)
        rep = verify(d, lang)
        cog = sum(1 for c, v in i18n.cues(lang).items() if v.get("track") == "cognitive"
                  and (d / f"{c}.wav").exists())
        parts.append(f"{lang}: reflex {len(rep.ok)} ok/{len(rep.missing)} missing, "
                     f"cognitive {cog}/{total_cog}")
        bad |= bool(rep.missing or rep.corrupt)
        if cog < total_cog:
            parts[-1] += " (rest = beep)"
    return _item("voice", not bad, "; ".join(parts))


def check_model(cfg) -> dict:
    if cfg.perception.tier1.backend != "mediapipe":
        return _item("model", True, f"backend={cfg.perception.tier1.backend}")
    try:
        from coach.core.paths import resolve_dir
        from coach.perception.models import resolve_pose_model
        p = resolve_pose_model(resolve_dir(cfg.paths.models_dir, "COACH_MODELS_DIR"),
                               cfg.perception.tier1.model)
        return _item("model", True, p.name)
    except Exception as e:                                         # noqa: BLE001
        return _item("model", False, f"{e.__class__.__name__}: {e}")


def check_camera(cfg, in_use: bool, probe: bool) -> dict:
    if cfg.source.kind != "camera":
        return {**_item("camera", True, "web.check.skipped"), "level": "info"}
    if in_use:
        return {**_item("camera", True, "web.check.in_use"), "level": "info"}
    if not probe:
        return {**_item("camera", True, "not probed"), "level": "info"}
    try:
        from coach.source.camera import open_camera, quiet_opencv
        with quiet_opencv():
            cap, att, _ = open_camera(cfg.source.camera)
        cap.release()
        return _item("camera", True, f"index={att.index} api={att.api} {att.width}x{att.height}"
                                     f"@{att.fps:.0f}")
    except Exception as e:                                         # noqa: BLE001
        return _item("camera", False, f"{e.__class__.__name__}: {str(e)[:200]}")


def check_calibration(calib_path: Path) -> dict:
    if not calib_path.exists():
        return _item("calibration", False, "none", level="warn")
    age_h = (time.time() - calib_path.stat().st_mtime) / 3600
    return {**_item("calibration", True, time.strftime("%Y-%m-%d %H:%M",
                                                         time.localtime(calib_path.stat().st_mtime))),
            "age_h": round(age_h, 1)}


def check_font() -> dict:
    from coach.app import text

    p = text.font_path()
    return _item("font", bool(p), str(p or "none"), level="warn")


def check_data(data_dir: Path) -> dict:
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        t = data_dir / ".write_test"
        t.write_text("ok", encoding="utf-8")
        t.unlink()
        return _item("data", True, str(data_dir))
    except OSError as e:
        return _item("data", False, f"{data_dir}: {e}")


def run_health(cfg, data_dir: Path, calib_path: Path, in_use: bool = False,
               probe_camera: bool = False) -> dict:
    c_cat, cat = check_catalog()
    items = [c_cat, check_knowledge(cat), check_assets(cat), check_voice(cfg, data_dir),
             check_model(cfg), check_camera(cfg, in_use, probe_camera), check_calibration(calib_path),
             check_font(), check_data(data_dir)]
    errors = [i["id"] for i in items if i["level"] == "error"]
    warns = [i["id"] for i in items if i["level"] == "warn"]
    return {"ok": not errors, "errors": errors, "warnings": warns, "checks": items,
            "profile": cfg.run.profile, "source": cfg.source.kind, "time": time.time()}
