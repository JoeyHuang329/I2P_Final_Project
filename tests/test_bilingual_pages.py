"""v4 N12：首頁的 AI 設定區塊與「訓練分析」頁，兩種語言都不混用（docs/v4/E10 §6 K1）。"""

import json
import re
from html import unescape

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.web import ai_setup
from coach.web.app import create_app

CJK = re.compile(r"[\u3400-\u9fff]")
# 中文畫面裡可以出現的英文：產品與模型名稱
NAMES = re.compile(r"Ollama|WinGet|Gemma 3 4B|GPT-OSS( 20B)?|ollama\.com\S*|AI|GB|V3|Boss|English|XP|Lv", re.I)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    d = tmp_path / "sessions" / "20260101_a"
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({
        "schema_ver": 1, "status": "complete", "recorded_at": "2026-01-01T10:00:00", "session": {"subject_id": "s00", "exercise": "squat", "variation": "sq_std", "view": "lateral"},
        "stats": {"frames": 10, "frames_with_pose": 9},
        "summary": {"reps_valid": 1, "reps_attempted": 6, "reps": [{"index": n, "valid": n == 0, "reasons": [r] if r else [], "t_start": n, "t_end": n + 1}
                                                                    for n, r in enumerate(["", "HALF_REP", "TOO_FAST", "BOUNCING", "LOST_TRACKING", "TIMEOUT"])]}}), "utf-8")
    yield TestClient(create_app(EngineService(profile="synthetic", audio=False)), base_url="http://127.0.0.1")
    i18n.set_lang("zh_TW")


def words(html: str) -> list[str]:
    """使用者看得到的字：標籤之間的文字、說明用的屬性，以及給腳本用的文字表。"""
    table = [v for t in re.findall(r"const T=(\{.*?\})[;,]", html, flags=re.S) for v in json.loads(t).values()]
    html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
    return [unescape(x).strip() for x in [*re.findall(r">([^<>]+)<", html), *re.findall(r'(?:aria-label|title|alt)="([^"]+)"', html), *table] if x.strip()]


def english(text: str) -> bool:
    return len(re.findall(r"[A-Za-z]{2,}", NAMES.sub("", re.sub(r"\[\w+\]", "", text)))) >= 2


def block(html: str) -> str:
    start = html.index('id="ai-setup"')
    return html[html.rindex("<section", 0, start):html.index("</script>", start) + 9]


@pytest.mark.parametrize("page", ["insights", "setup"])
@pytest.mark.parametrize("lang", i18n.LANGS)
def test_one_language_at_a_time(client, page, lang):
    i18n.set_lang(lang)
    html = client.get("/insights").text if page == "insights" else block(client.get("/").text)
    if page == "insights":
        html = html[html.index("<main>"):html.index("</main>")]
    seen = [w for w in words(html) if w != i18n.t("web.lang_other", lang)]
    assert len(seen) > 15
    wrong = [w for w in seen if (english(w) if lang == "zh_TW" else CJK.search(w))]
    assert wrong == []


def test_insights_detail_follows_the_language(client):
    out = {}
    for lang in i18n.LANGS:
        i18n.set_lang(lang)
        d = client.get("/api/insights/20260101_a").json()
        texts = [d["note"], *d["advice"], *(t for r in d["reps"] for t in r["reason_text"])]
        assert len(texts) >= 8 and all(texts)
        assert not [t for t in texts if (english(t) if lang == "zh_TW" else CJK.search(t))]
        out[lang] = texts
    assert not set(out["zh_TW"]) & set(out["en"])


def test_no_inline_text_is_left():
    from coach.web.app import WEB_DIR
    for f in ("insights.html", "ai_setup.html"):
        text = (WEB_DIR / "templates" / f).read_text("utf-8")
        assert not CJK.search(text), f


def test_setup_messages_follow_the_language(tmp_path, monkeypatch):
    s = ai_setup.Setup(tmp_path)
    monkeypatch.setattr(ai_setup, "installed_models", lambda: set())
    monkeypatch.setattr(ai_setup, "find_ollama", lambda: None)
    said = []
    for error in (RuntimeError(ai_setup.Text("err.install")), OSError("disk full: some English text")):
        monkeypatch.setattr(ai_setup, "ensure_server", lambda error=error, **k: (_ for _ in ()).throw(error))
        s.worker("gemma")
        said.append(s.message)
        i18n.set_lang("zh_TW")
        zh = s.status()["message"]
        i18n.set_lang("en")
        en = s.status()["message"]
        assert CJK.search(zh) and not english(zh) and not CJK.search(en) and "disk full" not in zh + en
    p = ai_setup.Text("progress", model="Gemma 3 4B", step=ai_setup.Text("step.verifying"), done="1.20", total="3.30")
    i18n.set_lang("zh_TW")
    for text in (ai_setup.shown(p), str(p)):                                          # 畫面用這個格式算進度條
        assert re.search(r"([0-9.]+) \/ ([0-9.]+) GB", text).groups() == ("1.20", "3.30")
    assert CJK.search(ai_setup.shown(p)) and not CJK.search(p)
    keys = [k for k in i18n.strings("en") if k.startswith(("aisetup.", "ins.", "insights.", "session."))]
    assert len(keys) > 80 and all(CJK.search(i18n.t(k, "zh_TW")) or k in ("ins.sep", "session.colon", "aisetup.step") for k in keys)       # 這三個只有標點


def test_analyze_scrolls_to_the_result(client):
    """結果在很長的紀錄表下面；不捲過去看起來像沒有反應（12/26 實測 A3）。"""
    assert "$('ins-detail').scrollIntoView(" in client.get("/insights").text
