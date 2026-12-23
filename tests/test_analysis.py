import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from coach.web import coach_analysis as ca


class Tests(unittest.TestCase):
    def setUp(self):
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

if __name__=='__main__':
    unittest.main()


def test_model_provisioning_does_not_start_inference():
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
