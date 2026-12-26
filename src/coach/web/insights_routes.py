"""Optional, read-only analytics routes for the existing Coach web application."""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse

from coach import i18n
from coach.recording.insights import analyze, history
from coach.web.gate import svc_for

router = APIRouter()
PAGE = 'ins.'                                    # every text of the page: i18n keys ins.*


def _root(request):
    svc = svc_for(request)
    return svc.data_dir / svc.cfg.recording.dir_name


def _rows(request):
    """這位玩家的錄檔；只有一位使用者時是全部。"""
    from coach.web.plans import card_name
    from coach.web.routes import catalog
    player = getattr(svc_for(request), 'player', None)
    cat = catalog()
    return [r | {'name': card_name(cat, r['variation']) if r['variation'] in cat else r['variation']}
            for r in history(_root(request)) if player is None or r['subject'] == player]


@router.get('/insights', response_class=HTMLResponse)
def insights(request: Request):
    svc = svc_for(request)
    rows = _rows(request)
    text = {k.removeprefix(PAGE): i18n.t(k) for k in i18n.strings('en') if k.startswith(PAGE)}
    return request.app.state.templates.TemplateResponse(
        request, 'insights.html', {'rows': rows, 'running': svc.running, 'T': text})


@router.get('/api/insights/{sid}')
def detail(request: Request, sid: str):
    data = analyze(_root(request), sid, _rows(request), i18n.get_lang())
    if data is None:
        raise HTTPException(404, 'Completed workout not found')
    for r in data['reps']:
        r['reason_text'] = [i18n.reason(c, data['session']['exercise']) for c in r['reasons']]
    return JSONResponse(data)
