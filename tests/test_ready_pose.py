"""ST1 準備姿勢與 ST2 示意圖。"""

import re
from html import unescape

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from coach import i18n
from coach.app.engine_service import EngineService, _tick_to_web
from coach.app.session import SetSession
from coach.build import GENERATED_DIR
from coach.build.mannequin import ARROW, FAR, _drawn, _feet_down, frames_points, render
from coach.catalog import load_catalog, variation_cli
from coach.core.config import load_config
from coach.perception.skeletons import MEDIAPIPE33 as J
from coach.web.app import create_app

CARDS = sorted(load_catalog())


@pytest.fixture(autouse=True)
def zh():
    i18n.set_lang("zh_TW")
    yield
    i18n.set_lang("zh_TW")


def test_all_22_cards_have_a_ready_pose_in_both_languages():
    assert len(CARDS) == 22
    for card in CARDS:
        zh, en = (i18n.strings(lang)[f"ready.{card}"] for lang in ("zh_TW", "en"))
        assert re.search(r"[\u4e00-\u9fff]", zh) and zh.endswith("。") and "*" not in zh + en
        assert not re.search(r"[\u4e00-\u9fff]", en) and en.endswith(".")
        for name in (f"{card}.gif", f"{card}.png", f"{card}_ready.png"):
            assert (GENERATED_DIR / "mannequin" / name).is_file(), name


@pytest.mark.parametrize("lang", ["zh_TW", "en"])
def test_card_page_shows_ready_then_move(tmp_path, monkeypatch, lang):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    svc = EngineService(profile="synthetic", audio=False, realtime=False)
    i18n.set_lang(lang)
    c = TestClient(create_app(svc), base_url="http://127.0.0.1")
    for card in ("pl_std", "jj_step", "pl_side"):
        page = unescape(c.get(f"/variation/{card}").text)
        order = [page.index(x) for x in (i18n.t("ready.step1"), f"{card}_ready.png", i18n.t(f"ready.{card}"),
                                         i18n.t("ready.step2"), f"{card}.gif")]
        assert order == sorted(order)


def tick_of(card, state, cli=()):
    cfg = load_config("synthetic", cli=[*variation_cli(card), *cli])
    s = SetSession(cfg, "mediapipe33")
    s.state = state
    tick = type("T", (), dict(in_position=True, tracking_status="", setup=None, signal=None, why=None))()
    return _tick_to_web(s, tick, 30).get("ready")


def test_live_page_and_phone_get_it_until_counting_starts():
    assert tick_of("pl_std", "setup") == {"card": "pl_std", "text": i18n.t("ready.pl_std")}
    assert tick_of("pu_std", "prescribe")["text"] == i18n.t("ready.pu_std")
    assert tick_of("pl_std", "counting") is None


def test_stance_check_faces_the_camera_first():
    assert "側對" in tick_of("sq_std", "setup", ["session.side_only_squat=true"])["text"]
    assert tick_of("sq_std", "setup")["text"] == i18n.t("web.camera.two_stage")
    assert "側對" in tick_of("sq_std", "turn")["text"]


# ─────────────── ST2：圖 ───────────────
def has(img, colour):
    return np.all(np.asarray(img) == colour, axis=-1).sum()


def test_front_views_have_no_faint_side():
    cat = load_catalog()
    for card in ("jj_std", "jj_step", "jj_cross", "pl_side"):
        assert not any(has(f, FAR) for f in render(cat[card])), card
    assert has(render(cat["pu_narrow"])[0], FAR) > 200             # 側面的動作仍然分遠近


def test_stepping_foot_is_on_the_floor_and_arrow_points_out():
    cat = load_catalog()
    for P in frames_points(cat["jj_step"])[0]:
        assert P[J.ankle_left, 1] == pytest.approx(P[J.ankle_right, 1], abs=1e-6)
    frames = render(cat["jj_step"])
    assert has(frames[10], ARROW) > 100 and not has(frames[0], ARROW) and not has(render(cat["jj_std"])[10], ARROW)
    still = np.random.default_rng(0).random((33, 3))
    still[J.ankle_left, 1] = still[J.ankle_right, 1]
    assert np.allclose(_feet_down(still), still)


def test_planks_that_the_rig_cannot_draw():
    cat = load_catalog()
    pics = {c: np.asarray(render(cat[c])[0]) for c in ("pl_std", "pl_knee", "pl_side", "pl_long")}
    ready = {c: np.asarray(render(cat[c], ready=True)[0]) for c in pics}
    assert len({a.tobytes() for a in [*pics.values(), *ready.values()]}) == 7      # pl_std 與 pl_knee 的準備姿勢相同
    knee, _ = frames_points(cat["pl_knee"])
    assert knee[0][J.knee_left, 1] < .1                                            # 膝蓋真的著地
    assert _drawn({"hip": ((1, 2), (3, 4))})[J.hip_right].tolist() == [3, 4, .1]


def test_committed_pictures_are_the_ones_the_code_draws():
    cat = load_catalog()
    for card in ("jj_step", "pl_side"):
        saved = np.asarray(Image.open(GENERATED_DIR / "mannequin" / f"{card}_ready.png").convert("RGB")).astype(int)
        assert np.abs(saved - np.asarray(render(cat[card], ready=True)[0])).max() == 0
