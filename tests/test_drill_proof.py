"""docs/CHANGE_DRILLS.md 的證明工具：每一題都跑得動，而且真的跟著設定變。"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import drill_proof  # noqa: E402

DOC = (Path(__file__).resolve().parents[1] / "docs" / "CHANGE_DRILLS.md").read_text(encoding="utf-8")


def out(capsys, *argv):
    assert drill_proof.main(list(argv)) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize("topic,setting,before,after", [
    ("squat", ["engine.fsm.squat.bottom_enter=85", "engine.fsm.squat.bottom_exit=95"], "counted 3 of 6", "counted 2 of 6"),
    ("sag", ["engine.detectors.PL_SAG.thresholds.max_deg=5"], "hips sag  7 deg  ->  silent", "hips sag  7 deg  ->  warning"),
    ("boss", ["battle.hp_base=100"], "[60, 80, 100, 120, 140]", "[120, 140, 160, 180, 200]"),
    ("menu", ["web.plan_exclude=[pu_std]"], "15 of 22", "21 of 22"),
    ("card", ["ui.explain_card_s=8"], "for 4.0 s", "for 8.0 s"),
    ("relock", ["perception.tier1.relock_after_s=5"], "after 1.6 s", "after 5.1 s"),
    ("light", ["setup.min_luma=65"], "50: pass", "50: fail")])
def test_proof_follows_the_setting(capsys, tmp_path, monkeypatch, topic, setting, before, after):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    assert before in out(capsys, topic)
    assert after in out(capsys, topic, *[x for s in setting for x in ("--set", s)])


def test_proof_of_content_and_code(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path))
    assert "['arms.triceps']" in out(capsys, "words", "想練三頭")
    assert "再蹲低一點" in out(capsys, "cue") and "'squat': 5" in out(capsys, "dose")


def test_every_topic_is_in_the_document(capsys):
    assert all(f"drill_proof.py {t}" in DOC for t in drill_proof.TOPICS)
    assert "topics:" in out(capsys)


def test_the_lines_to_look_for_exist():
    """文件寫的「找這一行」還在。"""
    root = Path(__file__).resolve().parents[1]
    cfg = (root / "config" / "defaults.yaml").read_text(encoding="utf-8")
    for line in ("bottom_enter: 95", "bottom_exit: 105", "thresholds: {max_deg: 8.0}", "hp_base: 40", "plan_exclude: [lr_double,", "explain_card_s: 4.0",
                 "relock_after_s: 1.5", "min_luma: 45"):
        assert line in cfg and line.split(" [")[0] in DOC, line
    assert "return 5 if beginner else 8" in (root / "src" / "coach" / "engine" / "standards.py").read_text(encoding="utf-8")
