import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from coach.web import ai_setup as a


class TestSetup(unittest.TestCase):
    @patch.object(a, 'ensure_server')
    @patch.object(a, 'pull_model')
    @patch.object(a, 'installed_models', side_effect=[set(), {'gemma3:4b'}])
    def test_gemma_only(self, tags, pull, server):
        self.setup.worker('gemma')
        pull.assert_called_once_with('gemma3:4b', self.setup.notify)
        self.assertEqual(json.loads(self.setup.preference.read_text())['choice'], 'gemma')

    @patch.object(a, 'installed_models', return_value={'retired:9b'})
    @patch.object(a, 'find_ollama', return_value=None)
    def test_retired_choice_prompts_without_installing(self, *args):
        self.setup.save('retired')
        status = self.setup.status()
        self.assertTrue(status['first_launch'])
        self.assertFalse(status['autostart'])
        self.assertEqual(status['ready'], [])

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.setup = a.Setup(Path(tmp.name))

    @patch.object(a, 'find_ollama', return_value=None)
    @patch.object(a, 'installed_models', return_value=None)
    def test_skip_persists_and_does_not_autostart(self, *args):
        self.assertTrue(self.setup.status()['first_launch'])
        self.assertTrue(self.setup.start('skip'))
        self.assertFalse(self.setup.status()['first_launch'])
        self.assertFalse(self.setup.status()['autostart'])

    @patch.object(a, 'ensure_server')
    @patch.object(a, 'pull_model')
    @patch.object(a, 'installed_models', side_effect=[{'gemma3:4b'},set(a.MODELS)])
    def test_both_only_downloads_missing(self, tags, pull, server):
        self.setup.worker('both')
        pull.assert_called_once()
        self.assertEqual(pull.call_args.args[0], 'gpt-oss:20b')
        self.assertTrue(server.call_args.kwargs['allow_install'])
        self.assertEqual(json.loads(self.setup.preference.read_text())['choice'],'both')

    @patch.object(a,'ensure_server',side_effect=RuntimeError('offline'))
    def test_failure_leaves_retry(self, server):
        self.setup.running=True
        self.setup.worker('both')
        self.assertFalse(self.setup.running)
        self.assertFalse(self.setup.preference.exists())
        self.assertIn('Regular Coach still works',self.setup.message)

    @patch.object(a,'ensure_server')
    @patch.object(a,'pull_model')
    @patch.object(a,'installed_models',return_value=set())
    def test_service_only_never_installs_or_pulls(self, tags, pull, server):
        self.setup.worker('service')
        pull.assert_not_called()
        self.assertFalse(server.call_args.kwargs['allow_install'])
        self.assertFalse(self.setup.preference.exists())

    @patch.object(a,'HTTPConnection')
    def test_stream_progress(self,http):
        resp=http.return_value.getresponse.return_value
        resp.status=200
        resp.readline.side_effect=[b'{"status":"pulling","digest":"sha256:x","total":100,"completed":50}\n',b'{"status":"success"}\n',b'']
        messages=[]
        a.pull_model('gemma3:4b',messages.append)
        self.assertIn('pulling',messages[0]);self.assertIn('success',messages[-1])
        self.assertEqual(json.loads(http.return_value.request.call_args.args[2])['model'],'gemma3:4b')

    @patch.object(a,'HTTPConnection')
    def test_incomplete_stream(self,http):
        resp=http.return_value.getresponse.return_value
        resp.status=200;resp.readline.return_value=b''
        with self.assertRaises(RuntimeError):
            a.pull_model('gpt-oss:20b',lambda _:None)

    def test_rejects_bad_choice_and_duplicate(self):
        with self.assertRaises(ValueError):
            self.setup.start('arbitrary')
        self.setup.running=True
        self.assertFalse(self.setup.start('both'))

    def test_api_security(self):
        app=FastAPI();app.include_router(a.router)
        app.state.service=SimpleNamespace(data_dir=self.setup.preference.parent)
        client=TestClient(app,base_url='http://localhost',client=('127.0.0.1',1234))
        self.assertEqual(client.post('/api/ai-setup?choice=skip').status_code,403)
        self.assertEqual(client.post('/api/ai-setup?choice=skip',headers={'X-Coach-Setup':'1','Origin':'http://evil.test'}).status_code,403)
        self.assertEqual(client.post('/api/ai-setup?choice=skip',headers={'X-Coach-Setup':'1'}).status_code,200)
        remote=TestClient(app,base_url='http://localhost',client=('192.168.1.9',1234))
        self.assertEqual(remote.post('/api/ai-setup?choice=skip',headers={'X-Coach-Setup':'1'}).status_code,403)
        evil=TestClient(app,base_url='http://evil.test',client=('127.0.0.1',1234))
        self.assertEqual(evil.post('/api/ai-setup?choice=skip',headers={'X-Coach-Setup':'1'}).status_code,403)
