"""Post-set coaching: measured evidence, exercise-specific cues and optional local AI prose."""
import json
import logging
import math
import re
from http.client import HTTPConnection
from http.client import HTTPException as ProtocolError
from statistics import median
from threading import Lock

from fastapi import APIRouter, HTTPException, Request

from coach import i18n
from coach.app.battle import with_totals
from coach.app.engine_service import EngineFull
from coach.engine.explain import POSTURE_CODES
from coach.recording.insights import tracking_tip
from coach.web.gate import anyone_training, svc_for

router = APIRouter()
MODELS = {'gemma3:4b': 'Gemma 3 4B', 'gpt-oss:20b': 'GPT-OSS 20B (beta)'}
DEFAULT_MODEL = 'gemma3:4b'
# (shortest, longest) text; a Chinese sentence needs fewer characters
LENGTHS = {False: dict(analysis=(30, 600), next_set=(20, 400)), True: dict(analysis=(12, 600), next_set=(8, 400))}
busy = Lock()
log = logging.getLogger(__name__)


class InvalidCoachingResponse(ValueError):
    """Ollama responded, but the review was incomplete or invalid."""


# Codes with a coach.label.* and a coach.tip.* text in i18n.
CODES = {'HALF_REP', 'TOO_FAST', 'BOUNCING', 'LOST_TRACKING', 'TIMEOUT', 'SQ_VALGUS', 'PL_SAG', 'PU_SAG', *POSTURE_CODES}
KNOBS = {'tempo', 'rom', 'width'}


def label_key(code, exercise):
    special = f'label.{code}.{exercise}'
    return special if f'coach.{special}' in i18n.strings('en') else f'label.{code}'


def say(key, **kw):
    return i18n.t('coach.' + key, **kw)


def previous(root, sid, meta):
    session = meta.get('session') or {}
    keys = ('subject_id', 'exercise', 'variation', 'view', 'condition', 'slow_eccentric', 'side_only_squat')
    if not session.get('subject_id') or not session.get('exercise'):
        return
    for p in sorted(root.iterdir(), reverse=True):
        if p.name >= sid or p.is_symlink() or not p.is_dir():
            continue
        try:
            old = metadata(p)
            if old and not old['summary'].get('interrupted') and all(old['session'].get(k) == session.get(k) for k in keys):
                yield old['summary']
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue


def metadata(p):
    f = p / 'meta.json'
    if f.is_symlink() or not f.is_file():
        return
    m = json.loads(f.read_text(encoding='utf8'))
    if (isinstance(m, dict) and m.get('schema_ver') == 1 and m.get('status') == 'complete'
            and isinstance(m.get('summary'), dict)
            and m['summary'].get('source', 'camera') in ('camera', 'remote')
            and m.get('config_snapshot', {}).get('source', {}).get('kind','camera') in ('camera', 'remote')):
        return m


def load(svc, sid):
    root = svc.data_dir / svc.cfg.recording.dir_name
    mem = svc.summaries.get(sid)
    if mem and not mem.get('recording_dir'):
        return mem, []
    # Only open folders discovered on disk.
    p = next((d for d in root.glob('*') if d.name == sid and d.is_dir() and not d.is_symlink()), None)
    m = metadata(p) if p else None
    if not m or getattr(svc, 'player', None) not in (None, m['session'].get('subject_id')):
        return mem, []
    s = dict(mem or m['summary'])
    if not s.get('reps'):
        f = p / 'events.jsonl'
        reps = {}
        if f.is_file() and not f.is_symlink():
            with f.open(encoding='utf8', errors='replace') as log:
                for line in log:
                    try:
                        event = json.loads(line)
                        if event['kind'] == 'rep':
                            r = event['rep']
                            reps[int(r['index'])] = r | {'explain': event.get('explain')}
                    except (TypeError, KeyError, ValueError):
                        continue
        s['reps'] = [reps[k] for k in sorted(reps)]
    from itertools import islice
    return s, list(islice(previous(root, sid, m), 3))


def typical(reps, code):
    """Median measured value of one posture condition, from the engine's own explanation records."""
    found = [f for r in reps for f in ((r.get('explain') or {}).get('findings') or [])
             if f.get('code') == code and isinstance(f.get('measured'), (int, float)) and f.get('limit') is not None]
    unit = {'deg': '°', 'px': ' px', 'ratio': ''}.get(found[0].get('unit')) if found else None
    if unit is None:
        return ''
    digits = 2 if unit == '' else 0
    # The limit can differ within a set (upper or lower edge): quote a pair that was really compared.
    f = sorted(found, key=lambda x: x['measured'])[len(found) // 2]
    return say('ev.typical', m=f"{f['measured']:.{digits}f}", limit=f"{f['limit']:.{digits}f}", unit=unit)


def report(s, prior):
    facts, options = [], []
    fight = s.get('battle')
    if fight:
        fight = with_totals(fight)
        facts.append(say('fact.battle', level=fight['start_level'], n=len(fight['defeated']),
                         damage=fight['total_damage'], best=fight['best']))
    if s.get('interrupted'):
        facts.append(say('fact.interrupted'))
    if s.get('source') in ('synthetic', 'replay'):
        facts.append(say('fact.simulated'))
    if s.get('setup_skipped'):
        facts.append(say('fact.skipped'))
    def add(evidence, action, priority=3):
        options.append(dict(evidence=evidence, action=action, priority=priority))
    exercise = s.get('exercise', '')
    range_cue = say(f'range.{exercise}') if f'coach.range.{exercise}' in i18n.strings('en') else say('tip.HALF_REP')

    hold = s.get('hold')
    if hold:
        total, effective = hold['total_s'], hold['effective_s']
        facts.append(say('fact.hold', effective=f'{effective:.1f}', total=f'{total:.1f}'))
        if total <= 0:
            return facts, []
        if hold.get('breaks'):
            add(say('ev.breaks', n=len(hold['breaks'])), say('tip.breaks'), 1)
        past = [x['hold']['effective_s'] for x in prior if (x.get('hold') or {}).get('total_s')]
        if past:
            facts.append(say('fact.hold_before', s=f'{sum(past)/len(past):.1f}', n=len(past)))
    else:
        n, v = s['reps_attempted'], s['reps_valid']
        facts.append(say('fact.accepted', v=v, n=n, p=f'{v/n:.0%}') if n else say('fact.no_reps', v=v, n=n))
        if not n:
            return facts, []
        past = [x for x in prior if x.get('reps_attempted')]
        if past:
            rate = sum(x['reps_valid'] for x in past)/sum(x['reps_attempted'] for x in past)
            facts.append(say('fact.trend', now=f'{v/n:.0%}', before=f'{rate:.0%}', n=len(past)))
        # BG2: the attempt cut off by walking away to end the set says nothing about the exercise
        reps = [r for r in s.get('reps') or [] if not s.get('trailing') or r.get('index') != s['trailing']]
        good = [r for r in reps if r.get('valid') is True]
        times = [r['t_end']-r['t_start'] for r in good if 't_end' in r and 't_start' in r and r['t_end']>r['t_start']]
        if times:
            facts.append(say('fact.tempo', s=f'{median(times):.2f}'))
        if len(times)>=6 and abs(median(times[-3:])/median(times[:3])-1) >= .2:
            add(say('ev.pace', a=f'{median(times[:3]):.2f}', b=f'{median(times[-3:]):.2f}'), say('tip.pace'))
        if s.get('exercise') in ('squat','pushup'):
            angles = [r['rom_min'] for r in good if isinstance(r.get('rom_min'),(int,float)) and math.isfinite(r['rom_min'])]
            if angles:
                joint = say('angle.' + s['exercise'])
                facts.append(say('fact.angle', joint=joint, a=f'{median(angles):.0f}'))
                partial = [r['rom_min'] for r in reps if 'HALF_REP' in (r.get('reasons') or [])
                           and isinstance(r.get('rom_min'), (int, float)) and math.isfinite(r['rom_min'])]
                if partial:
                    facts.append(say('fact.angle_partial', joint=joint, a=f'{median(partial):.0f}'))
        if len(reps)==n and n>=6:
            a,b = [sum(r.get('valid') is True for r in part) for part in (reps[:3],reps[-3:])]
            if a-b >= 2:
                add(say('ev.fade', a=a, b=b), say('tip.fade'), 4)
    for key,label in [('invalid_reasons','rejected'),('detections','alerts')]:
        for code,count in sorted((s.get(key) or {}).items(),key=lambda pair:-pair[1]):
            if not count:
                continue
            if code not in CODES:
                facts.append(say(f'fact.other.{label}', code=code, n=count))
                continue
            repeat = sum(bool((x.get(key) or {}).get(code)) for x in prior)
            suffix = say('ev.repeat', n=repeat) if repeat else ''
            action = (range_cue if code == 'HALF_REP' else tracking_tip(exercise) if code == 'LOST_TRACKING'
                      else say(f'tip.{code}'))
            measured = typical(s.get('reps') or [], code) if code in POSTURE_CODES else ''
            add(say(f'ev.{label}', label=say(label_key(code, s.get('exercise'))), n=count)+measured+suffix, action,
                0 if code == 'LOST_TRACKING' else 1 if key == 'invalid_reasons' else 2)
    for k,item in ((s.get('prescription') or {}).get('knobs') or {}).items():
        if k in KNOBS and item.get('n') and item['ok']<item['n']:
            # A half-rep and missed ROM check frequently describe the same issue.
            if k == 'rom' and (s.get('invalid_reasons') or {}).get('HALF_REP'):
                facts.append(say('fact.rom', ok=item['ok'], n=item['n']))
            else:
                add(say('ev.knob', label=say(f'label.{k}'), ok=item['ok'], n=item['n']),
                    range_cue if k == 'rom' else say(f'tip.{k}'), 2)
    if s.get('frames') and s.get('pose_ok',s['frames'])/s['frames']<.8:
        add(say('ev.pose', p=f"{s['pose_ok']/s['frames']:.0%}"),tracking_tip(exercise), 0)
    if not options:
        add(say('ev.none'), say('tip.none'))
    options.sort(key=lambda option: option['priority'])
    for option in options:
        del option['priority']
    return facts, options


def choose(facts, options, model=DEFAULT_MODEL, context=None):
    try:
        try:
            return _choose(facts, options, model, context)
        except ConnectionRefusedError:
            from coach.web.ai_setup import ensure_server
            try:
                ensure_server(allow_install=False)
            except RuntimeError as exc:
                raise ValueError(str(exc)) from exc
            return _choose(facts, options, model, context)
    except InvalidCoachingResponse:
        log.info('Incomplete or invalid local coaching response; retrying once')
        return _choose(facts, options, model, context, retry=True)


def _choose(facts, options, model=DEFAULT_MODEL, context=None, *, retry=False):
    if model not in MODELS:
        raise ValueError('unsupported model')
    ids = list(range(len(options)))
    zh = i18n.get_lang() == 'zh_TW'                  # one language for prompt, schema and checks
    schema = {
        'type': 'object',
        'properties': {
            'priority': {'type': 'integer', 'enum': ids},
            'analysis': {'type': 'string', 'minLength': LENGTHS[zh]['analysis'][0], 'maxLength': 600},
            'next_set': {'type': 'string', 'minLength': LENGTHS[zh]['next_set'][0], 'maxLength': 400},
        },
        'required': ['priority', 'analysis', 'next_set'],
        'additionalProperties': False,
    }
    prompt = say('prompt')
    if retry:
        prompt += ' ' + say('prompt.retry')
    budget = (1536 if retry else 1024) if model == 'gpt-oss:20b' else (768 if retry else 512)
    payload = dict(
        model=model, stream=False, think="low" if model == "gpt-oss:20b" else False,
        keep_alive=0, format=schema,
        options=dict(temperature=0.2, num_predict=budget,
                     num_ctx=4096),
        messages=[dict(role='system', content=prompt), dict(role='user', content=json.dumps(
            dict(workout=context or {}, facts=facts, choices=dict(enumerate(options))), ensure_ascii=False))],      # escaped Chinese is unreadable to the model
    )
    conn = HTTPConnection('127.0.0.1',11434,timeout=240)
    try:
        conn.request('POST','/api/chat',json.dumps(payload),{'Content-Type':'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('model unavailable')
        raw = response.read(65536)
        try:
            return _validate_response(raw, ids, zh, (facts, options))
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            raise InvalidCoachingResponse('model did not return a complete usable review') from exc
    finally:
        conn.close()


def _check_chinese(value):
    """Traditional Chinese prose that reads as finished and does not tell anybody to ignore pain."""
    han = re.findall(r'[\u4e00-\u9fff]', value)
    if len(han) < .6 * len(re.sub(r'[\W\d_]', '', value)):
        raise ValueError('not written in Chinese')
    try:
        ''.join(han).encode('cp950')                 # Simplified characters are not in this code page
    except UnicodeEncodeError as exc:
        raise ValueError('Simplified Chinese') from exc
    if not re.search(r'[.!?\u3002\uff01\uff1f]$', value) or re.search(i18n.t('coach.check.unfinished', 'zh_TW'), value):
        raise ValueError('unfinished coaching sentence')
    if re.search(i18n.t('coach.check.unsafe', 'zh_TW'), value):
        raise ValueError('unsafe coaching text')


def _numbers(text):
    return {float(x) for x in re.findall(r'\d+(?:\.\d+)?', text)}


def _pairs(text):
    han = re.sub(r'[^\u4e00-\u9fff]', '', text)
    return [han[i:i + 2] for i in range(len(han) - 1)]


def _check_grounded(prose, basis, i, zh):
    """Small models invent results ("7 of 8" when all 8 counted): keep only what the measurements support."""
    facts, options = basis
    pair = options[i]['evidence'] + ' ' + options[i]['action']
    everything = ' '.join([*facts, *(o['evidence'] + ' ' + o['action'] for o in options)])
    for key, value in prose.items():
        if not _numbers(value) <= _numbers(pair if zh and key == 'next_set' else everything):
            raise ValueError('number that was not measured')
    if zh:
        if any(re.search(i18n.t('coach.check.unmeasured', 'zh_TW'), v) for v in prose.values()):
            raise ValueError('claims something that is not measured')
        said, known = _pairs(prose['next_set']), set(_pairs(pair))
        if sum(p in known for p in said) < .5 * len(said):
            raise ValueError('next step does not follow the chosen cue')


def _validate_response(raw, ids, zh=False, basis=None):
    envelope = json.loads(raw)
    if envelope.get('done_reason') == 'length' or envelope.get('done') is False:
        raise ValueError('model response was truncated')
    result = json.loads(envelope['message']['content'])
    if not isinstance(result, dict) or set(result) != {'priority', 'analysis', 'next_set'}:
        raise ValueError('invalid review fields')
    i = result['priority']
    if type(i) is not int or i not in ids:
        raise ValueError('invalid choice')
    # Keep the original evidence and vetted action visible even when the model writes prose.
    # Reject malformed, repetitive, or clearly unsafe responses and fall back to the cues.
    prose = {}
    for key, (lo, hi) in LENGTHS[zh].items():
        value = result[key]
        if not isinstance(value, str) or not lo <= len(value.strip()) <= hi:
            raise ValueError('invalid coaching text')
        value = ' '.join(value.split())
        if re.search(r'(?i)\b(?:priority|analysis|next_set)["”’\']?\s*:', value):
            raise ValueError('JSON formatting leaked into coaching text')
        if zh:
            _check_chinese(value)
        elif not re.search(r'[.!?]$', value) or re.search(r'(?i)\b(?:and|or|but|because|while|then)\s*[.!?]$', value):
            raise ValueError('unfinished coaching sentence')
        if re.search(r'(?i)\b(push through pain|ignore pain|force yourself|guaranteed safe)\b', value):
            raise ValueError('unsafe coaching text')
        prose[key] = value
    if prose['analysis'].casefold() == prose['next_set'].casefold():
        raise ValueError('repetitive coaching text')
    if basis is not None:
        _check_grounded(prose, basis, i, zh)
    return i, prose


def in_cloud(svc):
    return bool(getattr(getattr(getattr(svc, 'cfg', None), 'cloud', None), 'enabled', False))


def _measured(svc, sid):
    try:
        s, prior = load(svc,sid)
        if not s:
            raise HTTPException(404, say('err.missing'))
        return s, *report(s,prior)
    except (OSError,ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as exc:
        raise HTTPException(422, say('err.unreadable')) from exc


@router.post('/api/coach-analysis/{sid}')
def analyse(request:Request, sid:str, model:str=DEFAULT_MODEL):
    svc = svc_for(request)
    if request.headers.get('x-coach-review') != '1' or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403)
    if model not in MODELS:
        raise HTTPException(400, say('err.model'))
    if in_cloud(svc):             # no language model there: nothing to wait for
        s, facts, options = _measured(svc, sid)
        return dict(mode=i18n.t('cloud.review_mode') if options else say('mode.no_attempts'), facts=facts, tips=options)
    if not busy.acquire(False):
        raise HTTPException(409, say('err.busy'))
    try:
        if anyone_training(request.app):
            raise HTTPException(409, say('err.running'))
        s, facts, options = _measured(svc, sid)
        mode = say('mode.no_attempts')
        if options and request.headers.get('x-coach-preview') == '1':
            return dict(mode=say('mode.preview', model=MODELS[model]),facts=facts,tips=options)
        coaching = None
        setup = getattr(request.app.state, 'ai_setup', None)
        if options and setup is not None and setup.running:
            return dict(mode=say('mode.setup'),
                        facts=facts, tips=options, model=model, coaching=None)
        if options:
            try:
                context = {k: s[k] for k in ('exercise', 'variation', 'source') if k in s}
                if i18n.get_lang() == 'zh_TW':       # an English card id in the prompt ends up in the prose
                    context.pop('variation', None)
                    context['exercise'] = i18n.t(f"web.exercise.{s.get('exercise')}")
                index, coaching = choose(facts,options,model,context)
                options.insert(0,options.pop(index))
                mode = say('mode.ai', model=MODELS[model])
            except InvalidCoachingResponse:
                log.warning('Local coaching unavailable: two invalid responses')
                mode = say('mode.invalid')
            except (OSError,ProtocolError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
                log.warning('Local coaching unavailable: %s', type(exc).__name__)
                mode = say('mode.offline', model=model)
        return dict(mode=mode, facts=facts, tips=options, model=model, coaching=coaching)
    finally:
        busy.release()


def start_without_analysis(service, *args, **kwargs):
    """Serialize workout startup against model inference, without waiting on AI."""
    wait = 3 if in_cloud(service) else 0                 # other visitors start too; nobody runs a model there
    if not busy.acquire(timeout=wait):
        raise HTTPException(409, say('err.start_blocked'))
    try:
        return service.start(*args, **kwargs)
    except EngineFull as exc:
        raise HTTPException(409, i18n.t('cloud.full' if in_cloud(service) else 'player.full')) from exc
    finally:
        busy.release()
