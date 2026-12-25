import json

import pytest

from coach.core.config import ConfigError, load_config, snapshot


def test_layers_and_precedence():
    cfg = load_config(profile="gpu_full", cli=["perception.tier1.model=lite"])
    assert cfg.layers == ["defaults.yaml", "profiles/gpu_full.yaml", "cli"]
    assert cfg.perception.tier1.model == "lite"          # CLI 蓋過 profile 的 heavy


def test_profile_from_cli_dotlist():
    cfg = load_config(cli=["run.profile=synthetic"])
    assert cfg.source.kind == "synthetic"


def test_typo_is_rejected():
    with pytest.raises(ConfigError, match="devcie"):
        load_config(cli=["perception.tier1.devcie=cuda"])


def test_bad_enum_is_rejected():
    with pytest.raises(ConfigError):
        load_config(cli=["perception.tier1.model=huge"])


def test_unknown_profile():
    with pytest.raises(ConfigError, match="unknown profile"):
        load_config(profile="nope")


def test_example_user_layer():
    cfg = load_config(user="example")
    assert "users/example.yaml" in cfg.layers


def test_snapshot_is_complete_json():
    d = json.loads(snapshot(load_config()))
    assert d["config"]["perception"]["tier2"]["enabled"] is False
    assert d["layers"][0] == "defaults.yaml"


@pytest.mark.parametrize("profile", ["laptop_demo", "gpu_full", "headless_eval", "synthetic", "preview"])
def test_all_profiles_load(profile):
    load_config(profile=profile)


def test_tier2_off_in_laptop_demo():
    assert load_config(profile="laptop_demo").perception.tier2.enabled is False


# ─────────────── v4 功能開關 ───────────────
EXPERIMENTAL = {"phone_camera", "goal_chat_llm_rephrase", "vlm_review", "vlm_review_auto",
                "bonus_reps", "relay_boss", "gesture", "senior_mode", "weekly_report"}
# 使用者 2026-12-26 決定：還沒有真人測過的新功能一律預設關（docs/v4/E16 §1.1）
NIGHT = {"goal_chat", "highlights", "phone_qr", "phone_voice", "lazy_preview", "overtime", "standards", "xp",
         "players", "rooms", "versus", "google_login", "session_summary"}


@pytest.mark.parametrize("profile", ["laptop_demo", "judge", "synthetic", "replay"])
def test_experimental_features_are_off_by_default(profile):
    f = load_config(profile=profile).features.model_dump()
    assert {k for k, v in f.items() if not v} == EXPERIMENTAL | NIGHT


def test_preview_profile_turns_on_everything_new():
    f = load_config(profile="preview").features.model_dump()
    assert {k for k, v in f.items() if not v} == EXPERIMENTAL - {"phone_camera"}


def test_features_yaml_matches_code_defaults():
    import yaml

    from coach.core.config import FeaturesCfg
    from coach.core.paths import CONFIG_DIR

    y = yaml.safe_load((CONFIG_DIR / "defaults.yaml").read_text("utf-8"))["features"]
    assert y == FeaturesCfg().model_dump()


def test_feature_flag_from_cli_and_typo():
    assert load_config(cli=["features.gesture=true"]).features.gesture is True
    with pytest.raises(ConfigError, match="gestures"):
        load_config(cli=["features.gestures=true"])


@pytest.mark.parametrize("cli", [["features.vlm_review_auto=true"],
                                 ["features.xp=true"], ["features.rooms=true"], ["features.phone_qr=true"],
                                 ["features.goal_chat=false", "features.goal_chat_llm_rephrase=true"],
                                 ["features.plan_runner=false", "features.bonus_reps=true"]])
def test_feature_dependencies(cli):
    with pytest.raises(ConfigError, match="needs features"):
        load_config(cli=cli)
