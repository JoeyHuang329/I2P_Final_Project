"""Optional, read-only analytics routes for the existing Coach web application."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from coach.recording.insights import analyze, history

router = APIRouter()


def _root(request):
    svc = request.app.state.service
    return svc.data_dir / svc.cfg.recording.dir_name


@router.get('/insights', response_class=HTMLResponse)
def insights(request: Request):
    svc = request.app.state.service
    rows = history(_root(request))
    return request.app.state.templates.TemplateResponse(
        request, 'insights.html', {'rows': rows, 'running': svc.running})


@router.get('/api/insights/{sid}')
def detail(request: Request, sid: str):
    data = analyze(_root(request), sid)
    if data is None:
        raise HTTPException(404, 'Completed workout not found')
    return JSONResponse(data)
