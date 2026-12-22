# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
# Keep the original resource layout under sys._MEIPASS.
datas = [(str(root / d), d) for d in ('config', 'catalog', 'i18n', 'knowledge', 'assets', 'models')]
datas += [(str(root / 'src/coach/web' / d), 'coach/web/' + d) for d in ('static', 'templates')]
datas += [(str(root / 'src/coach/web/static/generated'), 'src/coach/web/static/generated')]
for f in ('sim/rig.py', 'build/musclemap.py', 'build/mannequin.py'):
    datas.append((str(root / 'src/coach' / f), 'src/coach/' + str(Path(f).parent)))
if (root / 'data/cache/audio').is_dir():
    datas.append((str(root / 'data/cache/audio'), 'data/cache/audio'))
binaries = []
hiddenimports = ['uvicorn.logging', 'uvicorn.loops.asyncio', 'uvicorn.protocols.http.h11_impl',
                 'uvicorn.lifespan.on', 'uvicorn.lifespan.off', 'webview.platforms.edgechromium',
                 'webview.platforms.winforms', 'clr', 'pythonnet', 'sounddevice', 'soundfile']
for pkg in ('mediapipe', 'webview', 'pythonnet', 'clr_loader', '_sounddevice_data', '_soundfile_data'):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h
for pkg in ('omegaconf', 'antlr4', 'coach', 'uvicorn'):
    hiddenimports += collect_submodules(pkg)
for pkg in ('mediapipe', 'pywebview', 'pythonnet', 'pydantic', 'fastapi', 'uvicorn', 'sounddevice', 'soundfile'):
    datas += copy_metadata(pkg)
a = Analysis([str(root / 'packaging/desktop_entry.py')], pathex=[str(root / 'src')],
             binaries=binaries, datas=datas, hiddenimports=hiddenimports,
             excludes=['pytest', 'IPython', 'notebook', 'PyQt5', 'PyQt6', 'PySide2', 'PySide6'],
             noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='BodyweightCoach',
          console=False, debug=False, upx=False, icon=str(root / 'packaging/coach.ico'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='BodyweightCoach')
