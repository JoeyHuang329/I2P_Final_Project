"""Check the same start form as the desktop app with synthetic camera frames."""
import pytest
from fastapi.testclient import TestClient

from coach.app.engine_service import EngineService
from coach.eval.replay import replay_cli
from coach.web.app import create_app
from coach.web.routes import catalog


@pytest.mark.parametrize("vid,front", [("sq_chair",False),("sq_std",False),("sq_wide",False),
                                      ("sq_split",False),("sq_std",True)])
def test_live_squat_setup(tmp_path, monkeypatch, vid, front):
    monkeypatch.setenv("COACH_DATA_DIR",str(tmp_path))
    svc=EngineService(profile="synthetic",cli=["web.synthetic_seconds=11"],realtime=False,audio=False)
    with TestClient(create_app(svc), base_url="http://127.0.0.1") as c:
        page=c.get("/variation/"+vid).text
        assert ('name="stance_check"' in page)==(vid!="sq_split")
        data={"variation":vid, "source":"synthetic"}
        if front:
            data["stance_check"]="1"
        response=c.post("/api/start",data=data,follow_redirects=False)
        assert response.status_code == 303
        s=svc.wait(60)
        assert s, svc.last_error
        assert s["reps_valid"] >= 1, s
        assert abs(abs(s["frozen_view"]["phi"])-90)<15
        has_width="width" in s["prescription"]["knobs"]
        assert has_width == (front or vid=="sq_split")
        if vid!="sq_split":
            assert catalog()[vid].setup_view=="frontal"
        summary=c.get("/summary/"+svc.current_id).text
        assert ('name="stance_check"' in summary)==front


def test_replay_keeps_original_view(tmp_path):
    meta={"session":{"variation":"sq_std","side_only_squat":True}}
    assert "session.side_only_squat=true" in replay_cli(meta,tmp_path)
    del meta["session"]["side_only_squat"]
    assert "session.side_only_squat=true" not in replay_cli(meta,tmp_path)
