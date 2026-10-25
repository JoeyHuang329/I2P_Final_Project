"""紀律測試與架構測試（附錄B §12）。前兩個從第一天就必須綠著。"""

import ast
import re

import pytest

from coach.core.paths import REPO_ROOT

SRC = REPO_ROOT / "src" / "coach"
# 這兩個檔案「本來就是」骨架定義本身，允許出現數字索引
INDEX_WHITELIST = {"skeletons.py", "rig.py"}
CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")


def _py_files():
    return sorted(SRC.rglob("*.py"))


def test_no_hardcoded_joint_indices():
    """src/ 底下不准出現 kp[23]、kp2d[11]、vis[29] 這種寫死的索引。"""
    pat = re.compile(r"\b(?:kp|kp2d|kp3d|kp_px|vis|px|pts)\s*\[\s*\d+\s*\]")
    bad = []
    for p in _py_files():
        if p.name in INDEX_WHITELIST:
            continue
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("#", 1)[0]
            if pat.search(code):
                bad.append(f"{p.relative_to(REPO_ROOT)}:{i}  {line.strip()}")
    assert not bad, "hard-coded joint indices:\n" + "\n".join(bad)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def test_no_cjk_string_literals_in_src():
    """使用者可見字串必須走 i18n（W3 起）。中文註解與 docstring 可以，字串常數不行。

    用 AST 而不是逐行 regex：附錄B 的 regex 版本會誤判多行 docstring 的中間行，
    也抓不到跨行的字串。
    """
    bad = []
    for p in _py_files():
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = _docstring_nodes(tree)
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if id(node) not in docs and CJK.search(node.value):
                    bad.append(f"{p.relative_to(REPO_ROOT)}:{node.lineno}  {node.value[:40]!r}")
    assert not bad, "hard-coded CJK strings:\n" + "\n".join(bad)


def test_registries_populated_by_explicit_list():
    from coach.core.registry import FRAME_SOURCES, POSE_BACKENDS
    from coach.plugins import load_all

    load_all()
    assert {"mediapipe", "synthetic"} <= set(POSE_BACKENDS.keys())
    assert {"camera", "video", "synthetic"} <= set(FRAME_SOURCES.keys())


@pytest.mark.parametrize("backend", ["mediapipe", "synthetic"])
def test_can_swap_tier1_backend_by_config_only(backend):
    from coach.core.config import load_config
    from coach.core.registry import POSE_BACKENDS
    from coach.plugins import load_all

    load_all()
    cfg = load_config(cli=[f"perception.tier1.backend={backend}"])
    assert POSE_BACKENDS.key_of(cfg.perception.tier1) == backend
    assert backend in POSE_BACKENDS


def test_duplicate_registration_rejected():
    from coach.core.registry import Registry

    r = Registry("x")

    @r.register("a")
    class A: ...

    with pytest.raises(KeyError):
        @r.register("a")
        class B: ...


def test_pipeline_runs_without_camera_model_or_tier2():
    """W4 起會換成 test_pipeline_works_without_tier2（replay 版）；W1 先用合成來源守住同一件事：
    主管線不依賴 Tier-2、不依賴攝影機、不依賴模型檔。"""
    from coach.app.live import run
    from coach.core.config import load_config

    cfg = load_config(profile="synthetic", cli=["source.synthetic.seconds=2"])
    assert cfg.perception.tier2.enabled is False
    s = run(cfg, headless=True)
    assert s.frames == 60 and s.pose_ok == 60


def test_mediapipe_backend_fails_loudly_without_model(tmp_path, monkeypatch):
    """缺模型檔時要在建構時清楚報錯並告訴使用者怎麼補，而不是第一幀才崩潰。

    環境變數 COACH_MODELS_DIR 優先於參數（resolve_dir 的設計：使用者層級的設定勝過 config 預設）。
    bootstrap 會在您的筆電設這個變數，所以測試必須先把它拿掉，否則會找到真的模型而不報錯
    （W3 前在 Windows 上失敗、CI 上通過的原因）。
    """
    from coach.core.config import load_config
    from coach.core.registry import POSE_BACKENDS
    from coach.perception.models import ModelMissingError
    from coach.plugins import load_all

    monkeypatch.delenv("COACH_MODELS_DIR", raising=False)
    load_all()
    cfg = load_config()
    with pytest.raises(ModelMissingError, match="fetch_models"):
        POSE_BACKENDS.build(cfg.perception.tier1, models_dir=str(tmp_path))


@pytest.mark.model
def test_mediapipe_backend_runs_on_blank_frame():
    import numpy as np

    from coach.core.config import load_config
    from coach.core.registry import POSE_BACKENDS
    from coach.plugins import load_all
    from coach.source.base import RawFrame

    load_all()
    cfg = load_config()
    be = POSE_BACKENDS.build(cfg.perception.tier1, models_dir=cfg.paths.models_dir)
    for i in range(3):
        pf = be.infer(RawFrame(ts=i / 30, bgr=np.zeros((720, 1280, 3), np.uint8), frame_idx=i))
        assert not pf.ok and pf.image_wh == (1280, 720)
    be.close()
