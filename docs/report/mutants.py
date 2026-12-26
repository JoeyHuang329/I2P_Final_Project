"""突變測試：故意改壞一行程式，看自動測試會不會發現（技術報告 07 §5）。

    uv run python docs/report/mutants.py          # 全部，約 10 分鐘
    uv run python docs/report/mutants.py 1 8 9    # 只做這幾項

在暫存資料夾的複本上進行，不會動到這份程式。每一項只跑相關的測試檔。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E, A, W = "src/coach/engine/", "src/coach/app/", "src/coach/web/"
# (檔案, 原本, 改成, 改壞了什麼, 該發現它的測試)
MUTANTS = [
    (E + "fsm.py", "if s <= c.bottom_enter:\n                self._rep.reached_bottom", "if s < c.bottom_enter + 8:\n                self._rep.reached_bottom", "squat depth 8 degrees too lenient", "fsm session_e2e golden"),
    (E + "fsm.py", "return t0 if t - t0 >= self.cfg.min_dwell_s else None", "return t0", "no minimum dwell time", "fsm golden"),
    (E + "fsm.py", "if ecc < self.cfg.min_ecc_s:", "if False:", "bouncing is never rejected", "fsm golden"),
    (E + "fsm.py", "if con < self.cfg.min_con_s:", "if False:", "too fast is never rejected", "fsm"),
    (E + "fsm.py", "reasons += sorted(r.violations)", "pass", "a sagging push-up counts", "fsm detectors_v1 session_e2e"),
    (E + "fsm.py", "and t - self._t_last_signal > c.max_gap_s:", "and False:", "a hidden joint never ends the rep", "fsm explain remote_source"),
    (E + "fsm.py", "if t - self._rep.t_start > c.max_rep_s:", "if False:", "no time limit for one rep", "fsm explain"),
    (E + "fsm.py", "ecc, con = con, ecc", "pass", "lowering and lifting time swapped for jacks", "fsm bodyweight"),
    (E + "hold.py", 'and "out" not in self._pending:', "and True:", "plank time runs on during a deviation", "hold"),
    (E + "hold.py", "c.break_confirm_s) is not None:\n                reason", "9.0) is not None:\n                reason", "leaving the plank is noticed too late", "hold explain"),
    (A + "session.py", "self._low = None if v >= need else", "self._low = None if True else", "lying on the floor counts as a plank", "hold session_e2e features"),
    (A + "session.py", "return self._lifted(st) if self.is_hold else None", "return None", "the lift check is skipped", "hold session_e2e features"),
    (E + "view_contract.py", '            return "degraded"\n        return "off"', '            return "degraded"\n        return "full"', "judging from any direction", "view_contract detectors_v1"),
    (E + "detectors/base.py", "if (t - self._onset) * 1000.0 < c.confirm_ms:", "if False:", "warning after a single frame", "detectors detectors_v1"),
    (E + "detectors/base.py", "t - self._last_fire < c.cooldown_s:", "False:", "the same warning again and again", "detectors detectors_v1"),
    (E + "standards.py", "if valid <= ref or q < rules.min_quality:", "if valid <= ref:", "standard rises with poor quality", "standards"),
    (E + "xp.py", "return 1.0 if position < full else 0.5 if position < half else 0.0", "return 1.0", "no daily limit for XP", "xp"),
    (A + "match.py", "if not self._counts(s, t_start):\n            return\n        if self.limit_s", "if self.limit_s", "reps before the start count", "match rooms"),
    (A + "match.py", "s.combo = s.combo + 1 if valid else 0", "s.combo = s.combo + 1", "a bad rep keeps the combo", "match battle"),
    ("src/coach/source/remote.py", "ts = lm.t + self._offset", "ts = self.clock()", "arrival time instead of capture time", "remote_source"),
    ("src/coach/source/remote.py", "ts - self._last_ts > self.cfg.gap_s:", "False:", "a lost connection is bridged silently", "remote_source"),
    (W + "access.py", 'and not any(h in headers for h in PROXY_HEADERS))', ")", "tunnel visitors can pretend to be local", "remote_routes phone_link hub"),
    (W + "access.py", "        return secrets.compare_digest((given or \"\").encode(), token.encode())\n    return path in ASSET_PATHS", "        return True\n    return path in ASSET_PATHS", "the phone page opens without a token", "remote_routes phone_link hub"),
    (W + "auth.py", 'if not secrets.compare_digest(str(claims.get("nonce", "")).encode(), cookie.encode()):', "if False:", "a stolen Google token is accepted", "auth"),
    (W + "gate.py", "return auth is None or not hub.players.get(player).auth or auth.player_of(conn) == player", "return True", "linked records open without signing in", "auth cloud"),
    (W + "coach_analysis.py", "if not _numbers(value) <= _numbers(", "if False and not _numbers(value) <= _numbers(", "the AI may invent numbers", "analysis"),
    (W + "workout_plan.py", "if not isinstance(chosen, str) or chosen not in [c.id for c in choices]:", "if False:", "the AI may choose any exercise", "workout_plan"),
    ("src/coach/perception/tier1/subject_lock.py", "tie = len(matched) > 1 and matched[1][0] - score < 0.28", "tie = False", "guessing between two similar people", "subject_lock"),
]


def main() -> int:
    survived, chosen = [], [int(n) for n in sys.argv[1:]] or range(1, len(MUTANTS) + 1)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "coach"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(".git", ".venv", "data", "models", "release", "installer", "__pycache__"),
                        dirs_exist_ok=True)
        shutil.copytree(ROOT / "tests" / "data", copy / "tests" / "data", dirs_exist_ok=True)
        (copy / "models").mkdir(exist_ok=True)
        for f in (ROOT / "models").glob("*.json"):
            shutil.copy(f, copy / "models")
        env = os.environ | {"PYTHONPATH": str(copy / "src"), "COACH_DATA_DIR": str(Path(tmp) / "data"), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}

        def tests_pass(names: str) -> bool:
            files = [f"tests/test_{n}.py" for n in names.split()]
            return subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-m", "not camera and not model", *files],
                                  cwd=copy, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0

        every = " ".join(sorted({n for i in chosen for n in MUTANTS[i - 1][4].split()}))
        if not tests_pass(every):
            print("the tests do not pass before anything was changed; stopping")
            return 2
        for n in chosen:
            name, old, new, what, names = MUTANTS[n - 1]
            path = copy / name
            good = path.read_text(encoding="utf-8")
            if good.count(old) != 1:
                print(f"{n:2d}. cannot apply to {name}: {what}")
                return 2
            path.write_text(good.replace(old, new), encoding="utf-8")
            found = not tests_pass(names)
            path.write_text(good, encoding="utf-8")
            print(f"{n:2d}. {'found   ' if found else 'SURVIVED'}  {name.rsplit('/', 1)[1]:20s} {what}", flush=True)
            if not found:
                survived.append(what)
    print(f"{len(chosen) - len(survived)} of {len(chosen)} faults were found by the tests")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
