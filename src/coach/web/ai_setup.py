"""Optional local Ollama provisioning for browser and desktop Coach V3."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from http.client import HTTPConnection
from http.client import HTTPException as ProtocolError
from pathlib import Path
from threading import Lock, Thread

from fastapi import APIRouter, HTTPException, Request

from coach.web.coach_analysis import DEFAULT_MODEL, MODELS

router = APIRouter()
CHOICES = {'both': tuple(MODELS), 'gemma': (DEFAULT_MODEL,), 'gpt': ('gpt-oss:20b',)}
_server_lock = Lock()
_creation_lock = Lock()


def find_ollama():
    exe = shutil.which('ollama.exe') or shutil.which('ollama')
    if exe:
        return exe
    if sys.platform == 'win32':
        for base in ('LOCALAPPDATA', 'ProgramFiles'):
            value = os.environ.get(base)
            if value:
                for rel in ('Programs/Ollama/ollama.exe', 'Ollama/ollama.exe'):
                    p = Path(value) / rel
                    if p.is_file():
                        return str(p)
    return None


def installed_models():
    """None means local service is unavailable; empty set means no models."""
    conn = HTTPConnection('127.0.0.1', 11434, timeout=2)
    try:
        conn.request('GET', '/api/tags')
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        data = json.loads(resp.read(1024 * 1024))
        return {m.get('name') or m.get('model') for m in data['models']}
    except (OSError, ProtocolError, ValueError, TypeError, KeyError, AttributeError):
        return None
    finally:
        conn.close()


def ensure_server(allow_install=False, notify=lambda s: None):
    """Reuse Ollama, or start it locally. Install only after explicit consent."""
    with _server_lock:
        if installed_models() is not None:
            return
        exe = find_ollama()
        if not exe and allow_install:
            if sys.platform != 'win32':
                raise RuntimeError('Install Ollama for your OS from ollama.com, then retry.')
            winget = shutil.which('winget.exe')
            if not winget:
                raise RuntimeError('Windows App Installer (WinGet) is missing. Install Ollama from ollama.com/download/windows, then retry.')
            notify('Installing Ollama using Windows Package Manager…')
            result = subprocess.run([winget, 'install', '--id', 'Ollama.Ollama', '--exact', '--source', 'winget', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1200, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            exe = find_ollama()
            if result.returncode != 0 and not exe and installed_models() is None:
                raise RuntimeError('Ollama installation failed. Check internet, storage or WinGet permissions, then retry.')
            if installed_models() is not None:
                return
        if not exe:
            raise RuntimeError('Ollama is not installed. Use AI setup on the home page.')
        notify('Starting local Ollama service…')
        opts = {'creationflags': getattr(subprocess,'DETACHED_PROCESS',0) | getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)} if sys.platform == 'win32' else {'start_new_session': True}
        env = dict(os.environ, OLLAMA_HOST='127.0.0.1:11434', OLLAMA_NO_CLOUD='1')
        subprocess.Popen([exe, 'serve'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **opts)
        for _ in range(30):
            if installed_models() is not None:
                return
            time.sleep(1)
        raise RuntimeError('Ollama did not start. Check whether port 11434 is available.')


def pull_model(model, notify):
    if model not in MODELS:
        raise ValueError('Unsupported model')
    conn = HTTPConnection('127.0.0.1',11434,timeout=180)
    success = False
    layers = {}
    try:
        conn.request('POST','/api/pull',json.dumps({'model':model,'stream':True}),{'Content-Type':'application/json'})
        resp = conn.getresponse()
        if resp.status != 200:
            raise RuntimeError('Ollama could not start the model download.')
        while line := resp.readline(1024*1024):
            event = json.loads(line)
            if event.get('error'):
                raise RuntimeError(str(event['error'])[:250])
            if event.get('digest') and event.get('total'):
                layers[event['digest']] = (event.get('completed',0), event['total'])
            done = sum(x[0] for x in layers.values())
            total = sum(x[1] for x in layers.values())
            progress = f' · {done/1e9:.2f} / {total/1e9:.2f} GB (known layers)' if total else ''
            notify(f'{MODELS[model]}: {event.get("status","downloading")}{progress}')
            if event.get('status') == 'success':
                success = True
        if not success:
            raise RuntimeError('Download interrupted. Retry to reuse existing downloaded layers.')
    finally:
        conn.close()


class Setup:
    def __init__(self, data_dir):
        self.preference = Path(data_dir) / 'ai_setup_v3.json'
        self.lock = Lock()
        self.running = False
        self.message = ''

    def save(self, choice):
        self.preference.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.preference.with_suffix('.tmp')
        tmp.write_text(json.dumps({'choice': choice}), encoding='utf8')
        tmp.replace(self.preference)

    def status(self):
        names = installed_models()
        try:
            choice = json.loads(self.preference.read_text(encoding='utf8')).get('choice')
        except (OSError, ValueError, AttributeError):
            choice = None
        autostart = choice in (*CHOICES,)
        with self.lock:
            return dict(running=self.running,message=self.message,service=names is not None,
                        ollama=bool(find_ollama()) or names is not None, ready=[m for m in MODELS if m in (names or set())],
                        first_launch=not autostart and choice != 'skip', autostart=autostart)

    def notify(self, message):
        with self.lock:
            self.message = message

    def start(self, choice):
        if choice not in (*CHOICES, 'skip', 'service'):
            raise ValueError('Unsupported setup choice')
        with self.lock:
            if self.running:
                return False
            if choice == 'skip':
                self.save(choice)
                self.message = 'AI setup skipped. You can install models later.'
                return True
            self.running = True
            self.message = 'Preparing local AI…'
        Thread(target=self.worker, args=(choice,), daemon=True).start()
        return True

    def worker(self, choice):
        try:
            ensure_server(allow_install=choice != 'service', notify=self.notify)
            names = installed_models()
            if names is None:
                raise RuntimeError('Local service is unavailable.')
            for model in CHOICES.get(choice, ()):
                if model not in names:
                    pull_model(model, self.notify)
            if choice != 'service':
                if not set(CHOICES[choice]).issubset(installed_models() or set()):
                    raise RuntimeError('Selected models were not found after download.')
                self.save(choice)
            self.notify('Local AI ready. Choose an installed model after your workout.')
        except (OSError, ProtocolError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
            self.notify(f'Setup not finished: {exc}. Regular Coach still works; retry when ready.')
        finally:
            with self.lock:
                self.running = False


def get_setup(request):
    # No remote machine or cross-site page may request software installation.
    if (request.client is None or request.client.host not in ('127.0.0.1','::1')
            or request.url.hostname not in ('127.0.0.1','localhost','::1')):
        raise HTTPException(403,'Local setup only.')
    if request.headers.get('x-coach-setup') != '1' or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403)
    origin = request.headers.get('origin')
    if origin and origin != f'{request.url.scheme}://{request.url.netloc}':
        raise HTTPException(403)
    with _creation_lock:
        if not hasattr(request.app.state, 'ai_setup'):
            request.app.state.ai_setup = Setup(request.app.state.service.data_dir)
        return request.app.state.ai_setup


@router.get('/api/ai-setup')
def setup_status(request: Request):
    return get_setup(request).status()


@router.post('/api/ai-setup')
def setup_start(request: Request, choice: str):
    setup = get_setup(request)
    try:
        if not setup.start(choice):
            raise HTTPException(409,'Setup already running.')
    except ValueError as exc:
        raise HTTPException(400,str(exc)) from exc
    return {'accepted': True}
