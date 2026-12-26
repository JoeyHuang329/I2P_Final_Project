"""tools/review_clip.py on a golden recording (skeleton only, no video)."""
import importlib.util
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "tests" / "data" / "golden" / "syn_squat_lateral_7of10"
spec = importlib.util.spec_from_file_location("review_clip", ROOT / "tools" / "review_clip.py")
rc = importlib.util.module_from_spec(spec)
sys.modules["review_clip"] = rc                      # dataclasses look the module up here
spec.loader.exec_module(rc)


def test_writes_a_diagnosis_that_matches_the_replay(tmp_path, capsys):
    shutil.copytree(GOLDEN, tmp_path / "sessions" / GOLDEN.name)
    out = tmp_path / "reviews"
    assert rc.main(["syn_squat", "--sessions", str(tmp_path / "sessions"), "--out", str(out), "--no-video"]) == 0
    text = (out / GOLDEN.name / "report.md").read_text(encoding="utf-8")
    assert "有效 7／嘗試 10" in text
    assert text.count("| 無效 |") == 3
    assert (out / GOLDEN.name / "sheet.jpg").stat().st_size > 5000
    assert not (out / GOLDEN.name / "review.mp4").exists()


def test_reports_hidden_and_jumping_joints():
    J = rc._idx()
    rows = []
    for i in range(100):
        px, vis = np.zeros((33, 2)), np.ones(33)
        px[[J.shoulder_left, J.shoulder_right]] = [0, 100]
        px[[J.hip_left, J.hip_right]] = [0, 200]
        px[J.ankle_right] = [60 * (i % 20 == 10), 400]            # five spikes: out and back
        vis[J.knee_right] = 0.2 if i < 40 else 1.0
        rows.append(rc.Row(i / 30, -1, True, px, vis, 1.0, "", "counting", "", 0, 0))
    q = {(x["joint"], x["side"]): x for x in rc.joint_quality(rows, ("knee", "ankle"))}
    assert q["knee", "right"]["seen"] == 0.6 and q["knee", "left"]["seen"] == 1.0
    assert q["ankle", "right"]["jumps"] == 10 and q["ankle", "left"]["jumps"] == 0


def test_unknown_name_is_an_error(tmp_path):
    (tmp_path / "s").mkdir()
    assert rc.main(["nope", "--sessions", str(tmp_path / "s")]) == 1
