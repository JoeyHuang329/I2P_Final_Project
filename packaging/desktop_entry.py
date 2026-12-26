"""Entry point for both the self-contained Windows runtime and PyInstaller."""
from multiprocessing import freeze_support
from pathlib import Path
import os
import sys

if __name__ == '__main__':
    freeze_support()
    if not getattr(sys, 'frozen', False):
        root = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(root / 'src'))
        os.environ['COACH_MODELS_DIR'] = str(root / 'models')
    from coach.desktop import main
    raise SystemExit(main())
