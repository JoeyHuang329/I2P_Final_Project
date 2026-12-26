# CLAUDE.md — coach (SPP Coach, Team 21)

## What this is
Single-camera bodyweight training coach: pick a variation card → voice setup guidance → camera-verified prescription (knobs K1–K4) → strict rep counting (RepFSM) → real-time safety cues (≤200 ms target) → bilingual (zh-TW/en). Course: I2P final project. Physical Demo: **2026-12-27**.

## Current work
**Frozen for the Demo: only fix what would break it; start it with `--profile demo`.** Known problems: `docs/v4/問題紀錄_coach.md`. Document index: `docs/README.md`; keep `README.md` and `README.zh-TW.md` in step.
Branch `v4` (= `V3` + PL_SAG fix + v4 features). The task list and designs are in `docs/v4/E00…E18` — **read the section 「12/26 現況與今日計畫」 at the top of `docs/v4/E00_v4任務總表_按實作順序.md` first**; it overrides the older plan below it. Real-camera results are in E09, today's designs in E10. E13 (review player, overtime, XP), E14 (players, rooms, versus) and E15 (Google sign-in, cloud) are the current feature designs; E16 is the unattended overnight run and its rules. Parts of E11 marked as after the Demo are not to be started.

## Hard rules
- **uv only** (no conda, no pip install into system): `uv sync --locked`, `uv run python -m …`. Python 3.11. If a dependency is added, run `uv lock` and say so.
- **PowerShell 7 only** (no WSL). `.ps1` files must be **UTF-8 with BOM**. Start programs with `python -m …`, not `.venv\Scripts\*.exe` (Smart App Control).
- No Docker on this laptop. The `Dockerfile` for Cloud Run (E15 §4.4) is built remotely by Cloud Build; never run or require Docker locally.
- **No CJK string literals in `src/**/*.py`** (`tests/test_contracts.py` enforces). User-facing text goes to `i18n/{zh_TW,en}.yaml` or `knowledge/cues/{zh_TW,en}.yaml`, both languages, same keys.
- Thresholds go in `config/defaults.yaml` or `catalog/*.yaml`, not hard-coded.
- **The safety loop stays deterministic**: RepFSM, detectors, reflex cues must never depend on an LLM/VLM. LLM features are optional, have rule-based fallbacks, and validate output with a JSON schema.
- New risky features go behind `features.*` flags in `config/defaults.yaml`.
- Never commit: `data/`, `.env`, recordings, model weights, voice WAVs, certificates, `*serviceaccount*.json`. Do not add files to Git LFS.
- Keep Python ≥ 50% of the GitHub language bar: vendored JS goes under `src/coach/web/static/vendor/` (marked `linguist-vendored`); no front-end build step, no npm runtime dependency.

## Definition of done (every task)
1. `uv run python -m pytest -m "not camera and not model"` all green; `uv run python -m ruff check src tests tools` clean (same as CI).
2. New logic has tests (synthetic source or recorded fixtures; tests must not call a real Ollama).
3. Both languages work.
4. `git commit` on `v4` with a clear message, then `git tag v4-cpN` (N increments). **Do not push** — the user reviews and pushes.
5. Tell the user exactly what to test on real hardware (camera, phone, speaker, Ollama), in Traditional Chinese.

## Useful commands
```powershell
uv run python -m coach.web                                   # browser UI (http://127.0.0.1:8765; web.host/web.port in config)
uv run python -m coach.web --set features.phone_camera=true   # phone camera: prints the /cam?k=<token> path
uv run python -m coach --profile synthetic --variation sq_std --headless --no-audio --no-record
uv run python -m coach --variation pu_std --subject s01      # record a real set
uv run python tools/eval.py --help                           # ground truth, replay, reports
uv run python tools/setup_doctor.py --variation pu_std --seconds 30
uv run python tools/review_clip.py --list                    # annotated video + report.md for a recording (why a rep did not count)
uv sync --locked --group tts; uv run python -m coach.build cues   # synthesize voice (needs internet)
uv run python tools/check_model.py gemma3:4b                 # local Ollama check
```

## Map
- `catalog/` variation cards · `config/defaults.yaml` all thresholds · `knowledge/` muscles, view contract, cues, packs · `i18n/` UI text
- `src/coach/engine/` RepFSM (`fsm.py`), HoldFSM, BurpeeFSM, detectors, setup checks, prescription
- `src/coach/app/` pipeline, session (SetSession), engine_service, overlay, battle
- `src/coach/web/` FastAPI routes, templates, static JS, V3 AI (coach_analysis, workout_plan, ai_setup)
- Phone camera (v4 W1): `source/remote.py`, `perception/tier1/remote_backend.py`, `web/remote_routes.py`, `web/static/cam.js`. **`web/access.py` decides which pages are reachable through the tunnel** — a new page is 403 there until it is added. Frames from the phone have `bgr=None`
- Plan runner (v4 A2): `web/plans.py` (weekly plan, routes), `web/plan_runner.py` (server thread, `plans/run.json`), `engine/set_control.py` (set target)
- `src/coach/recording/` recorder, replay, insights · `src/coach/sim/` synthetic rig · `tools/` CLI tools · `tests/`

## Communication
Reply to the user in **Traditional Chinese (Taiwan)**. Explain Git steps when they are involved. Point out important things the user did not ask about. Be honest about what was verified (synthetic vs real camera).
