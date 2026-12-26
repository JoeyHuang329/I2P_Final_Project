"""黃金錄檔回歸（T2.8 → W3）：tests/data/golden/ 下每一段都要重播出預期的結果。

目前是三段合成的佔位錄檔；您用 tools/golden.py add 加入自己真人的錄檔後，它們也會在這裡被檢查
（docs/NEEDS_FROM_YOU_v3.md #10）。
"""

import importlib.util
import json

import pytest

from coach.core.paths import REPO_ROOT

spec = importlib.util.spec_from_file_location("golden", REPO_ROOT / "tools" / "golden.py")
golden = importlib.util.module_from_spec(spec)
spec.loader.exec_module(golden)

DIRS = golden.dirs()


def test_there_is_at_least_one_golden_per_exercise():
    ex = {json.loads((d / "expected.json").read_text("utf-8"))["exercise"] for d in DIRS}
    assert {"squat", "pushup", "plank"} <= ex


@pytest.mark.parametrize("d", DIRS, ids=[d.name for d in DIRS])
def test_golden_replays_to_expected(d):
    exp = json.loads((d / "expected.json").read_text("utf-8"))
    assert golden.compare(exp, golden.replay(d)) == []


def test_golden_contains_no_video(tmp_path):
    for d in DIRS:
        assert not list(d.glob("*.mp4")), d
        meta = json.loads((d / "meta.json").read_text("utf-8"))
        assert "config_snapshot" not in meta          # 精簡過，避免把整份 config 帶進 repo


def test_add_keeps_variation_and_replays_with_card(tmp_path):
    """v1 包 C：add() 會把卡片與 K4 開關存進 expected.json，重播時套用（W3 版只存 exercise/view）。"""
    from v1_helpers import run_card

    live, _ = run_card("pu_std", cli=["session.slow_eccentric=true"], seconds=12)
    from coach.core.paths import resolve_dir
    src = sorted((resolve_dir("data", "COACH_DATA_DIR") / "sessions").iterdir())[-1]
    d = golden.add(src, "pu_std_tmp", {"reps_valid": live["reps_valid"]}, "test", root=tmp_path)
    exp = json.loads((d / "expected.json").read_text("utf-8"))
    assert exp["variation"] == "pu_std" and exp["slow_eccentric"] is True
    got = golden.replay(d)
    assert got["variation"] == "pu_std" and got["prescription"]["slow_eccentric"] is True
    assert golden.compare(exp, got) == []
