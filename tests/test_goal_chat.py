"""v4 L2、L3：聊天排菜單（docs/v4/E03 §6）。沒有一題會連到真的 Ollama。"""

import json

import pytest
from fastapi.testclient import TestClient

from coach import i18n
from coach.app import goal_chat as gc
from coach.app.engine_service import EngineService
from coach.engine.standards import default_dose
from coach.kb import load_catalog_with_knowledge
from coach.web import coach_analysis as ca
from coach.web import goal_chat_routes as routes
from coach.web import plans
from coach.web.app import create_app
from coach.web.hub import shutdown

CAT = load_catalog_with_knowledge()
EXCLUDE = EngineService(profile="synthetic", audio=False).cfg.web.plan_exclude


def heard(text, **want):
    h = gc.hear(text).model_dump(exclude_defaults=True)
    assert h == want, text


def chat(*texts):
    c = gc.Chat(id="x")
    for t in texts:
        c.say(t, gc.hear(t), CAT, EXCLUDE)
    return c


def cards(c):
    return [p.card for p in c.picks]


# ─────────────── 聽 ───────────────
def test_what_people_say_in_chinese():
    heard("我想練腹部", targets=["core"])
    heard("手臂跟腿都想練，20 分鐘", targets=["arms", "legs"], minutes=20)
    heard("我膝蓋不太舒服，想練胸", targets=["chest"], avoid=["knee"])
    heard("我膝蓋不舒服想練胸", targets=["chest"], avoid=["knee"])                 # 沒有逗號，胸不會被當成不舒服
    heard("隨便練一下", targets=["full_body"])
    heard("三頭和大腿內側，半小時", targets=["arms.triceps", "legs.adductors"], minutes=30)
    heard("不想練腿，想練胸", targets=["chest"], skip=["legs"])
    heard("不要練腿想練胸", targets=["chest"], skip=["legs"])
    heard("手腕痛，不要跳，練臀部", targets=["legs.glutes"], avoid=["wrist", "jump"])
    heard("腰痛，想練腿", targets=["legs"], sore=["core"])
    heard("我有椅子但沒有墊子，每週 2 天，新手", chair=True, mat=False, days=2, level="beginner")
    heard("改成 45 分鐘", minutes=30)
    heard("胸痛", urgent=True)
    heard("今天天氣真好")


def test_what_people_say_in_english():
    heard("I want to train my abs", targets=["core"])
    heard("Arms and legs, 15 min", targets=["arms", "legs"], minutes=15)
    heard("My knee hurts, chest please", targets=["chest"], avoid=["knee"])
    heard("I don’t want to train legs, chest instead", targets=["chest"], skip=["legs"])
    heard("sore shoulders, train legs", targets=["legs"], sore=["arms"])
    heard("pain in my back", sore=["back"])
    heard("my chest hurts", sore=["chest"], urgent=True)
    heard("no jumping, glutes, I have a chair", targets=["legs.glutes"], avoid=["jump"], chair=True)
    heard("armchair farming", )                                                       # 整個字才算


def test_every_word_in_the_table_is_understood():
    tax = gc.taxonomy()
    for name, r in tax.regions.items():
        for w in r.keywords.zh_TW + r.keywords.en:
            exact = [f"{name}.{o.id}" for o in (r.clarify.options if r.clarify else []) if o.keywords and w in o.keywords.zh_TW]
            assert gc.hear(w).targets == (exact or [name]), w                         # 也寫在選項裡的詞：直接知道是哪一個
        for o in r.clarify.options if r.clarify else []:
            for w in o.keywords.zh_TW + o.keywords.en if o.keywords else []:
                assert gc.hear(w).targets == [f"{name}.{o.id}"], w
    for name, a in tax.avoid.items():
        for w in a.keywords.zh_TW + a.keywords.en:
            assert gc.hear(w).avoid == [name], w


# ─────────────── 回問 ───────────────
def test_unclear_parts_are_asked_one_after_the_other():
    c = chat("手臂跟腿都想練")
    assert c.ask == ["arms", "legs"] and c.messages[-1].k == "ask" and c.messages[-1].target == "arms" and not c.picks
    assert not c.answer("legs", "quads", CAT, EXCLUDE) and not c.answer("arms", "nope", CAT, EXCLUDE) and not c.answer("arms", "", CAT, EXCLUDE)
    assert c.answer("arms", "triceps", CAT, EXCLUDE) and c.messages[-1].target == "legs"
    c.say("都要", gc.hear("都要"), CAT, EXCLUDE)
    assert c.goal.targets == ["arms.triceps", "legs.all"] and c.messages[-1].k == "menu" and not c.ask
    assert {CAT[x].exercise for x in cards(c)} == {"pushup", "squat"}


def test_answering_by_typing_or_changing_the_mind():
    c = chat("想練腹部", "六塊肌")
    assert c.goal.targets == ["core.abs"] and cards(c)
    c = chat("想練腹部", "還是練胸好了")                                              # 不回答，改別的
    assert c.goal.targets == ["chest"] and not c.ask and cards(c)
    c = chat("想練腹部", "腹部")
    assert c.ask == ["core"]
    c = chat("想練腿和胸", "不要練腿")
    assert c.goal.targets == ["chest"] and cards(c)


def test_settings_alone_rebuild_the_same_menu():
    c = chat("練胸", "有墊子和椅子，30 分鐘")
    assert c.goal.targets == ["chest"] and c.goal.mat and c.goal.chair and c.goal.minutes == 30
    assert set(cards(c)) <= {"pu_wall", "pu_knee", "pu_incline"} and len(c.picks) == 2                # 同一類最多兩張
    assert chat("15 分鐘").messages[-1].k == "which" and chat("天氣真好").messages[-1].k == "unclear"


# ─────────────── 選卡 ───────────────
def every_goal():
    targets = [r if not x.clarify else f"{r}.{o.id}" for r, x in gc.taxonomy().regions.items() for o in (x.clarify.options if x.clarify else [None])]
    for t in targets:
        for level in ("beginner", "regular"):
            for minutes in gc.MINUTES:
                for avoid in ([], ["knee"], ["wrist"], ["jump"], ["knee", "wrist", "jump"]):
                    for gear in (False, True):
                        yield gc.Goal(targets=[t], level=level, minutes=minutes, avoid=avoid, mat=gear, chair=gear)


def test_every_goal_gets_allowed_cards_or_an_honest_answer():
    for g in every_goal():
        picks, notes = gc.choose(g, CAT, EXCLUDE)
        want = set(gc.muscles_of(g.targets[0]))
        for p in picks:
            c = CAT[p.card]
            assert c.id not in EXCLUDE and not gc.blocked(g, c) and c.difficulty <= gc.CEILING[g.level]
            assert set(c.equipment) <= {"wall", *(["mat", "chair"] if g.mat else [])}
            d = gc.dose(g, c)
            assert d["target"] == default_dose(c.exercise, g.level) and d["sets"] == (1 if g.minutes == 15 else 2)
            assert p.closest or (p.muscles and set(p.muscles) <= want and set(p.muscles) <= {m["id"] for m in c.muscles if m["role"] == "primary"})
        assert len({p.card for p in picks}) == len(picks) <= gc.MAX_ITEMS
        assert notes if not picks or any(p.closest for p in picks) else True
        assert picks or notes, g


def test_the_doses_are_those_of_the_weekly_planner():
    from coach.web.workout_plan import PlanRequest, _dose
    for level in ("beginner", "regular"):
        for minutes in gc.MINUTES:
            for c in CAT.values():
                d = gc.dose(gc.Goal(level=level, minutes=minutes), c)
                assert (d["sets"], d["target"], d["unit"]) == _dose(PlanRequest(level=level, minutes=minutes), c.exercise)


def note(target, **kw):
    picks, notes = gc.choose(gc.Goal(targets=[target], **kw), CAT, EXCLUDE)
    return [p.card for p in picks], [n.k for n in notes], notes


def test_what_cannot_be_trained_is_said():
    assert note("arms.biceps")[:2] == ([], ["note.unsupported"])
    assert note("back")[:2] == (["sq_std"], ["note.unsupported", "note.closest"])                    # pl_side 還在驗證中
    assert note("legs.hip_flexors")[:2] == ([], ["note.testing"])
    got, kinds, notes = note("legs.adductors")
    assert got == ["sq_std"] and kinds == ["note.harder", "note.closest"] and notes[0].names == ["sq_wide"]
    assert note("legs.adductors", level="regular")[:2] == (["sq_wide"], [])
    assert note("legs.quads", avoid=["knee"])[0] == ["pl_std"] and note("legs.quads", avoid=["knee"])[1][0] in ("note.avoided", "note.testing")
    assert note("chest", sore=["arms"])[0] == []


def test_back_pain_avoids_everything_that_loads_the_back():
    c = chat("腰痛，想練腿", "大腿前側")
    assert all(not {"abs", "obliques", "lower_back", "upper_back"} & {m["id"] for m in CAT[x].muscles} for x in cards(c))
    assert any(m.k == "avoiding" and m.names == ["core"] for m in c.messages)


def test_urgent_signs_stop_the_conversation():
    c = chat("練胸", "我胸悶")
    assert c.messages[-1].k == "urgent" and not c.picks and not c.ask


def test_swap_goes_round_and_says_when_there_is_nothing_else():
    c = chat("練胸，有椅子和墊子，15 分鐘")
    before, seen = cards(c), set()
    for _ in range(4):
        assert gc.swap(c.goal, c.picks, 0, CAT, EXCLUDE)
        seen.add(c.picks[0].card)
        assert len(set(cards(c))) == len(c.picks) and c.picks[0].muscles == ["chest"]
    assert len(seen) == 2 and before[1] not in seen
    one = chat("小腿")
    assert cards(one) == ["jj_std"] and not gc.swap(one.goal, one.picks, 0, CAT, EXCLUDE)


# ─────────────── 語言模型幫忙聽 ───────────────
def reply(content, **kw):
    return json.dumps({"message": {"content": content if isinstance(content, str) else json.dumps(content)}, "done": True, "done_reason": "stop"} | kw).encode()


GOOD = {"targets": ["chest", "arms.triceps"], "avoid": ["knee"], "minutes": 30, "level": None}


def test_model_answers_are_checked():
    h = routes.parse(reply(GOOD))
    assert h.targets == ["chest", "arms.triceps"] and h.avoid == ["knee"] and h.minutes == 30
    for bad in (GOOD | {"targets": ["neck"]}, GOOD | {"targets": ["chest.x"]}, GOOD | {"avoid": ["elbow"]}, GOOD | {"minutes": 90}, GOOD | {"sets": 9},
                {"targets": []}, [], "", '{"targets": ["ch'):
        with pytest.raises(routes.InvalidPlan):
            routes.parse(reply(bad))
    with pytest.raises(routes.InvalidPlan):
        routes.parse(reply(GOOD, done_reason="length"))
    assert set(routes._schema()["properties"]["avoid"]["items"]["enum"]) == set(gc.taxonomy().avoid)


# ─────────────── 網頁 ───────────────
def make(tmp_path, monkeypatch, *cli, answers=()):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    i18n.set_lang("zh_TW")
    asked = []

    def model(payload):
        asked.append(payload)
        a = answers[min(len(asked), len(answers)) - 1] if answers else ConnectionRefusedError()
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(routes, "_chat", model)
    app = create_app(EngineService(profile="synthetic", audio=False, realtime=False, cli=["features.goal_chat=true", "web.synthetic_seconds=9", *cli]))
    return app, asked


@pytest.fixture
def web(tmp_path, monkeypatch):
    app, asked = make(tmp_path, monkeypatch)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        c.app_, c.asked = app, asked
        yield c
    shutdown(app)
    i18n.set_lang("zh_TW")


def say(web, text):
    return web.post("/api/chat/say", data={"text": text}).text


@pytest.mark.parametrize("lang,ask,question,option,menu", [
    ("zh_TW", "我想練腹部", "腹部有兩個方向", "正面的腹直肌", "今天的菜單"), ("en", "I want to train my abs", "Which part of your core", "Front (rectus abdominis)", "Today&#39;s workout")])
def test_whole_conversation_without_a_model(web, lang, ask, question, option, menu):
    web.post("/api/lang", data={"lang": lang})
    assert "/coach-chat" in web.get("/").text
    page = say(web, ask)
    assert question in page and option in page and menu not in page
    page = web.post("/api/chat/option", data={"region": "core", "option": "abs"}).text
    assert menu in page and "pl_std" in page and not web.asked
    page = web.post("/api/chat/adjust", data={"minutes": 30, "level": "beginner", "mat": "true"}).text
    assert "pl_knee" in page
    r = web.post("/api/chat/save", follow_redirects=False)
    plan, _ = plans.load(web.app_.state.service, CAT)
    assert r.status_code == 303 and plan.source == "chat" and [d.weekday for d in plan.days] == ["monday", "wednesday", "saturday"]
    assert {i.card for i in plan.days[0].items} == {"pl_std", "pl_knee"}


def test_switching_the_language_translates_the_conversation(web):
    say(web, "手腕痛，想練腹部")
    web.post("/api/lang", data={"lang": "en"})
    text = web.get("/coach-chat").text
    assert "Which part of your core" in text and "Wrist discomfort" in text and "手腕不舒服" not in text


def test_start_runs_the_menu_like_a_plan(web):
    runner = web.app_.state.runner
    say(web, "練大腿前側，15 分鐘")
    items = routes.items_of(routes.load(web.app_.state.service, CAT), CAT)
    r = web.post("/api/chat/start", data={"source": "synthetic"}, follow_redirects=False)
    assert r.status_code == 303 and runner.run.items == items and runner.run.plan_id.startswith("chat_")
    again = web.post("/api/chat/start", data={"source": "synthetic"}, follow_redirects=False)
    assert "busy=1" in again.headers["location"] or not runner.unfinished
    assert web.post("/api/chat/start", data={"source": "remote"}).status_code == 400
    assert i18n.t("chat.busy") in web.get("/coach-chat?busy=1").text


def test_names_and_texts_are_escaped_and_limited(web):
    page = say(web, "<script>alert(1)</script>想練胸" + "a" * 5000)
    assert "<script>alert" not in page and "&lt;script&gt;" in page
    c = routes.load(web.app_.state.service, CAT)
    assert len(c.messages[1].text) == gc.MAX_TEXT
    for _ in range(70):
        web.post("/api/chat/option", data={"option": "chest"}, follow_redirects=False)
    assert len(routes.load(web.app_.state.service, CAT).messages) == gc.MAX_MESSAGES
    assert "想練哪裡" in web.post("/api/chat/new").text


def test_old_buttons_do_nothing(web):
    say(web, "練胸")
    before = routes.load(web.app_.state.service, CAT)
    web.post("/api/chat/option", data={"region": "core", "option": "abs"})
    web.post("/api/chat/swap", data={"n": 0, "card": "sq_std"})
    web.post("/api/chat/swap", data={"n": 9, "card": "sq_std"})
    assert routes.load(web.app_.state.service, CAT) == before
    assert web.post("/api/chat/adjust", data={"minutes": 90, "level": "beginner"}).status_code == 422


@pytest.mark.parametrize("content", ["{", '{"id": 5}', '{"v": 1, "id": "x", "picks": [{"card": "gone"}]}', '{"v": 1, "id": "x", "ask": ["neck"]}',
                                     '{"v": 1, "id": "x", "messages": [{"k": "ask", "target": "neck"}]}'])
def test_unusable_file_starts_a_new_chat(web, content):
    p = routes.path_of(web.app_.state.service)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, "utf-8")
    assert "想練哪裡" in web.get("/coach-chat").text


@pytest.mark.parametrize("answers,targets,n", [
    ([reply(GOOD)], ["chest", "arms.triceps"], 1), ([reply(GOOD | {"targets": ["neck"]}), reply(GOOD)], ["chest", "arms.triceps"], 2),
    ([reply("{")], [], 2), ([reply(GOOD, done_reason="length")], [], 2), ([ConnectionRefusedError()], [], 1), ([TimeoutError()], [], 1)])
def test_the_model_only_helps_when_the_rules_do_not_understand(tmp_path, monkeypatch, answers, targets, n):
    app, asked = make(tmp_path, monkeypatch, answers=answers)
    with TestClient(app, base_url="http://127.0.0.1") as web:
        say(web, "想把上半身的前面練得厚實一點")
        c = routes.load(app.state.service, CAT)
        assert not c.goal.targets and not c.picks and len(asked) == n and not ca.busy.locked()       # 猜的不能直接拿來排
        assert (c.messages[-1].k, c.messages[-1].names) == (("guess", targets) if targets else ("unclear", []))
        if targets:
            assert "你是想練「胸、手臂後側（三頭）」嗎" in web.get("/coach-chat").text
            web.post("/api/chat/option", data={"option": gc.YES})
            c = routes.load(app.state.service, CAT)
            assert c.goal.targets == targets and c.picks
        say(web, "練胸")
        assert len(asked) == n and routes.load(app.state.service, CAT).goal.targets == ["chest"]
    shutdown(app)


def test_the_model_is_not_used_while_somebody_trains_or_it_is_busy(tmp_path, monkeypatch):
    app, asked = make(tmp_path, monkeypatch, answers=[reply(GOOD)])
    with TestClient(app, base_url="http://127.0.0.1") as web:
        monkeypatch.setattr(routes, "anyone_training", lambda app: True)
        say(web, "厚實一點")
        monkeypatch.setattr(routes, "anyone_training", lambda app: False)
        with ca.busy:
            say(web, "厚實一點")
        assert not asked
    shutdown(app)


@pytest.mark.parametrize("answer,ok", [("想先加強正面，還是側面呢？", True), ("做 100 下，保證瘦！", False), ("好", False)])
def test_rephrased_questions_are_checked(tmp_path, monkeypatch, answer, ok):
    app, asked = make(tmp_path, monkeypatch, "features.goal_chat_llm_rephrase=true", answers=[reply(answer)])
    with TestClient(app, base_url="http://127.0.0.1") as web:
        page = say(web, "我想練腹部")
        assert (answer in page) == ok and ("腹部有兩個方向" in page) != ok and "正面的腹直肌" in page
        web.post("/api/lang", data={"lang": "en"})
        assert "Which part of your core" in web.get("/coach-chat").text                      # 換語言就用原本的句子
    shutdown(app)


def test_two_players_have_their_own_chats(tmp_path, monkeypatch):
    app, _ = make(tmp_path, monkeypatch, "features.players=true")
    with TestClient(app, base_url="http://127.0.0.1") as web:
        say(web, "練胸")
        web.post("/api/player/new", data={"name": "Amy"})
        assert "練胸" not in web.get("/coach-chat").text
    shutdown(app)


@pytest.mark.parametrize("text,target", [("深蹲", "legs.all"), ("身敦", "legs.all"), ("squats please", "legs.all"), ("我想練伏地挺身", "chest"),
                                         ("棒式", "core.abs"), ("push-ups", "chest")])
def test_names_of_exercises_are_understood(text, target):
    assert gc.hear(text).targets == [target]


def test_yes_without_a_guess_does_nothing_and_an_empty_menu_offers_other_parts(web):
    say(web, "練胸")
    before = routes.load(web.app_.state.service, CAT)
    web.post("/api/chat/option", data={"option": gc.YES})
    assert routes.load(web.app_.state.service, CAT) == before
    say(web, "重新來，膝蓋不舒服，想練大腿內側")
    c = routes.load(web.app_.state.service, CAT)
    assert c.messages[-1].k == "nothing" and 'value="chest"' in web.get("/coach-chat").text


def test_sore_knees_are_the_reason_given_for_no_squats(web):
    say(web, "膝蓋不舒服，想練深蹲")
    ks = [m.k for m in routes.load(web.app_.state.service, CAT).messages]
    assert "note.avoided" in ks and "note.testing" not in ks
