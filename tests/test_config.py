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


@pytest.mark.parametrize("profile", ["laptop_demo", "gpu_full", "headless_eval", "synthetic"])
def test_all_profiles_load(profile):
    load_config(profile=profile)


def test_tier2_off_in_laptop_demo():
    assert load_config(profile="laptop_demo").perception.tier2.enabled is False
