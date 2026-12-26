"""建置工具（v1 程式碼包 B）：肌群圖、示範人偶。"""

import numpy as np
from PIL import Image

from coach.build import musclemap
from coach.build.mannequin import FRAMES, render
from coach.kb import load_catalog_with_knowledge
from coach.kb.schema import load_muscles


def test_musclemap_colours_primary_regions():
    muscles = load_muscles()
    img = np.asarray(musclemap.render("front", {"chest": ("primary", "emg")}, muscles))
    red = np.all(img[..., :3] == musclemap.PRIMARY, axis=-1)
    assert red.sum() > 1000
    ys, xs = np.nonzero(red)
    assert 70 * musclemap.SCALE < ys.mean() < 120 * musclemap.SCALE      # 在胸口的高度
    empty = np.asarray(musclemap.render("front", {}, muscles))
    assert not np.all(empty[..., :3] == musclemap.PRIMARY, axis=-1).any()


def test_every_muscle_has_a_region_in_its_view():
    for mid, m in load_muscles().items():
        for v in m["view"]:
            regions = musclemap.load_map(v)["regions"]
            assert all(r in regions for r in m["regions"]), (mid, v)


def test_build_writes_all_cards(tmp_path):
    cat = load_catalog_with_knowledge()
    out = musclemap.build(cat, tmp_path / "m")
    assert len(out) == 2 * len(cat)
    assert Image.open(out[0]).size == (400, 840)


def test_mannequin_loops_and_props():
    cat = load_catalog_with_knowledge()
    frames = render(cat["pu_incline"])
    assert len(frames) == FRAMES
    a, b = np.asarray(frames[0]), np.asarray(frames[FRAMES // 2])
    assert (a != b).any()                                    # 有在動
    from coach.build.mannequin import PROP
    assert np.all(a == PROP, axis=-1).sum() > 200            # 椅子有畫出來
    assert len(render(cat["pl_std"])) == 1                   # 棒式是靜態


def test_committed_images_are_up_to_date():
    """改了 catalog／知識包／人體多邊形／rig 卻沒重新建置 → 這裡會失敗（/health 也會亮黃燈）。
    修正：uv run python -m coach.build musclemap mannequin，再 commit 產物。"""
    import json

    from coach.build import GENERATED_DIR, inputs_hash
    man = json.loads((GENERATED_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert man["inputs_hash"] == inputs_hash()
