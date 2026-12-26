import json
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from coach import i18n
from coach.web import coach_analysis as ca


class Tests(unittest.TestCase):
    def setUp(self):
        i18n.set_lang('en')
        self.addCleanup(i18n.set_lang, 'zh_TW')
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        app = FastAPI()
        app.include_router(ca.router)
        self.s = dict(exercise='squat', reps_valid=1, reps_attempted=3,
                      invalid_reasons={'HALF_REP':1,'TOO_FAST':1},notes='private')
        self.svc = NS(data_dir=self.root,cfg=NS(recording=NS(dir_name='sets')),
                      running=False,summaries={'now':self.s})
        app.state.service = self.svc
        self.client = TestClient(app,headers={'X-Coach-Review':'1'})
        self.url='/api/coach-analysis/now'

    def test_choice(self):
        with patch.object(ca,'HTTPConnection') as http:
            conn = http.return_value
            resp = conn.getresponse.return_value
            resp.status=200
            resp.read.return_value=json.dumps(dict(message=dict(content=json.dumps(dict(priority=1,analysis='A few attempts were rejected, including one for timing.', next_set='Use a steady count through your next movement.')))))
            result=self.client.post(self.url, params={'model':'gpt-oss:20b'}).json()
            self.assertIn('Local AI',result['mode'])
            self.assertIn('Too fast',result['tips'][0]['evidence'])
            self.assertIn('timing',result['coaching']['analysis'])
            self.assertIn('steady count',result['coaching']['next_set'])
            body=json.loads(conn.request.call_args.args[2])
            self.assertEqual(body['model'],'gpt-oss:20b')
            self.assertEqual(body['think'],'low')
            self.assertEqual(body['keep_alive'],0)
            self.assertNotIn('private',conn.request.call_args.args[2])
            self.assertEqual(http.call_args.args,('127.0.0.1',11434))
            self.assertEqual(http.call_args.kwargs['timeout'],240)
            self.assertEqual(conn.request.call_count, 1)

    def test_gemma_is_default(self):
        with patch.object(ca,'HTTPConnection') as http:
            conn = http.return_value
            resp = conn.getresponse.return_value
            resp.status=200
            resp.read.return_value=json.dumps({'message':{'content':json.dumps(dict(priority=0,analysis='The camera recorded an incomplete movement in this set.',next_set='Return to your starting position before repeating.'))}}).encode()
            result=self.client.post(self.url).json()
            self.assertIn('Gemma 3 4B',result['mode'])
            body=json.loads(conn.request.call_args.args[2])
            self.assertEqual(body['model'],'gemma3:4b')
            self.assertIs(body['think'],False)
            self.assertEqual(body['keep_alive'],0)

    def test_sample_report_prioritizes_range_and_deduplicates(self):
        reps = [dict(valid=i not in (3, 5, 8, 11), t_start=i*2, t_end=i*2+1.6, rom_min=80) for i in range(13)]
        facts, tips = ca.report(dict(exercise='squat', reps_attempted=13, reps_valid=9,
            reps=reps, invalid_reasons={'HALF_REP':4},
            prescription={'knobs':{'rom':{'ok':9,'n':13}}}), [])
        self.assertEqual(len(tips), 1)
        self.assertIn('Incomplete movement', tips[0]['evidence'])
        self.assertIn('hips and knees', tips[0]['action'])
        self.assertIn('9 of 13', ' '.join(facts))

    def test_unsafe_model_text_falls_back(self):
        with patch.object(ca,'HTTPConnection') as http:
            resp=http.return_value.getresponse.return_value
            resp.status=200
            resp.read.return_value=json.dumps({'message':{'content':json.dumps(dict(
                priority=0, analysis='You completed some repetitions but others were rejected.',
                next_set='Push through pain and force extra depth each time.'))}})
            result=self.client.post(self.url).json()
            self.assertIn('Rule-based',result['mode'])
            self.assertIsNone(result['coaching'])

    def test_incomplete_or_json_leaking_model_text_falls_back(self):
        for analysis, next_set in (
            ('Some repetitions were rejected.”, “next_set”: “Slow your lowering phase.',
             'Match the range shown on the selected card.'),
            ('Some repetitions were rejected in this workout.',
             'Slow the lowering phase and'),
            ('Some repetitions were rejected in this workout.',
             'Slow the lowering phase and               .'),
        ):
            with self.subTest(next_set=next_set), patch.object(ca, 'HTTPConnection') as http:
                resp = http.return_value.getresponse.return_value
                resp.status = 200
                resp.read.return_value = json.dumps({'message': {'content': json.dumps(dict(
                    priority=0, analysis=analysis, next_set=next_set))}})
                result = self.client.post(self.url).json()
                self.assertIn('Rule-based', result['mode'])
                self.assertIsNone(result['coaching'])
                self.assertTrue(result['tips'])
                self.assertEqual(http.return_value.request.call_count, 2)

    def test_incomplete_response_is_regenerated(self):
        good = dict(priority=0, analysis='The camera detected incomplete movements in the set.',
                    next_set='Return to the starting position before repeating.')
        for first in (
            {'done_reason': 'length', 'message': {'content': json.dumps(good)}},
            {'message': {'content': '{"priority":0,"analysis":"unfinished'}},
            {'message': {'content': json.dumps({**good, 'next_set': 'Slow the lowering phase and .'})}},
            {'message': {'content': json.dumps({**good, 'analysis': 'The set was strong.”, “next_set”: “Slow down.'})}},
        ):
            with self.subTest(first=first), patch.object(ca, 'HTTPConnection') as http:
                conn = http.return_value
                resp = conn.getresponse.return_value
                resp.status = 200
                resp.read.side_effect = [json.dumps(first), json.dumps({'done_reason': 'stop',
                    'message': {'content': json.dumps(good)}})]
                result = self.client.post(self.url, params={'model': 'gpt-oss:20b'}).json()
                self.assertIn('Local AI', result['mode'])
                self.assertEqual(result['coaching']['analysis'], good['analysis'])
                self.assertEqual(result['coaching']['next_set'], good['next_set'])
                self.assertEqual(conn.request.call_count, 2)
                initial, retry = [json.loads(c.args[2]) for c in conn.request.call_args_list]
                self.assertEqual(initial['messages'][1], retry['messages'][1])
                self.assertEqual(retry['model'], initial['model'])
                self.assertGreater(retry['options']['num_predict'], initial['options']['num_predict'])
                self.assertIn('Regenerate the entire review', retry['messages'][0]['content'])

    def test_unavailable_model_is_not_retried(self):
        with patch.object(ca, 'HTTPConnection') as http:
            conn = http.return_value
            conn.getresponse.return_value.status = 404
            result = self.client.post(self.url).json()
            self.assertIn('Rule-based', result['mode'])
            self.assertEqual(conn.request.call_count, 1)

    def test_unknown_model(self):
        with patch.object(ca,'choose') as model:
            self.assertEqual(self.client.post(self.url,params={'model':'other'}).status_code,400)
            model.assert_not_called()

    def test_start_blocked_during_analysis(self):
        from unittest.mock import Mock

        from fastapi import HTTPException
        service=Mock()
        with ca.busy:
            with self.assertRaises(HTTPException) as error:
                ca.start_without_analysis(service,'sq_std')
            self.assertEqual(error.exception.status_code,409)
        service.start.assert_not_called()
        ca.start_without_analysis(service,'sq_std')
        service.start.assert_called_once_with('sq_std')

    def test_invalid_output(self):
        with patch.object(ca,'HTTPConnection') as http:
            resp=http.return_value.getresponse.return_value
            resp.status=200
            resp.read.return_value=b'bad'
            self.assertIn('Rule-based',self.client.post(self.url).json()['mode'])

    def test_timeout(self):
        with patch.object(ca,'choose',side_effect=TimeoutError):
            self.assertEqual(len(self.client.post(self.url).json()['tips']),2)

    def test_hold(self):
        facts,tips=ca.report(dict(hold=dict(total_s=20,effective_s=14,breaks=[{}])),[])
        self.assertIn('14.0',facts[0])
        self.assertIn('interruption',tips[0]['evidence'])

    def test_empty(self):
        self.s.update(reps_valid=0,reps_attempted=0)
        self.assertEqual(self.client.post(self.url).json()['tips'],[])

    def test_preview(self):
        with patch.object(ca,'choose') as model:
            result=self.client.post(self.url,headers={'X-Coach-Preview':'1'}).json()
            self.assertIn('preview',result['mode'])
            self.assertEqual(len(result['tips']),2)
            model.assert_not_called()

    def test_busy(self):
        self.svc.running=True
        self.assertEqual(self.client.post(self.url).status_code,409)

    def test_missing(self):
        self.assertEqual(self.client.post(self.url+'x').status_code,404)

    def test_disk(self):
        self.svc.summaries.clear()
        for sid,subject,status in [('a','A','complete'),('b','B','complete'),('c','A','recording'),('now','A','complete')]:
            path=self.root/'sets'/sid
            path.mkdir(parents=True)
            meta=dict(session=dict(subject_id=subject,exercise='squat',view='side'),summary=self.s,status=status,schema_ver=1)
            (path/'meta.json').write_text(json.dumps(meta))
            (path/'events.jsonl').write_text('bad\n'+json.dumps(dict(kind='rep',rep=dict(index=1,t_start=0,t_end=2,valid=True,rom_min=90))))
        s,prior=ca.load(self.svc,'now')
        self.assertEqual(len(prior),1)
        self.assertIn('90°',' '.join(ca.report(s,prior)[0]))

    def test_tempo(self):
        reps=[dict(t_start=0,t_end=x,valid=True) for x in (1,1,1,2,2,2)]
        facts,tips=ca.report(dict(reps_valid=6,reps_attempted=6,reps=reps),[])
        self.assertIn('1.00 vs 2.00',tips[0]['evidence'])

# ─────────────── K1：中文模式全部是中文 ───────────────
@pytest.fixture
def zh():
    i18n.set_lang('zh_TW')
    yield
    i18n.set_lang('zh_TW')


def english(text):
    """Words that should not be on a Chinese page (names and units are fine)."""
    return [w for w in re.findall(r'[A-Za-z]{2,}', text) if w not in
            {'AI', 'Gemma', 'GPT', 'OSS', 'Ollama', 'Lv', 'px', 'gemma', 'gpt', 'oss', 'beta'}]


def every_summary():
    finding = lambda c, u, m, x: {'explain': {'findings': [{'code': c, 'measured': m, 'limit': x, 'unit': u}]}}  # noqa: E731
    reps = [dict(valid=i < 4, reasons=[] if i < 4 else ['HALF_REP'], t_start=4*i, t_end=4*i + 1 + i*.4, rom_min=80. + i)
            | finding('KNEE_BENT', 'deg', 130., 145.) for i in range(8)]
    codes = {c: 1 for c in sorted(ca.CODES)}
    knobs = {k: {'ok': 1, 'n': 3} for k in ca.KNOBS}
    battle = dict(level=3, hp=20, max_hp=100, combo=0, best=6, hits=6, damage=0, events=8)
    for ex in ('squat', 'pushup', 'leg_raise', 'jack', 'burpee'):
        yield dict(exercise=ex, source='synthetic', reps_attempted=8, reps_valid=4, reps=reps, invalid_reasons=codes,
                   detections={'SQ_VALGUS': 2, 'PU_SAG': 1}, prescription={'knobs': knobs}, frames=100, pose_ok=50,
                   battle=battle, setup_skipped=True, interrupted=True)
        yield dict(exercise=ex, source='camera', reps_attempted=2, reps_valid=2, prescription={'knobs': knobs})
        yield dict(exercise=ex, source='camera', reps_attempted=0, reps_valid=0)
    yield dict(exercise='plank', hold=dict(total_s=20, effective_s=14, breaks=[{}]))


def test_facts_and_tips_are_fully_translated(zh):
    earlier = [dict(reps_attempted=5, reps_valid=4, invalid_reasons={'HALF_REP': 1}, hold=dict(total_s=9, effective_s=8))]
    seen = 0
    for s in every_summary():
        facts, tips = ca.report(s, earlier)
        for text in [*facts, *(t[k] for t in tips for k in ('evidence', 'action'))]:
            seen += 1
            assert not english(text) and 'coach.' not in text and '{' not in text, text
    assert seen > 150
    i18n.set_lang('en')
    for s in every_summary():
        facts, tips = ca.report(s, earlier)
        assert not re.search(r'[\u4e00-\u9fff]|coach\.|[{}]', ' '.join([*facts, *(t['evidence'] + t['action'] for t in tips)]))


def reply(**kw):
    return json.dumps({'message': {'content': json.dumps(dict(priority=0) | kw)}})


GOOD = dict(analysis='前面幾下做得很穩定。後面有兩下沒有做到底，鏡頭量到的膝角比較大。', next_set='蹲到舒服的深度，回到起始姿勢再做下一下。')


def test_chinese_model_answer_is_accepted_first_time(zh):
    i, prose = ca._validate_response(reply(**GOOD), [0], True)
    assert i == 0 and prose == GOOD
    ca._validate_response(reply(**GOOD | dict(next_set='覺得痛就停下來，不要忍痛。')), [0], True)


@pytest.mark.parametrize('bad', [
    dict(analysis='The first reps were steady but two of them were not deep enough.'),       # 英文
    dict(analysis='前面几下做得很稳定，后面两下没有做到底。'),                                    # 簡體
    dict(next_set='放慢下降的速度，而且。'), dict(next_set='放慢下降的速度'),                      # 沒寫完
    dict(next_set='忍痛完成最後幾下，一定可以做到。'), dict(next_set='照這樣做保證不會受傷。'),
    dict(next_set='放慢。'), dict(next_set=GOOD['analysis'])])
def test_bad_chinese_answers_are_rejected(zh, bad):
    with pytest.raises(ValueError):
        ca._validate_response(reply(**GOOD | bad), [0], True)


def test_answers_must_follow_the_measurements(zh):
    """gemma3:4b 真的寫過：8 下全部有效，卻說「8 次中有 7 次成功」；棒式要人「將動作幅度增加到 2 次」。"""
    tip = dict(evidence='動作不完整：2 下無效。', action='蹲到您覺得舒服的深度，回到起始姿勢再做下一下。')
    basis = (['做了 8 下，6 下有效（75%）。'], [tip])
    ca._validate_response(reply(**GOOD | dict(analysis='您做了 8 下，6 下有效。有 2 下沒有做完整。')), [0], True, basis)
    for bad, why in ((dict(analysis='您做了 8 下，其中有 7 下成功。動作很穩定。'), 'number'),
                     (dict(analysis='這一組的有效比例是 87.5%，動作很穩定。'), 'number'),
                     (dict(next_set='蹲到您覺得舒服的深度，做 8 下。'), 'number'),
                     (dict(analysis='後面幾下變慢，是因為您開始疲勞了，需要休息。'), 'not measured'),
                     (dict(next_set='請嘗試減少多餘的晃動，並保持平衡與節奏。'), 'chosen cue')):
        with pytest.raises(ValueError, match=why):
            ca._validate_response(reply(**GOOD | bad), [0], True, basis)
    en = dict(analysis='You completed 9 of 10 reps in this set with a steady rhythm.', next_set='Return to the starting position first.')
    with pytest.raises(ValueError, match='not measured'):
        ca._validate_response(reply(**en), [0], False, (['8 of 10 reps accepted (80%).'], [tip]))


def test_whole_answer_is_chinese(zh):
    app = FastAPI()
    app.include_router(ca.router)
    s = dict(exercise='squat', variation='sq_std', source='camera', reps_valid=1, reps_attempted=3, invalid_reasons={'HALF_REP': 2})
    app.state.service = NS(running=False, summaries={'a': s}, data_dir=Path('.'), cfg=NS(recording=NS(dir_name='sessions')))
    head = {'X-Coach-Review': '1'}
    with TestClient(app) as c, patch.object(ca, 'HTTPConnection') as http:
        resp = http.return_value.getresponse.return_value
        resp.status, resp.read.return_value = 200, reply(**GOOD)
        out = c.post('/api/coach-analysis/a', headers=head).json()
        assert out['coaching'] == GOOD and http.return_value.request.call_count == 1
        sent = json.loads(http.return_value.request.call_args.args[2])
        assert '台灣的繁體中文' in sent['messages'][0]['content'] and '深蹲' in sent['messages'][1]['content']
        texts = [out['mode'], c.post('/api/coach-analysis/a', headers=head | {'X-Coach-Preview': '1'}).json()['mode'],
                 c.post('/api/coach-analysis/none', headers=head).json()['detail'],
                 c.post('/api/coach-analysis/a?model=x', headers=head).json()['detail']]
        resp.read.return_value = reply(**GOOD | dict(analysis='Only English came back from the model here.'))
        out = c.post('/api/coach-analysis/a', headers=head).json()
        assert out['coaching'] is None and out['tips'] and not [t for t in [*texts, out['mode']] if english(t)]
        assert '兩次' in out['mode']


@pytest.mark.parametrize('lang', ['zh_TW', 'en'])
def test_result_page_section_is_bilingual(tmp_path, monkeypatch, zh, lang):
    from html import unescape

    from coach.app.engine_service import EngineService
    from coach.web.app import create_app
    monkeypatch.setenv('COACH_DATA_DIR', str(tmp_path))
    svc = EngineService(profile='synthetic', audio=False, realtime=False)
    svc.summaries['a'] = dict(exercise='squat', variation='sq_std', source='camera', reps_valid=1, reps_attempted=2, interrupted=True,
                              reps=[], invalid_reasons={'HALF_REP': 1}, detections={}, prescription=None, hold=None)
    i18n.set_lang(lang)
    page = unescape(TestClient(create_app(svc), base_url='http://127.0.0.1').get('/summary/a').text)
    part = page[page.index('id="coach-review"'):page.index('</section>', page.index('id="coach-review"'))]
    words = re.sub(r'<[^>]+>', ' ', part)
    assert i18n.t('coach.page.title') in part and i18n.t('coach.page.interrupted') in page and 'coach.page' not in page
    script = page[page.index('const T='):page.index('const panel')]
    if lang == 'zh_TW':
        assert not english(words[words.index('>') + 1:]) and '\\u' in script or '下一組' in script
    else:
        assert not re.search(r'[\u4e00-\u9fff]', words)


def test_model_provisioning_does_not_start_inference(zh):
    i18n.set_lang('en')
    app = FastAPI()
    app.include_router(ca.router)
    app.state.service = NS(running=False, summaries={"a":dict(exercise="squat",reps_valid=2,reps_attempted=3)},
                           data_dir=Path("."),cfg=NS(recording=NS(dir_name="sessions")))
    app.state.ai_setup = NS(running=True)
    with TestClient(app) as client, patch.object(ca,"choose") as choose:
        result = client.post("/api/coach-analysis/a", headers={"X-Coach-Review":"1"}).json()
        assert "setup is still running" in result["mode"]
        assert result["coaching"] is None
        choose.assert_not_called()
