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
