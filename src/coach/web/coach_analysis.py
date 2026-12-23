"""Post-set analysis. Only allow measured facts and vetted cues in the report."""
import json
import math
from http.client import HTTPConnection, HTTPException as ProtocolError
from statistics import median
from threading import Lock

from fastapi import APIRouter, HTTPException, Request

router = APIRouter()
MODELS = {'gemma3:4b': 'Gemma 3 4B', 'gpt-oss:20b': 'GPT-OSS 20B'}
DEFAULT_MODEL = 'gemma3:4b'
busy = Lock()
TIPS = {
    'HALF_REP': 'Compare your turnaround point with the range shown on the exercise card.',
    'TOO_FAST': 'Use a steady count through the effort phase instead of rushing it.',
    'BOUNCING': 'Slow the lowering phase and make the change of direction smooth.',
    'LOST_TRACKING': 'Check that your hands and feet stay in frame throughout the movement.',
    'TIMEOUT': 'Check the start and finish positions in the demo before repeating the movement.',
    'SQ_VALGUS': 'Review knee alignment in the replay and compare it with your stance in the demo.',
    'PL_SAG': 'Review your shoulder, hip and ankle alignment in side view.',
    'PU_SAG': 'Check whether your shoulders and hips move together in the replay.',
    'tempo': 'Match the timing shown on the exercise card.',
    'rom': 'Compare the movement endpoints with the exercise card.',
    'width': 'Check your starting hand or foot spacing against the card.',
}


def previous(root, sid, meta):
    session = meta.get('session') or {}
    keys = ('subject_id', 'exercise', 'variation', 'view', 'condition', 'slow_eccentric')
    if not session.get('subject_id') or not session.get('exercise'):
        return
    for p in sorted(root.iterdir(), reverse=True):
        if p.name >= sid or p.is_symlink() or not p.is_dir():
            continue
        try:
            old = metadata(p)
            if old and all(old['session'].get(k) == session.get(k) for k in keys):
                yield old['summary']
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue


def metadata(p):
    f = p / 'meta.json'
    if f.is_symlink() or not f.is_file():
        return
    m = json.loads(f.read_text(encoding='utf8'))
    if (m.get('schema_ver') == 1 and m.get('status') == 'complete'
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
                            reps[int(r['index'])] = r
                    except (TypeError, KeyError, ValueError):
                        continue
        s['reps'] = [reps[k] for k in sorted(reps)]
    from itertools import islice
    return s, list(islice(previous(root, sid, m), 3))


def report(s, prior):
    facts, options = [], []
    fight = s.get('battle')
    if fight:
        facts.append(f"Level {fight['level']} battle: {fight['max_hp'] - fight['hp']} of "
                     f"{fight['max_hp']} damage, best combo {fight['best']}.")
    def add(evidence, action):
        options.append(dict(evidence=evidence, action=action))

    hold = s.get('hold')
    if hold:
        total, effective = hold['total_s'], hold['effective_s']
        facts.append(f'{effective:.1f} of {total:.1f} seconds counted toward the hold.')
        if total <= 0:
            return facts, []
        if hold.get('breaks'):
            add(f"{len(hold['breaks'])} hold interruptions.", 'Review the first interruption in replay and check the setup.')
        past = [x['hold']['effective_s'] for x in prior if (x.get('hold') or {}).get('total_s')]
        if past:
            facts.append(f'Previous matching hold averaged {sum(past)/len(past):.1f} effective seconds across {len(past)} set(s).')
    else:
        n, v = s['reps_attempted'], s['reps_valid']
        facts.append(f'{v} of {n} reps accepted.')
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
        if len(reps)==n and n>=6:
            a,b = [sum(r.get('valid') is True for r in part) for part in (reps[:3],reps[-3:])]
            if b<a:
                add(f'{a}/3 accepted at the start and {b}/3 at the end.', 'Review the last three attempts for repeated flags before the next set.')
    for key,label in [('invalid_reasons','rejected reps'),('detections','alerts')]:
        for code,count in sorted((s.get(key) or {}).items(),key=lambda pair:-pair[1]):
            if not count:
                continue
            if code not in TIPS:
                facts.append(f'{code} · {count} {label}.')
                continue
            repeat = sum(bool((x.get(key) or {}).get(code)) for x in prior)
            suffix = f' Also flagged in {repeat} earlier matching set(s).' if repeat else ''
            add(f'{code.replace("_"," ").lower()} · {count} {label}.'+suffix,TIPS[code])
    for k,item in ((s.get('prescription') or {}).get('knobs') or {}).items():
        if k in TIPS and item.get('n') and item['ok']<item['n']:
            add(f"{k} target met on {item['ok']} of {item['n']} checks.",TIPS[k])
    if s.get('frames') and s.get('pose_ok',s['frames'])/s['frames']<.8:
        add(f"Pose found in {s['pose_ok']/s['frames']:.0%} of frames, including setup.",TIPS['LOST_TRACKING'])
    if not options:
        add('No specific correction identified from available measurements.', 'Compare a replay with the exercise card and check for consistent timing and positioning.')
    return facts, options


def choose(facts, options, model=DEFAULT_MODEL):
    try:
        return _choose(facts, options, model)
    except ConnectionRefusedError:
        from coach.web.ai_setup import ensure_server
        try:
            ensure_server(allow_install=False)
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        return _choose(facts, options, model)


def _choose(facts, options, model=DEFAULT_MODEL):
    if model not in MODELS:
        raise ValueError('unsupported model')
    # Constrain the output to grounded choices. No model prose reaches the page.
    ids = list(range(len(options)))
    schema = {'type':'object','properties':{'priority':{'type':'integer','enum':ids},
              'strategy':{'type':'string','enum':['review','practice']}},'required':['priority','strategy']}
    prompt = 'Pick the most useful next-set coaching priority by zero-based index. Prefer tracking issues when visibility is poor, then recurring faults. Choose review for uncertain evidence or practice for a clear cue.'
    payload = dict(model=model, stream=False, think="low" if model == "gpt-oss:20b" else False, keep_alive=0, format=schema,
                   options=dict(temperature=0,num_predict=384 if model == "gpt-oss:20b" else 128,num_ctx=4096),
                   messages=[dict(role='system',content=prompt),dict(role='user',content=json.dumps(
                       dict(facts=facts, choices=dict(enumerate(options)))) )])
    conn = HTTPConnection('127.0.0.1',11434,timeout=240)
    try:
        conn.request('POST','/api/chat',json.dumps(payload),{'Content-Type':'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('model unavailable')
        result = json.loads(json.loads(response.read(65536))['message']['content'])
        i = result['priority']
        if type(i) is not int or i not in ids or result['strategy'] not in ('review','practice'):
            raise ValueError('invalid choice')
        return i, result['strategy']
    finally:
        conn.close()


@router.post('/api/coach-analysis/{sid}')
def analyse(request:Request, sid:str, model:str=DEFAULT_MODEL):
    svc = request.app.state.service
    if request.headers.get('x-coach-review') != '1':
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
        if options:
            try:
                index, strategy = choose(facts,options,model)
                options.insert(0,options.pop(index))
                mode = 'Local AI · '+MODELS[model]+(' · Review first' if strategy=='review' else ' · Next set focus')
            except (OSError,ProtocolError,ValueError,TypeError,KeyError,IndexError):
                mode = 'Rule-based tips · No usable Ollama response. Check that Ollama is running and '+model+' is installed.'
        return dict(mode=mode, facts=facts, tips=options, model=model)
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
