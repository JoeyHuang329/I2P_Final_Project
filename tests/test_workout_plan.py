"""Catalog limits, local generation, recovery and request validation."""
import json
from itertools import product
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from coach import i18n
from coach.app.engine_service import EngineService
from coach.core.config import load_config
from coach.web import workout_plan as wp
from coach.web.app import create_app
from coach.web.routes import catalog

EXCLUDE = load_config().web.plan_exclude


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", realtime=False, audio=False)
    i18n.set_lang("en")
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c:
        c.svc = svc
        yield c
    svc.stop(wait=True)
    i18n.set_lang("zh_TW")


def api(client, **payload):
    return client.post("/api/workout-plan", json=payload, headers={"X-Coach-Plan": "1"})


def answer(layout, *, zh=False):
    content = {"overview": "以可控制的速度練習全身動作。" if zh else "A manageable routine supports consistent practice."}
    for i, choices in enumerate(layout, 1):
        content[f"day_{i}"] = {f"slot_{j}": cards[-1].id for j, cards in enumerate(choices, 1)}
        content[f"day_{i}"]["reason"] = "這些動作有助於穩定練習。" if zh else "These selected cards support controlled practice."
    return content


def envelope(content, **extra):
    return json.dumps({"message": {"content": json.dumps(content)}, "done": True, **extra}).encode()


def model_response(monkeypatch, responses):
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = 200
    response.read.side_effect = responses
    monkeypatch.setattr(wp, "HTTPConnection", Mock(return_value=connection))
    return connection


@pytest.mark.parametrize("goal,level,days,minutes,mat,chair", tuple(product(
    ["balanced", "strength", "conditioning"], ["beginner", "regular"],
    [2, 3], [15, 20, 30], [False, True], [False, True])))
def test_catalog_plan(goal, level, days, minutes, mat, chair):
    cat = catalog()
    req = wp.PlanRequest(goal=goal, level=level, days=days, minutes=minutes, mat=mat, chair=chair)
    layout = wp._layout(req, wp.plannable(cat, EXCLUDE))
    assert all(len(day) >= 3 for day in layout) and not {c.id for day in layout for cs in day for c in cs} & set(EXCLUDE)
    overview, selection = wp._selection(req, layout, False)
    plan = wp._render_plan(req, cat, overview, selection, None, False, "Rules", "rules")
    assert len(plan["days"]) == days
    assert len(plan["rest_days"]) == 7 - days
    assert all(b - a > 1 for a, b in zip(wp.DAY_INDEX[days], wp.DAY_INDEX[days][1:], strict=False))
    equipment = {"wall"} | ({"mat"} if mat else set()) | ({"chair"} if chair else set())
    for day in plan["days"]:
        cards = [cat[ex["id"]] for ex in day["exercises"]]
        assert len(cards) == len({card.exercise for card in cards})
        assert all(set(c.equipment) <= equipment and c.mvp and c.difficulty <= (2 if level == "beginner" else 3)
                   for c in cards)
        assert all(ex["sets"] == (1 if minutes == 15 else 2) and 0 < ex["target"] <= 15
                   and ex["rest_s"] >= 60 for ex in day["exercises"])


def test_exclude_list_names_real_cards_and_covers_the_unverified_families():
    cat = catalog()
    assert set(EXCLUDE) <= set(cat) and "pl_side" in EXCLUDE
    assert {c.id for c in cat.values() if c.exercise in ("leg_raise", "burpee")} <= set(EXCLUDE)


def test_family_without_cards_is_replaced_or_dropped():
    cat = catalog()
    families = lambda exclude, **kw: [[cs[0].exercise for cs in day] for day in  # noqa: E731
                                      wp._layout(wp.PlanRequest(**kw), wp.plannable(cat, exclude))]
    # second balanced day: leg_raise -> plank; strength 30 min: the second plank is dropped
    assert families(EXCLUDE)[1] == ["squat", "pushup", "plank"] and families([])[1][2] == "leg_raise"
    assert families(EXCLUDE, goal="strength", minutes=30) == [["squat", "pushup", "plank"]] * 3
    assert families(EXCLUDE, goal="conditioning", minutes=30, level="regular")[0] == ["jack", "squat", "pushup"]
    everything_but_squats = [c for c in cat if cat[c].exercise != "squat"]
    assert families(everything_but_squats) == [["squat"]] * 3
    with pytest.raises(HTTPException) as e:
        families(list(cat))
    assert e.value.status_code == 422


def test_api_and_ai_never_offer_an_excluded_card(client, monkeypatch):
    for goal, level, minutes, days in product(["balanced", "strength", "conditioning"], ["beginner", "regular"], [15, 20, 30], [2, 3]):
        r = api(client, goal=goal, level=level, minutes=minutes, days=days, use_ai=False)
        assert r.status_code == 200 and not {e["id"] for d in r.json()["days"] for e in d["exercises"]} & set(EXCLUDE)
    conn = model_response(monkeypatch, [b"{}", b"{}"])
    api(client, goal="strength", minutes=30)
    sent = conn.request.call_args_list[0].args[2]
    assert '"pl_std"' in sent and not [c for c in EXCLUDE if f'"{c}"' in sent]


def test_route_and_static(client):
    for lang, label in [("en", "Weekly workout planner"), ("zh_TW", "每週訓練計畫")]:
        i18n.set_lang(lang)
        assert label in client.get("/planner?sid=sample").text
        assert 'data-sid="sample"' in client.get("/planner?sid=sample").text
        assert 'href="/planner"' in client.get("/").text
    assert "X-Coach-Plan" in client.get("/static/planner.js").text
    assert client.post("/api/workout-plan", json={"use_ai": False}).status_code == 403
    assert api(client, days=7).status_code == 422
    assert api(client, model="other-model").status_code == 422
    assert api(client, unknown=True).status_code == 422


def test_preview_never_calls_model(client, monkeypatch):
    call = Mock(side_effect=AssertionError("unexpected AI generation"))
    monkeypatch.setattr(wp, "_generate", call)
    plan = api(client, use_ai=False).json()
    assert plan["source"] == "rules"
    assert plan["prior"] is None
    call.assert_not_called()


@pytest.mark.parametrize("lang", ["en", "zh_TW"])
def test_ollama_plan_and_retry(client, monkeypatch, lang):
    i18n.set_lang(lang)
    layout = wp._layout(wp.PlanRequest(model="gpt-oss:20b"), wp.plannable(catalog(), EXCLUDE))
    good = answer(layout, zh=lang == "zh_TW")
    conn = model_response(monkeypatch, [envelope(good, done_reason="length"), envelope(good)])
    result = api(client, model="gpt-oss:20b").json()
    assert result["source"] == "ai"
    assert result["overview"] == good["overview"]
    assert conn.request.call_count == 2
    first, retry = [json.loads(c.args[2]) for c in conn.request.call_args_list]
    assert first["model"] == "gpt-oss:20b"
    assert retry["options"]["num_predict"] > first["options"]["num_predict"]
    assert retry["keep_alive"] == 0
    assert not wp.ca.busy.locked()


@pytest.mark.parametrize("fault", ["bad_id", "unfinished", "leaked_json", "extra_dose", "pain"])
def test_reject_invalid_output(client, monkeypatch, fault):
    req = wp.PlanRequest()
    good = answer(wp._layout(req, wp.plannable(catalog(), EXCLUDE)))
    if fault == "bad_id":
        good["day_1"]["slot_1"] = "not_a_card"
    elif fault == "unfinished":
        good["day_1"]["reason"] = "Perform a gentle movement and"
    elif fault == "leaked_json":
        good["day_1"]["reason"] = 'This is a plan. "overview": "Something else."'
    elif fault == "extra_dose":
        good["day_1"]["sets"] = 999
    else:
        good["overview"] = "You should always push through pain."
    conn = model_response(monkeypatch, [envelope(good), envelope(good)])
    result = api(client).json()
    assert result["source"] == "rules"
    assert len(result["days"]) == 3
    assert conn.request.call_count == 2
    assert not wp.ca.busy.locked()


def test_unavailable_or_busy_falls_back(client, monkeypatch):
    monkeypatch.setattr(wp, "_generate", Mock(side_effect=OSError("offline")))
    assert api(client).json()["source"] == "rules"
    assert not wp.ca.busy.locked()
    wp.ca.busy.acquire()
    try:
        assert "busy" in api(client).json()["mode"]
    finally:
        wp.ca.busy.release()
    client.app.state.ai_setup = SimpleNamespace(running=True)
    assert "setup" in api(client).json()["mode"]
    assert not wp.ca.busy.locked()


def test_selected_camera_evidence_only(client, monkeypatch):
    monkeypatch.setattr(wp.ca, "load", Mock(return_value=({
        "source": "camera", "exercise": "squat", "variation": "sq_std",
        "reps_valid": 2, "reps_attempted": 5, "invalid_reasons": {"HALF_REP": 3},
        "subject_id": "PRIVATE",
    }, [])))
    req = wp.PlanRequest(level="regular", chair=True, sid="selected")
    cat = catalog()
    evidence = wp._selected_workout(client.svc, req.sid, cat)
    assert evidence["lower_acceptance"]
    assert set(c.id for c in wp._layout(req, cat, evidence)[0][0]) == {"sq_chair"}
    assert "PRIVATE" not in json.dumps(evidence)
    assert api(client, use_ai=False, sid="selected").json()["prior"]["accepted"] == 2
    assert api(client, use_ai=False).json()["prior"] is None
    for update in [{"source": "replay"}, {"interrupted": True}, {"reps_attempted": 0}]:
        wp.ca.load.return_value[0].update(update)
        assert api(client, use_ai=False, sid="selected").json()["prior"] is None


@pytest.mark.parametrize("lang,day,goal", [
    ("en", "Monday", "General fitness"),
    ("zh_TW", "週一", "全身體能"),
])
def test_localized_rule_plan(client, lang, day, goal):
    i18n.set_lang(lang)
    plan = api(client, use_ai=False).json()
    assert plan["goal"] == goal
    assert plan["days"][0]["day"] == day
    texts = [plan["overview"], plan["mode"], plan["note"], *plan["rest_days"]]
    for training_day in plan["days"]:
        texts.extend([training_day["day"], training_day["reason"]])
        texts.extend(ex["role"] for ex in training_day["exercises"])
    assert all(text and not text.startswith("planner.") for text in texts)
