"""Read-only V2 workout analytics. No camera, video decoding or model training."""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import numpy as np

from coach.engine.explain import NEEDED_JOINTS

JOINTS = (11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28)
EDGES = ((11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
         (11, 23), (12, 24), (23, 24), (23, 25), (25, 27), (24, 26), (26, 28))
SAMPLES = 48

# Shared with web/coach_analysis.py. One tip per "person visible, posture condition not met" code.
POSTURE_TIPS = {
    'KNEE_BENT': 'Straighten the knees and keep them straight while lifting, or choose the bent-knee card.',
    'KNEE_ANGLE_OFF': 'Keep both knees at the bend shown on the card for the whole repetition.',
    'LEG_NOT_DOWN': 'Keep the other leg resting on the floor while one leg lifts.',
    'LEGS_UNEVEN': 'Lift and lower both legs together.',
    'LEG_BELOW_HIP': 'Rest your legs level with your hips and keep the camera level.',
    'TRUNK_NOT_FLAT': 'Lie flat and keep your shoulders and hips on the floor.',
    'TRUNK_NOT_UPRIGHT': 'Stand upright and keep your torso vertical throughout the movement.',
    'BODY_TOO_SMALL': 'Move closer to the camera and use the camera angle shown in the setup check.',
    'OUT_OF_POSITION': 'Stay in the position shown on the card until the repetition is finished.',
}


def tracking_tip(exercise):
    """Name only the joints this exercise is measured by."""
    names = [j + 's' for j in NEEDED_JOINTS.get(exercise, ())]
    what = ', '.join(names[:-1]) + ' and ' + names[-1] if names else 'body'
    return f'Keep your {what} in frame and well lit throughout the movement.'


def number(x, default=0.0):
    try:
        v = float(x)
        return v if np.isfinite(v) else default
    except (TypeError, ValueError, OverflowError):
        return default


def read_meta(path: Path):
    try:
        m = json.loads((path / 'meta.json').read_text(encoding='utf-8'))
        if isinstance(m, dict) and m.get('status') == 'complete' and m.get('schema_ver') == 1:
            return m
    except (OSError, ValueError):
        pass
    return None


def read_reps(path: Path, meta: dict):
    """Web summaries omit reps; recover them from the canonical event log."""
    reps = {}
    try:
        with (path / 'events.jsonl').open(encoding='utf-8') as f:
            for line in f:
                try:
                    e = json.loads(line)
                    r = e.get('rep') if isinstance(e, dict) and e.get('kind') == 'rep' else None
                    if isinstance(r, dict) and isinstance(r.get('index'), int):
                        reps[r['index']] = r
                except (ValueError, TypeError):
                    continue
    except OSError:
        pass
    for r in (meta.get('summary') or {}).get('reps', []) or []:
        if isinstance(r, dict) and isinstance(r.get('index'), int):
            reps.setdefault(r['index'], r)
    return [reps[k] for k in sorted(reps)]


def row(path: Path, meta: dict):
    s, m, stats = (meta.get(k) or {} for k in ('session', 'summary', 'stats'))
    attempted = max(0, int(number(m.get('reps_attempted'))))
    valid = min(attempted, max(0, int(number(m.get('reps_valid')))))
    hold = m.get('hold') or {}
    frames = max(0, number(stats.get('frames')))
    return dict(id=path.name, date=str(meta.get('recorded_at', path.name)),
                subject=str(s.get('subject_id') or 'unknown'),
                exercise=str(s.get('exercise') or 'unknown'),
                variation=str(s.get('variation') or s.get('exercise') or 'unknown'),
                view=str(s.get('view') or 'unknown'), condition=str(s.get('condition') or 'normal'),
                attempted=attempted, valid=valid,
                rate=round(100 * valid / attempted, 1) if attempted else None,
                hold_s=round(number(hold.get('effective_s')), 1),
                duration=round(number(m.get('duration_s')), 1),
                tracking=round(100 * number(stats.get('frames_with_pose')) / frames, 1) if frames else None,
                reasons=m.get('invalid_reasons') or {})


def history(root: Path):
    out = []
    if not root.is_dir():
        return out
    for p in root.iterdir():
        if not p.is_dir() or p.is_symlink():
            continue
        m = read_meta(p)
        if m:
            try:
                out.append(row(p, m))
            except (TypeError, ValueError, AttributeError):
                continue
    return sorted(out, key=lambda x: x['id'], reverse=True)


def load_pose(path: Path):
    with np.load(path / 'tier1.npz', allow_pickle=False) as d:
        if str(d['skeleton'].item()) != 'mediapipe33':
            raise ValueError('Unsupported skeleton layout')
        ts, xy, vis, ok = (np.asarray(d[k]) for k in ('ts', 'kp2d', 'vis', 'ok'))
        wh = np.asarray(d['image_wh'], dtype=float)
    n = len(ts)
    if (ts.shape != (n,) or xy.shape != (n, 33, 2) or vis.shape != (n, 33)
            or ok.shape != (n,) or wh.shape != (2,) or not np.all(np.isfinite(wh))
            or np.any(wh <= 0) or not np.all(np.isfinite(ts)) or np.any(np.diff(ts) <= 0)):
        raise ValueError('Invalid or non-monotonic pose arrays')
    return ts, xy * wh, vis, ok.astype(bool)


def trajectory(pose, rep):
    """48 phase-normalized samples, hip-centered, in median torso-length units.

    Reject heavily occluded clips instead of hallucinating missing movement.
    Compare only like camera views; not a medical or safety score.
    """
    ts, xy, vis, ok = pose
    start, end = number(rep.get('t_start'), np.nan), number(rep.get('t_end'), np.nan)
    if not np.isfinite(start + end) or not 0.25 <= end - start <= 60:
        return None
    mask = (ts >= start) & (ts <= end)
    t = ts[mask]
    x = xy[mask][:, JOINTS].copy()
    good = (vis[mask][:, JOINTS] >= .5) & np.isfinite(x).all(axis=2) & ok[mask, None]
    if len(t) < 5:
        return None
    # Anchor joints: shoulder/hip pairs. Both sides must be visible.
    anchors = good[:, [0, 1, 6, 7]].all(axis=1)
    hip = (x[:, 6] + x[:, 7]) / 2
    shoulder = (x[:, 0] + x[:, 1]) / 2
    scales = np.linalg.norm(shoulder - hip, axis=1)
    anchors &= np.isfinite(scales) & (scales > 1)
    if anchors.mean() < .8:
        return None
    scale = float(np.median(scales[anchors]))
    x = (x - hip[:, None, :]) / scale
    good &= anchors[:, None]
    grid = np.linspace(start, end, SAMPLES)
    result = np.full((SAMPLES, len(JOINTS), 2), np.nan)
    for j in range(len(JOINTS)):
        g = good[:, j]
        a = t[g]
        if g.mean() < .8 or len(a) < 3 or a[0] - start > .20 or end - a[-1] > .20:
            continue
        if np.max(np.diff(a)) > .25:
            continue
        for k in range(2):
            result[:, j, k] = np.interp(grid, a, x[g, j, k])
    if np.isfinite(result).all(axis=2).mean() < .70:
        return None
    return result


def distance(a, b):
    good = np.isfinite(a).all(axis=2) & np.isfinite(b).all(axis=2)
    if good.mean() < .65:
        return None
    return float(np.sqrt(np.mean(np.sum((a[good] - b[good]) ** 2, axis=1))))


def reference(clips):
    """Use an actual representative accepted rep (medoid), not an invented pose."""
    if not clips:
        return None
    if len(clips) == 1:
        return clips[0]
    def cost(c):
        ds = [distance(c[1], b[1]) for b in clips if b is not c]
        return sum(d if d is not None else 100 for d in ds) / len(ds)
    return min(clips, key=cost)


def serialize_clip(a):
    return [[[round(float(v), 4) if np.isfinite(v) else None for v in p] for p in frame]
            for frame in a]


def extract(path, meta, valid_only=False, limit=30):
    pose = load_pose(path)
    reps = read_reps(path, meta)
    result = []
    for r in reps:
        if valid_only and r.get('valid') is not True:
            continue
        clip = trajectory(pose, r)
        if clip is not None:
            result.append((r, clip))
        if len(result) >= limit:
            break
    return result


def analyze(root: Path, sid: str, rows=None):
    rows = history(root) if rows is None else rows
    selected = next((r for r in rows if r['id'] == sid), None)
    if selected is None:
        return None
    path = root / selected['id']
    meta = read_meta(path)
    if not meta:
        return None
    reps = read_reps(path, meta)
    out = dict(session=selected, reps=[], reference=None, edges=[(JOINTS.index(a), JOINTS.index(b)) for a,b in EDGES],
               note='', advice=[])
    # Counts are the original engine's decisions, not ground truth.
    reasons = Counter(str(x) for r in reps for x in (r.get('reasons') or []))
    tips = {'HALF_REP': 'Review the required range of motion on the exercise card.',
            'BOUNCING': 'Try a slower, controlled movement.', 'TOO_FAST': 'Use a controlled pace.',
            'LOST_TRACKING': tracking_tip(selected['exercise']),
            'TIMEOUT': 'Check the setup and exercise instructions.', **POSTURE_TIPS}
    out['advice'] = [tips.get(code, f'Review the recorded feedback: {code}.') for code, _ in reasons.most_common(3)]
    try:
        clips = extract(path, meta)
    except (OSError, ValueError, KeyError, EOFError):
        clips = []
    # Select older normal-condition sessions of the same subject/card/view.
    previous = [r for r in rows if r['id'] < sid and r['subject'] == selected['subject']
                and r['variation'] == selected['variation'] and r['view'] == selected['view']
                and r['condition'] == 'normal' and r['valid'] > 0][:5]
    pool = []
    for older in previous:
        p = root / older['id']
        try:
            om = read_meta(p)
            if om:
                for r, a in extract(p, om, valid_only=True, limit=6):
                    pool.append((r | {'session_id': older['id']}, a))
        except (OSError, ValueError, KeyError, EOFError):
            continue
    ref = reference(pool)
    if ref is None and selected['condition'] == 'normal':
        ref = reference([(r | {'session_id': sid}, a) for r,a in clips if r.get('valid') is True])
    if ref:
        out['reference'] = dict(session_id=ref[0]['session_id'], index=ref[0]['index'],
                                clip=serialize_clip(ref[1]), examples=len(pool) or sum(r.get('valid') is True for r,_ in clips),
                                same_session=ref[0]['session_id'] == sid)
    clipmap = {r['index']: a for r,a in clips}
    for r in reps:
        a = clipmap.get(r['index'])
        d = distance(a, ref[1]) if a is not None and ref else None
        out['reps'].append(dict(index=r['index'], valid=r.get('valid') is True,
                                reasons=[str(x) for x in (r.get('reasons') or [])],
                                duration=round(max(0, number(r.get('t_end')) - number(r.get('t_start'))), 2),
                                deviation=round(d, 3) if d is not None else None,
                                clip=serialize_clip(a) if a is not None else None))
    if not out['reference']:
        out['note'] = 'No sufficiently visible, accepted reference repetition yet.'
    elif out['reference']['same_session']:
        out['note'] = 'Reference is from this workout; this is not an independent progress comparison.'
    else:
        out['note'] = 'Reference selected from previous accepted repetitions of this card and subject.'
    return out
