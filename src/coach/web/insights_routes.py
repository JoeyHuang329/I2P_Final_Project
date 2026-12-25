"""Optional, read-only analytics routes for the existing Coach web application."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from coach.recording.insights import analyze, history
from coach.web.gate import svc_for

router = APIRouter()


def _root(request):
    svc = svc_for(request)
    return svc.data_dir / svc.cfg.recording.dir_name


def _rows(request):
    """這位玩家的錄檔；只有一位使用者時是全部。"""
    player = getattr(svc_for(request), 'player', None)
    return [r for r in history(_root(request)) if player is None or r['subject'] == player]


@router.get('/insights', response_class=HTMLResponse)
def insights(request: Request):
    svc = svc_for(request)
    rows = _rows(request)
    return request.app.state.templates.TemplateResponse(
        request, 'insights.html', {'rows': rows, 'running': svc.running})


@router.get('/api/insights/{sid}')
def detail(request: Request, sid: str):
    data = analyze(_root(request), sid, _rows(request))
    if data is None:
        raise HTTPException(404, 'Completed workout not found')
    return JSONResponse(data)
