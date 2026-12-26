"""Alias of `tools/eval.py safety` (name promised in the Day 2 preparation sheet)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from eval import alias  # noqa: E402

if __name__ == "__main__":
    sys.exit(alias("safety", sys.argv[1:]))
