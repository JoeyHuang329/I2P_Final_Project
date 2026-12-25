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

from coach.app.battle import with_totals
from coach.recording.insights import POSTURE_TIPS, tracking_tip

router = APIRouter()
MODELS = {'gemma3:4b': 'Gemma 3 4B', 'gpt-oss:20b': 'GPT-OSS 20B'}
DEFAULT_MODEL = 'gemma3:4b'
busy = Lock()
log = logging.getLogger(__name__)


class InvalidCoachingResponse(ValueError):
    """Ollama responded, but the review was incomplete or invalid."""


TIPS = {
    'HALF_REP': 'Complete the movement shown on the exercise card before starting another repetition.',
    'TOO_FAST': 'Use a steady count through the effort phase instead of rushing it.',
    'BOUNCING': 'Slow the lowering phase and make the change of direction smooth.',
    'LOST_TRACKING': tracking_tip(None),      # report() names the joints of the exercise
    'TIMEOUT': 'Check the start and finish positions in the demo before repeating the movement.',
    'SQ_VALGUS': 'Review knee alignment in the replay and compare it with your stance in the demo.',
    'PL_SAG': 'Review your shoulder, hip and ankle alignment in side view.',
    'PU_SAG': 'Check whether your shoulders and hips move together in the replay.',
    'tempo': 'Match the timing shown on the exercise card.',
    'rom': 'Repeat the movement with a comfortable, consistent range that matches your selected variation.',
    'width': 'Check your starting hand or foot spacing against the card.',
    **POSTURE_TIPS,
}

# These cues explain the engine's movement endpoints, not medical judgments.
RANGE_CUES = {
    'squat': 'Bend at your hips and knees to the comfortable depth shown on your selected squat card, then return to the starting position before repeating. Do not force extra depth.',
    'pushup': 'Lower and return to the start position shown for your selected push-up variation. Finish each controlled repetition before beginning the next.',
    'leg_raise': 'Raise and lower your legs through the comfortable range shown on your selected card. Reset to the starting position before repeating.',
    'jack': 'Complete both the open and closed positions shown in the jumping-jack demo before starting again.',
    'burpee': 'Complete each stage of the selected burpee variation and return to its starting position before repeating.',
}
LABELS = {
    'HALF_REP': 'Incomplete movement', 'TOO_FAST': 'Too fast',
    'BOUNCING': 'Abrupt change of direction', 'LOST_TRACKING': 'Tracking lost',
    'TIMEOUT': 'Movement timeout', 'SQ_VALGUS': 'Knee alignment alert',
    'PL_SAG': 'Plank alignment alert', 'PU_SAG': 'Push-up alignment alert',
    'KNEE_BENT': 'Knee not straight', 'KNEE_ANGLE_OFF': 'Knee bend outside the card range',
    'LEG_NOT_DOWN': 'Resting leg lifted', 'LEGS_UNEVEN': 'Legs not moving together',
    'LEG_BELOW_HIP': 'Knee below hip level', 'TRUNK_NOT_FLAT': 'Torso not lying flat',
    'TRUNK_NOT_UPRIGHT': 'Torso not upright', 'BODY_TOO_SMALL': 'Body too small or side-on in the picture',
    'OUT_OF_POSITION': 'Left the exercise position',
    'rom': 'Movement range', 'tempo': 'Movement timing', 'width': 'Starting stance',
}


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
            and m['summary'].get('source', 'camera') == 'camera'
            and m.get('config_snapshot', {}).get('source', {}).get('kind','camera') == 'camera'):
        return m


def load(svc, sid):
    root = svc.data_dir / svc.cfg.recording.dir_name
    mem = svc.summaries.get(sid)
    if mem and not mem.get('recording_dir'):
        return mem, []
    # Only open folders discovered on disk.
    p = next((d for d in root.glob('*') if d.name == sid and d.is_dir() and not d.is_symlink()), None)
    m = metadata(p) if p else None
    if not m:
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
    return f" Typically measured {f['measured']:.{digits}f}{unit}, limit {f['limit']:.{digits}f}{unit}."


def report(s, prior):
    facts, options = [], []
    fight = s.get('battle')
    if fight:
        fight = with_totals(fight)
        facts.append(f"Boss battle from level {fight['start_level']}: {len(fight['defeated'])} defeated, "
                     f"{fight['total_damage']} total damage, best combo {fight['best']}.")
    if s.get('interrupted'):
        facts.append('This workout was interrupted; measurements are partial.')
    if s.get('source') in ('synthetic', 'replay'):
        facts.append('This is a simulated or replayed set, not a new camera workout.')
    def add(evidence, action, priority=3):
        options.append(dict(evidence=evidence, action=action, priority=priority))
    exercise = s.get('exercise', '')
    range_cue = RANGE_CUES.get(exercise, TIPS['HALF_REP'])

    hold = s.get('hold')
    if hold:
        total, effective = hold['total_s'], hold['effective_s']
        facts.append(f'{effective:.1f} of {total:.1f} seconds counted toward the hold.')
        if total <= 0:
            return facts, []
        if hold.get('breaks'):
            add(f"{len(hold['breaks'])} hold interruptions.", 'Reset to the position shown on the plank card. When your position changes or tracking drops, pause and reposition before continuing.', 1)
        past = [x['hold']['effective_s'] for x in prior if (x.get('hold') or {}).get('total_s')]
        if past:
            facts.append(f'Previous matching hold averaged {sum(past)/len(past):.1f} effective seconds across {len(past)} set(s).')
    else:
        n, v = s['reps_attempted'], s['reps_valid']
        facts.append(f'{v} of {n} reps accepted' + (f' ({v/n:.0%}).' if n else '.'))
        if not n:
            return facts, []
        past = [x for x in prior if x.get('reps_attempted')]
        if past:
            rate = sum(x['reps_valid'] for x in past)/sum(x['reps_attempted'] for x in past)
            facts.append(f'Acceptance {v/n:.0%} vs {rate:.0%} across {len(past)} earlier matching set(s) by subject ID.')
        reps = s.get('reps') or []
        good = [r for r in reps if r.get('valid') is True]
        times = [r['t_end']-r['t_start'] for r in good if 't_end' in r and 't_start' in r and r['t_end']>r['t_start']]
        if times:
            facts.append(f'Median accepted rep time {median(times):.2f} s.')
        if len(times)>=6 and abs(median(times[-3:])/median(times[:3])-1) >= .2:
            add(f'First vs last three accepted reps took a median {median(times[:3]):.2f} vs {median(times[-3:]):.2f} s.',
                'Compare the first and last reps in replay. Try a steady count if the change was unintentional.')
        if s.get('exercise') in ('squat','pushup'):
            angles = [r['rom_min'] for r in good if isinstance(r.get('rom_min'),(int,float)) and math.isfinite(r['rom_min'])]
            if angles:
                joint = 'knee' if s['exercise']=='squat' else 'elbow'
                facts.append(f'Median minimum {joint} angle across accepted reps was {median(angles):.0f}°.')
                partial = [r['rom_min'] for r in reps if 'HALF_REP' in (r.get('reasons') or [])
                           and isinstance(r.get('rom_min'), (int, float)) and math.isfinite(r['rom_min'])]
                if partial:
                    facts.append(f'Median minimum {joint} angle on incomplete attempts was {median(partial):.0f}°.')
        if len(reps)==n and n>=6:
            a,b = [sum(r.get('valid') is True for r in part) for part in (reps[:3],reps[-3:])]
            if a-b >= 2:
                add(f'{a}/3 attempts accepted at the start and {b}/3 at the end.',
                    'Try to finish with the same controlled movement as you started. Pause and rest if needed; the cause of the change is not measured.', 4)
    for key,label in [('invalid_reasons','rejected reps'),('detections','alerts')]:
        for code,count in sorted((s.get(key) or {}).items(),key=lambda pair:-pair[1]):
            if not count:
                continue
            if code not in TIPS:
                facts.append(f'{code} · {count} {label}.')
                continue
            repeat = sum(bool((x.get(key) or {}).get(code)) for x in prior)
            suffix = f' Also flagged in {repeat} earlier matching set(s).' if repeat else ''
            action = (range_cue if code == 'HALF_REP' else tracking_tip(exercise) if code == 'LOST_TRACKING'
                      else TIPS[code])
            measured = typical(s.get('reps') or [], code) if code in POSTURE_TIPS else ''
            add(f'{LABELS[code]}: {count} {label}.'+measured+suffix, action,
                0 if code == 'LOST_TRACKING' else 1 if key == 'invalid_reasons' else 2)
    for k,item in ((s.get('prescription') or {}).get('knobs') or {}).items():
        if k in TIPS and item.get('n') and item['ok']<item['n']:
            # A half-rep and missed ROM check frequently describe the same issue.
            if k == 'rom' and (s.get('invalid_reasons') or {}).get('HALF_REP'):
                facts.append(f"Movement range matched the selected card on {item['ok']} of {item['n']} checks.")
            else:
                add(f"{LABELS[k]} matched the selected card on {item['ok']} of {item['n']} checks.",
                    range_cue if k == 'rom' else TIPS[k], 2)
    if s.get('frames') and s.get('pose_ok',s['frames'])/s['frames']<.8:
        add(f"Pose found in {s['pose_ok']/s['frames']:.0%} of frames, including setup.",tracking_tip(exercise), 0)
    if not options:
        add('No specific correction identified from available measurements.',
            'Keep the same controlled movement and comfortable range of motion on your next set.')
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
    schema = {
        'type': 'object',
        'properties': {
            'priority': {'type': 'integer', 'enum': ids},
            'analysis': {'type': 'string', 'minLength': 30, 'maxLength': 600},
            'next_set': {'type': 'string', 'minLength': 20, 'maxLength': 400},
        },
        'required': ['priority', 'analysis', 'next_set'],
        'additionalProperties': False,
    }
    prompt = (
        'You are a supportive bodyweight exercise coach writing a short post-set review. '
        'The user already sees their statistics. Explain what mattered and why; do not merely '
        'repeat all numbers or say to check the card. Choose one priority from the numbered '
        'evidence/cue pairs, prioritizing lost tracking if visibility is poor, then recurring '
        'rejection causes; small early/late differences are not proof of fatigue. '
        'Write analysis in 2-3 natural sentences, recognizing something that went well if '
        'supported. Write next_set in 1-2 concrete sentences using ONLY the supplied vetted '
        'movement cues, adapted to the exercise. Explain uncertain evidence as a camera '
        'measurement, not a definitive form judgment. Do not invent angles, measurements, '
        'injuries, fatigue, muscles, targets, rep counts, timelines, health claims, or new '
        'exercise instructions. Do not recommend pushing through pain or forcing range. '
        'If simulated or replayed, explicitly say so. Plain text, no markdown. Return JSON.'
    )
    if retry:
        prompt += (' Regenerate the entire review from the supplied evidence. Keep analysis to '
                   'two short, complete sentences and next_set to one complete sentence. '
                   'Put only the prose inside each string; do not repeat JSON field names '
                   'inside strings. Finish every sentence before closing the JSON object.')
    budget = (1536 if retry else 1024) if model == 'gpt-oss:20b' else (768 if retry else 512)
    payload = dict(
        model=model, stream=False, think="low" if model == "gpt-oss:20b" else False,
        keep_alive=0, format=schema,
        options=dict(temperature=0.2, num_predict=budget,
                     num_ctx=4096),
        messages=[dict(role='system', content=prompt), dict(role='user', content=json.dumps(
            dict(workout=context or {}, facts=facts, choices=dict(enumerate(options)))))],
    )
    conn = HTTPConnection('127.0.0.1',11434,timeout=240)
    try:
        conn.request('POST','/api/chat',json.dumps(payload),{'Content-Type':'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('model unavailable')
        raw = response.read(65536)
        try:
            return _validate_response(raw, ids)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError) as exc:
            raise InvalidCoachingResponse('model did not return a complete usable review') from exc
    finally:
        conn.close()


def _validate_response(raw, ids):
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
    for key, lo, hi in [('analysis', 30, 600), ('next_set', 20, 400)]:
        value = result[key]
        if not isinstance(value, str) or not lo <= len(value.strip()) <= hi:
            raise ValueError('invalid coaching text')
        value = ' '.join(value.split())
        if re.search(r'(?i)\b(?:priority|analysis|next_set)["”’\']?\s*:', value):
            raise ValueError('JSON formatting leaked into coaching text')
        if not re.search(r'[.!?]$', value) or re.search(r'(?i)\b(?:and|or|but|because|while|then)\s*[.!?]$', value):
            raise ValueError('unfinished coaching sentence')
        if re.search(r'(?i)\b(push through pain|ignore pain|force yourself|guaranteed safe)\b', value):
            raise ValueError('unsafe coaching text')
        prose[key] = value
    if prose['analysis'].casefold() == prose['next_set'].casefold():
        raise ValueError('repetitive coaching text')
    return i, prose


@router.post('/api/coach-analysis/{sid}')
def analyse(request:Request, sid:str, model:str=DEFAULT_MODEL):
    svc = request.app.state.service
    if request.headers.get('x-coach-review') != '1' or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403)
    if model not in MODELS:
        raise HTTPException(400, 'Choose Gemma 3 4B or GPT-OSS 20B.')
    if not busy.acquire(False):
        raise HTTPException(409,'Finish the current workout or analysis first.')
    try:
        if svc.running:
            raise HTTPException(409,'Finish the current workout first.')
        try:
            s, prior = load(svc,sid)
            if not s:
                raise HTTPException(404,'No completed summary available.')
            facts, options = report(s,prior)
        except (OSError,ValueError,KeyError,TypeError,AttributeError,ArithmeticError) as exc:
            raise HTTPException(422,'This recording is incomplete or unreadable.') from exc
        mode = 'No measured attempts yet. Check the setup and finish a set.'
        if options and request.headers.get('x-coach-preview') == '1':
            return dict(mode='Rule-based preview · '+MODELS[model]+' is analysing your set…',facts=facts,tips=options)
        coaching = None
        setup = getattr(request.app.state, 'ai_setup', None)
        if options and setup is not None and setup.running:
            return dict(mode='Rule-based tips · AI setup is still running. Try again after the download finishes.',
                        facts=facts, tips=options, model=model, coaching=None)
        if options:
            try:
                context = {k: s[k] for k in ('exercise', 'variation', 'source') if k in s}
                index, coaching = choose(facts,options,model,context)
                options.insert(0,options.pop(index))
                mode = 'Local AI · '+MODELS[model]
            except InvalidCoachingResponse:
                log.warning('Local coaching unavailable: two invalid responses')
                mode = 'Rule-based tips · AI could not produce a complete review after two attempts.'
            except (OSError,ProtocolError,ValueError,TypeError,KeyError,IndexError,AttributeError) as exc:
                log.warning('Local coaching unavailable: %s', type(exc).__name__)
                mode = 'Rule-based tips · No usable Ollama response. Check that Ollama is running and '+model+' is installed.'
        return dict(mode=mode, facts=facts, tips=options, model=model, coaching=coaching)
    finally:
        busy.release()


def start_without_analysis(service, *args, **kwargs):
    """Serialize workout startup against model inference, without waiting on AI."""
    if not busy.acquire(False):
        raise HTTPException(409, 'AI analysis is in progress. Start your workout after it finishes.')
    try:
        return service.start(*args, **kwargs)
    finally:
        busy.release()
