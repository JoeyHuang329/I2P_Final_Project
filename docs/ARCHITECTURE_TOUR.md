# Architecture tour

A 10-minute walk through the code: what happens to one camera frame, where each decision is made, and which file to open when something has to change. Practice changes with proof commands are in [CHANGE_DRILLS.md](CHANGE_DRILLS.md).

Features marked *(off)* are switched off by default. They were tested with real people on 2026-12-26 and are switched on together with `uv run python -m coach.web --profile demo`.

## 1. The idea in four sentences

1. The camera picture becomes 33 body points; from then on the program only works with numbers (angles, distances, times).
2. Fixed rules decide whether a rep counts and when to warn. **No language model or network is involved in counting or safety.**
3. When the camera cannot see something reliably, the program says so or stays silent instead of guessing (`engine/view_contract.py`).
4. One exercise variation is one YAML block; every threshold is in YAML, not in Python.

## 2. Three layers

| Layer | Where | What it holds |
|---|---|---|
| **Content** (no Python needed) | `catalog/*.yaml` | 22 exercise cards: camera view, prescription knobs, overrides, demo motion |
| | `config/defaults.yaml` | every threshold and every `features.*` switch; `config/profiles/*.yaml` are sets of overrides |
| | `knowledge/` | muscles, voice cues (`cues/`), which fault may be judged from which angle (`view_contract.yaml`), what people ask for (`goal_taxonomy.yaml`), sources (`packs/`) |
| | `i18n/{zh_TW,en}.yaml` | all interface text, same keys in both languages |
| **Live** (every frame) | `source/`, `perception/`, `filtering/`, `geometry/`, `features/`, `engine/`, `app/`, `audio/` | camera frame to count, cue and picture |
| **Around it** | `web/` | pages, plans, rooms, phone camera |
| | `recording/`, `eval/`, `sim/`, `build/`, `kb/` | recordings and replay, accuracy reports, the synthetic person, generated voice and pictures, knowledge checks |

All paths below are relative to `src/coach/` unless they start with a top-level folder.

## 3. One frame, step by step

```
camera / phone / recording / synthetic person           source/{camera,remote,replay,synthetic}.py
   |  RawFrame(ts, image or None, pose or None)
   v
body points: MediaPipe, 33 points                        perception/tier1/mediapipe_backend.py
   |  the same person stays selected                     perception/tier1/subject_lock.py
   v
Tier1Pipeline.step                                       app/pipeline.py
   |  smoothing (a fast branch for safety)               filtering/one_euro.py
   |  gravity, camera roll, viewing angle                geometry/{calibration,view}.py
   |  named features: knee angle, body line ...          features/core.py
   v
SetSession.step                                          app/session.py
   |-- setup check: whole body, distance, light ...      engine/setup_check.py
   |-- prescription: is this the variation we asked for  engine/prescription.py
   |-- counting: RepFSM / HoldFSM / BurpeeFSM            engine/{fsm,hold,burpee}.py
   |-- safety detectors (sagging hips, knees)            engine/detectors/{pl_sag,pu_sag,sq_valgus}.py
   |-- why a rep did not count                           engine/explain.py
   |-- target reached? overtime? (off)                   engine/set_control.py
   v
EngineService, a background thread                       app/engine_service.py
   |-- voice: recorded WAV files, target 200 ms          audio/engine.py, audio/bank.py
   |-- events to the browser (SSE) and the phone         web/sse.py, web/remote_routes.py
   |-- preview picture                                   app/overlay.py
   `-- recording: points, events, settings, video        recording/recorder.py
```

Three things worth pointing at:

- **The rep state machine** (`engine/fsm.py`, `class RepFSM`) has separate enter and exit angles (95 and 105 degrees for the squat), so trembling at the border does not make the phase flicker. It can never count twice, because a rep ends only back at the top. A rep must also pass minimum times and a posture check.
- **Time comes from the frame, never from the clock when it is processed.** That is why a recording replays to exactly the same result (`tests/test_golden.py`) and why a phone on a slow network does not distort the tempo (`source/remote.py`).
- **Safety cues go first.** In `EngineService._run_session`, cues from the engine are sent before anything that belongs to rooms, scores or pages.

## 4. The web side

`web/app.py` builds a FastAPI app. Pages only set requests; the engine thread applies them. There is no front-end build step: templates in `web/templates/`, plain JavaScript in `web/static/`.

| Page | Code | What it does |
|---|---|---|
| `/`, `/exercise/{ex}`, `/variation/{vid}` | `web/routes.py` | today's workout, exercise tiles, one card |
| `/live`, `/summary/{sid}` | `web/routes.py`, `static/app.js` | the set in progress; the result |
| `/planner` | `web/workout_plan.py` | weekly plan; optional local AI picks among allowed cards, rules set the dose |
| `/rest` | `web/plans.py`, `web/plan_runner.py` | runs a whole workout: sets, automatic stop, rest timer |
| `/cam` *(off)* | `web/remote_routes.py`, `static/cam.js` | a phone as the camera; only body points leave the phone, never the picture |
| `/review/{sid}` *(off)* | `recording/review.py`, `web/review_routes.py` | replay of a set with the reason for every rep |
| `/coach-chat` *(off)* | `app/goal_chat.py`, `web/goal_chat_routes.py` | "I want to train my arms": asks back, then builds a workout |
| player menu *(off)* | `web/hub.py` | one engine, record and language per player |
| `/rooms`, `/room/{code}`, `/join/{code}` *(off)* | `app/match.py`, `web/rooms.py` | boss fight together, time trial, endurance; by turns or up to 4 at once |
| `/insights` | `recording/insights.py` | progress over time |

**Who may open what** is one list: `ROUTES` in `web/access.py`. When the program is reached through a tunnel, everything is 403 except the phone page and a few files listed one by one. A new page without an entry in this list fails a test.

**Personal standard and XP** *(off)* are plain functions in `engine/standards.py` and `engine/xp.py`; `progress.py` stores the results.

## 5. Where language models are used

Only outside the live loop, only through a local Ollama, and always with a rule-based fallback:

| Use | File | Without the model |
|---|---|---|
| Comment after a set | `web/coach_analysis.py` | rule-based text |
| Choosing cards for the weekly plan | `web/workout_plan.py` | rule-based choice |
| Understanding an unusual request in the chat *(off)* | `web/goal_chat_routes.py` | buttons |

Every answer must match a JSON schema and names from our own lists. Sets, reps and rest times never come from the model.

## 6. What to change where

| Request | File | Proof |
|---|---|---|
| Squat deeper before it counts | `config/defaults.yaml`, `engine.fsm.squat.bottom_enter` and `bottom_exit`; one card: `fsm_overrides` in `catalog/squat.yaml` | drill 1 |
| Warn earlier about sagging hips | `config/defaults.yaml`, `engine.detectors.PL_SAG` | drill 2 |
| Harder boss | `config/defaults.yaml`, `battle` | drill 3 |
| Keep a card out of automatic plans | `config/defaults.yaml`, `web.plan_exclude` | drill 4 |
| Show the explanation longer | `config/defaults.yaml`, `ui.explain_card_s` | drill 5 |
| One more answer in the chat | `knowledge/goal_taxonomy.yaml` | drill 6 |
| Follow the person again sooner | `config/defaults.yaml`, `perception.tier1.relock_after_s` | drill 7 |
| Different words for a voice cue | `knowledge/cues/{zh_TW,en}.yaml`, then build the voice | drill 8 |
| Different dose for beginners | `default_dose` in `engine/standards.py` | drill 9 |
| Stricter light check | `config/defaults.yaml`, `setup.min_luma` | drill 10 |
| A new exercise card | block in `catalog/<exercise>.yaml`, intro cue, id in `kb/schema.py`, then `uv run python -m coach.build all` | `tests/test_catalog.py`, `tests/test_kb.py` |
| Interface text | `i18n/{zh_TW,en}.yaml` | `tests/test_contracts.py` |
| Switch a feature on or off | `config/defaults.yaml`, `features`; or `--set features.<name>=true` | [flags.md](flags.md) |

## 7. How we know it works

- **Synthetic person** (`sim/rig.py`): poses with a known answer. Three recorded "golden" sessions must give exactly the same count after every change.
- **Tests**: `uv run python -m pytest -m "not camera and not model"`; the same command runs in GitHub Actions on Windows and Linux.
- **Defaults do not drift**: `tests/test_defaults_unchanged.py` compares pages, events and files with a snapshot taken before the newest features were added.
- **Real people**: recordings are labelled by hand and compared with `tools/eval.py`. Synthetic tests prove the logic, not the accuracy on real bodies; the state of the real-camera tests is in `docs/v4/`.
