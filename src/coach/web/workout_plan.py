"""Local, catalog-constrained weekly workout planning; the engine still verifies reps."""
from __future__ import annotations

import json
import logging
import re
from http.client import HTTPConnection
from http.client import HTTPException as ProtocolError
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from coach import i18n
from coach.engine.explain import UNMEASURED_CODES
from coach.web import coach_analysis as ca

router = APIRouter()
log = logging.getLogger(__name__)


class PlanRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    goal: Literal['balanced', 'strength', 'conditioning'] = 'balanced'
    level: Literal['beginner', 'regular'] = 'beginner'
    days: Literal[2, 3] = 3
    minutes: Literal[15, 20, 30] = 20
    mat: bool = False
    chair: bool = False
    model: Literal['gemma3:4b', 'gpt-oss:20b'] = ca.DEFAULT_MODEL
    use_ai: bool = True
    sid: str | None = Field(default=None, max_length=200)


DAY_NAMES = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
DAY_INDEX = {2: (0, 3), 3: (0, 2, 5)}
# A family with no card left (see plannable) is replaced by one that was checked with real people.
FALLBACK = {'leg_raise': 'plank', 'burpee': 'jack'}
ROLES = {'squat', 'pushup', 'plank', 'leg_raise', 'jack', 'burpee'}


class InvalidPlan(ValueError):
    """The local model answered but the result is not a usable plan."""


def _word(key, zh, **kwargs):
    return i18n.t('planner.' + key, lang='zh_TW' if zh else 'en', **kwargs)


def plannable(cat, exclude) -> dict:
    """Cards that may be put into a workout automatically; the others can still be practised freely."""
    return {k: c for k, c in cat.items() if k not in exclude}


def _slots(req: PlanRequest, day_index: int):
    if req.goal == 'conditioning':
        families = ['jack', 'squat', 'pushup']
        if req.minutes == 30:
            families.append('burpee' if req.level == 'regular' else 'plank')
        return families
    core = 'plank' if day_index % 2 == 0 or req.goal == 'strength' else 'leg_raise'
    families = ['squat', 'pushup', core]
    if req.minutes == 30:
        families.append('leg_raise' if req.goal == 'strength' else 'jack')
    return families


def _eligible(req, cat, family, evidence=None):
    equipment = {'wall'} | ({'mat'} if req.mat else set()) | ({'chair'} if req.chair else set())
    ceiling = 2 if req.level == 'beginner' else 3
    cards = sorted((c for c in cat.values() if c.exercise == family and c.mvp
                    and c.difficulty <= ceiling and set(c.equipment) <= equipment
                    and (family != 'jack' or c.id == 'jj_step')
                    and (family != 'burpee' or c.id == 'bu_no_jump')),
                   key=lambda c: (c.difficulty, c.id))
    # Low acceptance does not diagnose ability. Offer the easiest available card
    # for that movement as an optional starting point if the user chose to use a set.
    if cards and evidence and evidence.get('exercise') == family and evidence.get('lower_acceptance'):
        lowest = cards[0].difficulty
        cards = [c for c in cards if c.difficulty == lowest]
    return cards


def _layout(req, cat, evidence=None):
    out = []
    for i in range(req.days):
        day = {}                                    # family -> cards; a family appears once per day
        for family in _slots(req, i):
            cards = _eligible(req, cat, family, evidence)
            if not cards and family in FALLBACK:
                family = FALLBACK[family]
                cards = _eligible(req, cat, family, evidence)
            if cards:
                day.setdefault(family, cards)
        if not day:
            raise HTTPException(422, 'No exercise card is available for this plan')
        out.append(list(day.values()))
    return out


def _dose(req, family):
    # The free-text model never sets the dose, time or recovery schedule.
    sets = 1 if req.minutes == 15 else 2
    if family == 'plank':
        return sets, 10 if req.level == 'beginner' else 15, 'seconds'
    if family == 'burpee':
        return sets, 3, 'reps'
    if family == 'jack':
        return sets, 8 if req.level == 'beginner' else 10, 'reps'
    return sets, 5 if req.level == 'beginner' else 8, 'reps'


def _selection(req, layout, zh):
    reason = _word('reason.' + req.goal, zh)
    selections = []
    for day in layout:
        ids = []
        for choices in day:
            if req.level == 'regular':
                preferred = next((c for c in choices if c.axis == 'base'), choices[0])
            else:
                preferred = choices[0]
            ids.append(preferred.id)
        selections.append((ids, reason))
    return _word('overview', zh), selections


def _schema(layout, zh):
    def prose(hi):
        return {'type': 'string', 'minLength': 8 if zh else 20, 'maxLength': hi}
    props = {'overview': prose(260)}
    for i, day in enumerate(layout, 1):
        fields = {f'slot_{j}': {'type': 'string', 'enum': [c.id for c in choices]}
                  for j, choices in enumerate(day, 1)}
        fields['reason'] = prose(200)
        props[f'day_{i}'] = {'type': 'object', 'properties': fields, 'required': list(fields),
                             'additionalProperties': False}
    return {'type': 'object', 'properties': props, 'required': list(props), 'additionalProperties': False}


def _prose(value, hi, zh):
    if not isinstance(value, str):
        raise InvalidPlan('Expected text')
    value = ' '.join(value.split())
    if not (8 if zh else 20) <= len(value) <= hi or not re.search(r'[.!?。！？]$', value):
        raise InvalidPlan('Incomplete explanation')
    if (re.search(r'[{}\[\]\d]|(?i:\b(?:overview|reason|day_|slot_)["”\']?\s*:)', value)
            or re.search(r'(?i)\b(?:and|or|but|because|while|then)\s*[.!?]$', value)
            or re.search(r'(?i)\b(?:push through pain|ignore pain|guaranteed safe|force extra|calories|lose weight|diagnos\w*)\b', value)):
        raise InvalidPlan('Invalid coaching explanation')
    return value


def _parse(raw, layout, zh):
    try:
        envelope = json.loads(raw)
        if envelope.get('done_reason') == 'length' or envelope.get('done') is False:
            raise InvalidPlan('Truncated response')
        result = json.loads(envelope['message']['content'])
        keys = {'overview', *(f'day_{i}' for i in range(1, len(layout) + 1))}
        if not isinstance(result, dict) or set(result) != keys:
            raise InvalidPlan('Incorrect training days')
        overview = _prose(result['overview'], 260, zh)
        selections = []
        for i, day in enumerate(layout, 1):
            row = result[f'day_{i}']
            if not isinstance(row, dict) or set(row) != {'reason', *(f'slot_{j}' for j in range(1, len(day) + 1))}:
                raise InvalidPlan('Wrong exercise slots')
            ids = []
            for j, choices in enumerate(day, 1):
                chosen = row[f'slot_{j}']
                if not isinstance(chosen, str) or chosen not in [c.id for c in choices]:
                    raise InvalidPlan('Exercise not eligible for this slot')
                ids.append(chosen)
            selections.append((ids, _prose(row['reason'], 200, zh)))
        return overview, selections
    except (ValueError, TypeError, KeyError, AttributeError, IndexError) as exc:
        raise InvalidPlan('No complete valid workout plan') from exc


def _request(req, layout, evidence, zh, retry=False):
    language = 'Traditional Chinese (Taiwan)' if zh else 'English'
    prompt = (f'Build a weekly bodyweight workout plan. Write explanations in {language}. '
              'For each day, choose exactly one existing exercise card ID per supplied slot. '
              'Explain how the chosen cards fit the goal and user-selected experience level. '
              'If a measured previous set is supplied, consider its recorded observations without '
              'diagnosing ability, injury or fatigue. The application already sets sets, reps, '
              'hold time and recovery. Do not specify any numbers, dosage, extra exercises, '
              'diet, weight loss, medical claims, or advice to push through discomfort. '
              'Use complete short sentences; do not put JSON keys inside text. Return only the schema.')
    if retry:
        prompt += ' Regenerate the entire plan. Write one short complete sentence per explanation.'
    days = []
    for day in layout:
        days.append([[dict(id=c.id, name=c.names.get('zh_TW' if zh else 'en') or c.id,
                           difficulty=c.difficulty, equipment=c.equipment) for c in choices] for choices in day])
    payload = dict(model=req.model, stream=False, think='low' if req.model == 'gpt-oss:20b' else False,
                   keep_alive=0, format=_schema(layout, zh),
                   options=dict(temperature=.2, num_ctx=4096,
                                num_predict=(2048 if retry else 1536) if req.model == 'gpt-oss:20b'
                                else (1152 if retry else 768)),
                   messages=[dict(role='system', content=prompt), dict(role='user', content=json.dumps(
                       dict(goal=req.goal, level=req.level, minutes=req.minutes, day_slots=days,
                            selected_workout=evidence)))])
    conn = HTTPConnection('127.0.0.1', 11434, timeout=240)
    try:
        conn.request('POST', '/api/chat', json.dumps(payload), {'Content-Type': 'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('Model unavailable')
        return _parse(response.read(131072), layout, zh)
    finally:
        conn.close()


def _generate(req, layout, evidence, zh):
    try:
        try:
            return _request(req, layout, evidence, zh)
        except ConnectionRefusedError:
            from coach.web.ai_setup import ensure_server
            ensure_server(allow_install=False)
            return _request(req, layout, evidence, zh)
    except InvalidPlan:
        log.info('Retrying invalid local workout plan once')
        return _request(req, layout, evidence, zh, retry=True)


def _selected_workout(svc, sid, cat):
    if not sid:
        return None
    try:
        s, _ = ca.load(svc, sid)
        if not s or s.get('source') != 'camera' or s.get('interrupted'):
            return None
        ex = s.get('exercise')
        if ex not in ROLES:
            return None
        n, v = s.get('reps_attempted', 0), s.get('reps_valid', 0)
        if type(n) is int and type(v) is int and 0 < n and 0 <= v <= n:
            flags = [i18n.t(f'coach.label.{k}', 'en') for k, count in (s.get('invalid_reasons') or {}).items()
                     if k in ca.CODES and isinstance(count, int) and count > 0]
            return dict(exercise=ex, variation=s.get('variation') if s.get('variation') in cat else None,
                        accepted=v, attempted=n, flags=flags, lower_acceptance=v/n < .7
                        and not UNMEASURED_CODES & {k for k, c in (s.get('invalid_reasons') or {}).items() if c})
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None


def _render_plan(req, cat, overview, selections, evidence, zh, mode, source):
    names = [_word('day.' + name, zh) for name in DAY_NAMES]
    days = []
    for weekday, (ids, reason) in zip(DAY_INDEX[req.days], selections, strict=True):
        exercises = []
        for card_id in ids:
            c = cat[card_id]
            sets, target, unit = _dose(req, c.exercise)
            exercises.append(dict(id=c.id, name=c.names.get('zh_TW' if zh else 'en') or c.id,
                                  role=_word('role.' + c.exercise, zh), sets=sets, target=target, unit=unit,
                                  bonus=unit == 'reps',      # A4 還會再看品質與疲勞
                                  rest_s=90 if req.level == 'beginner' else 60))
        days.append(dict(weekday=DAY_NAMES[weekday], day=names[weekday], reason=reason, exercises=exercises))
    return dict(mode=mode, source=source, goal=_word('goal.' + req.goal, zh), minutes=req.minutes,
                overview=overview, days=days, rest_days=[n for i, n in enumerate(names) if i not in DAY_INDEX[req.days]],
                prior=dict(accepted=evidence['accepted'], attempted=evidence['attempted'], exercise=evidence['exercise']) if evidence else None,
                note=_word('note', zh))


@router.get('/planner', response_class=HTMLResponse)
def planner(request: Request, sid: str | None = None):
    from coach.web.routes import render
    # Do not load any private recordings on page navigation; the user must opt in.
    return render(request, 'planner.html', sid=sid if sid and len(sid) <= 200 else '')


@router.post('/api/workout-plan')
def workout_plan(request: Request, req: PlanRequest):
    from coach.web.routes import catalog
    if request.headers.get('x-coach-plan') != '1' or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403)
    svc = request.app.state.service
    zh = i18n.get_lang() == 'zh_TW'
    cat = catalog()
    evidence = _selected_workout(svc, req.sid, cat)
    layout = _layout(req, plannable(cat, svc.cfg.web.plan_exclude), evidence)
    overview, selections = _selection(req, layout, zh)
    mode = _word('mode.rules', zh)
    source = 'rules'
    if req.use_ai:
        if not ca.busy.acquire(False):
            mode = _word('mode.busy', zh)
        else:
            try:
                setup = getattr(request.app.state, 'ai_setup', None)
                if svc.running or (setup is not None and setup.running):
                    mode = _word('mode.wait', zh)
                else:
                    overview, selections = _generate(req, layout, evidence, zh)
                    source = 'ai'
                    mode = _word('mode.ai', zh, model=ca.MODELS[req.model])
            except (OSError, ProtocolError, ValueError, RuntimeError, TypeError, KeyError, AttributeError):
                log.warning('Local AI plan unavailable; returning rule-based plan')
                mode = _word('mode.fallback', zh)
            finally:
                ca.busy.release()
    return _render_plan(req, cat, overview, selections, evidence, zh, mode, source)
