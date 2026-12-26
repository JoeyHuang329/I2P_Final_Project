"""用預設設定執行時，行為和 v4-night-base 相同（docs/v4/E16 §1 第 7 條）。

tests/data/defaults_v4_night_base.json 是在 v4-night-base 上錄下來的：每一頁的按鈕、連結、欄位，事件的種類與欄位，
結算摘要與產生的檔案。之後加的功能都有開關而且預設關，所以這裡不可以多出任何東西。
重錄：在要當基準的版本上執行 `uv run python tests/test_defaults_unchanged.py`。
"""

from __future__ import annotations

import json
import os
import queue
import re
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web.app import create_app

BASE = Path(__file__).parent / "data" / "defaults_v4_night_base.json"
PAGES = ["/", *(f"/exercise/{e}" for e in ("pushup", "squat", "plank", "burpee", "leg_raise", "jack")),
         "/variation/sq_std", "/variation/pl_std", "/variation/jj_step", "/live", "/rest", "/planner", "/insights", "/cam"]
SID = re.compile(r"\d{8}_\d{6}_\d+")


def controls(html: str) -> list[str]:
    """頁面上看得到、按得到的東西：id、欄位、連結、表單、腳本。"""
    html = re.sub(r"<!--.*?-->", "", html, flags=re.S)
    found = re.findall(r"<(\w+)\b([^>]*)>", html)
    out = Counter()
    for tag, attrs in found:
        for k, v in re.findall(r'\b(id|name|href|action|src|value|data-[\w-]+)="([^"]*)"', attrs):
            if k in ("id", "name", "href", "action", "src") or (tag == "button" and k == "value"):
                out[f"{tag} {k}={SID.sub('SID', v)}"] += 1
    return sorted(f"{k} x{n}" for k, n in out.items())


def routes(app) -> list:
    """全部路由，包含 include_router 進來的（新版 FastAPI 把它們包在一層物件裡）。"""
    out, todo = [], list(app.routes)
    while todo:
        r = todo.pop()
        inner = getattr(r, "original_router", None)
        if inner is not None:
            todo += inner.routes
        else:
            out.append(r)
    return out


def note(seen: dict, events: list[dict]) -> None:
    """每種事件出現過的欄位。"""
    for e in events:
        seen.setdefault(e["type"], set()).update(e)


def drain(q) -> list[dict]:
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def files(root: Path) -> list[str]:
    return sorted({SID.sub("SID", re.sub(r"\d{8}_\d{6}", "TIME", p.relative_to(root).as_posix())) for p in root.rglob("*") if p.is_file()})


def observe(data: Path) -> dict:
    from coach.web.plans import Item
    i18n.set_lang("zh_TW")
    svc = EngineService(profile="synthetic", audio=False, realtime=False,
                        cli=["web.synthetic_seconds=9", "recording.enabled=true", "recording.save_video=false"])
    app = create_app(svc)
    out: dict = {"routes": sorted({r.path for r in routes(app)}), "pages": {}, "status": {}}
    with TestClient(app, base_url="http://127.0.0.1", follow_redirects=False) as c:
        def look(name, url):
            r = c.get(url)
            out["status"][name] = [r.status_code, SID.sub("SID", r.headers.get("location", ""))]
            out["pages"][name] = controls(r.text) if r.status_code == 200 else []
        for lang in i18n.LANGS:
            i18n.set_lang(lang)
            for p in PAGES:
                look(f"{lang} {p}", p)
        i18n.set_lang("zh_TW")
        seen, summary = {}, {}
        for card, battle in (("sq_std", 0), ("pl_std", 0), ("sq_std", 2)):
            q = svc.subscribe()
            svc.start(card, source="synthetic", battle_level=battle, extra_cli=["session.side_only_squat=true"])
            s = svc.wait(60)
            note(seen, drain(q))
            svc.unsubscribe(q)
            summary |= dict.fromkeys(s, 0)
            look(f"summary {card} {battle}", f"/summary/{svc.current_id}")
        # 一場兩組的課表：做到目標就停，休息，做完
        runner, q = app.state.runner, svc.subscribe()
        menu = [Item(card="sq_std", sets=1, target=2, unit="reps", rest_s=30), Item(card="pl_std", sets=1, target=2, unit="seconds", rest_s=0)]
        assert runner.start("p1", "sunday", menu, "synthetic")
        end = time.monotonic() + 60
        while runner.run.phase != "rest":
            assert time.monotonic() < end
            time.sleep(.02)
        look("plan rest", "/rest")
        first = runner.run.sets[0]
        out["plan"] = {"valid": first.valid, "end": first.end}
        runner.skip_rest(runner.step)
        while runner.running:
            assert time.monotonic() < end
            time.sleep(.02)
        runner._join()
        look("plan done", "/rest")
        note(seen, drain(q))
        out["plan_file"] = sorted(json.loads(runner.path.read_text("utf-8")))
        runner.shutdown()
    svc.stop()
    return out | {"events": {k: sorted(v) for k, v in sorted(seen.items())}, "summary": sorted(summary), "files": files(data)}


@pytest.fixture(scope="module")
def now(tmp_path_factory):
    data = tmp_path_factory.mktemp("defaults")
    old = os.environ.get("COACH_DATA_DIR")
    os.environ["COACH_DATA_DIR"] = str(data)
    try:
        return observe(data)
    finally:
        i18n.set_lang("zh_TW")
        if old is None:
            os.environ.pop("COACH_DATA_DIR")
        else:
            os.environ["COACH_DATA_DIR"] = old


BEFORE = json.loads(BASE.read_text("utf-8")) if BASE.is_file() else {}


@pytest.mark.parametrize("name", sorted(BEFORE.get("pages", {})))
def test_page_has_no_new_or_missing_controls(now, name):
    assert now["status"][name] == BEFORE["status"][name]
    assert now["pages"][name] == BEFORE["pages"][name]


def test_events_have_no_new_kinds_or_fields(now):
    """tick 依真實時間取樣，某個欄位這次沒出現是正常的；多出來就不對。"""
    assert set(now["events"]) == set(BEFORE["events"])
    for kind, fields in now["events"].items():
        assert set(fields) <= set(BEFORE["events"][kind]), kind


@pytest.mark.parametrize("what", ["summary", "files", "plan", "plan_file"])
def test_engine_output_is_the_same(now, what):
    assert now[what] == BEFORE[what]


def test_new_routes_do_not_answer(now, tmp_path, monkeypatch):
    """新的路由在功能關閉時一律當作不存在。"""
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    assert set(BEFORE["routes"]) <= set(now["routes"])
    app = create_app(EngineService(profile="synthetic", audio=False, realtime=False))
    new = [r for r in routes(app) if r.path not in BEFORE["routes"]]
    c = TestClient(app, base_url="http://127.0.0.1", follow_redirects=False)
    for r in new:
        url = re.sub(r"\{[^}]+\}", "x1", r.path)
        for method in getattr(r, "methods", None) or []:
            if method in ("HEAD", "OPTIONS"):
                continue
            assert c.request(method, url).status_code == 404, (method, r.path)


if __name__ == "__main__":
    folder = tempfile.mkdtemp()
    os.environ["COACH_DATA_DIR"] = folder
    got = observe(Path(folder))
    for _ in range(4):                                   # tick 是取樣的：多跑幾次，欄位才完整
        os.environ["COACH_DATA_DIR"] = folder = tempfile.mkdtemp()
        more = observe(Path(folder))["events"]
        got["events"] = {k: sorted({*got["events"].get(k, ()), *more.get(k, ())}) for k in {**got["events"], **more}}
    BASE.write_text(json.dumps(got, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {BASE} ({len(got['pages'])} pages, {len(got['events'])} event shapes)", file=sys.stderr)
