import os

import numpy as np
import pytest

from coach.core.paths import resolve_dir


@pytest.fixture(autouse=True)
def _isolated_data_dir(tmp_path_factory, monkeypatch):
    """測試永遠不寫進您真正的 COACH_DATA_DIR（D:\\proj\\data）：錄檔、校準、音訊快取都導到暫存區。
    COACH_MODELS_DIR 保留——model 標記的測試需要真的模型檔。"""
    monkeypatch.setenv("COACH_DATA_DIR", str(tmp_path_factory.mktemp("coach_data")))


@pytest.fixture
def rng():
    return np.random.default_rng(0)


def pytest_collection_modifyitems(config, items):
    """camera / model 標記的測試預設跳過；在自己的筆電上用環境變數打開：
         $env:COACH_TEST_CAMERA=1 ; uv run python -m pytest -m camera
    """
    has_cam = os.environ.get("COACH_TEST_CAMERA") == "1"
    has_model = (resolve_dir("models", "COACH_MODELS_DIR") / "pose_landmarker_full.task").exists()
    for it in items:
        if "camera" in it.keywords and not has_cam:
            it.add_marker(pytest.mark.skip(reason="set COACH_TEST_CAMERA=1 to run"))
        if "model" in it.keywords and not has_model:
            it.add_marker(pytest.mark.skip(reason="run tools/fetch_models.py first"))
