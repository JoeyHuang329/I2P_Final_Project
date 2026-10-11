# coach — single-camera bodyweight training coach

[繁體中文](README.zh-TW.md)

> **Status: Week 2 of 10** (version 0.2.0). Foundation (W0–W1) plus Windows fixes found on real hardware, and the
> W2 milestone: feature layer, squat rep-counting state machine, setup validator, session recorder, minimal replay.
> Voice cues, push-up/plank, fault detectors and programming come in W3+. The final English README is rewritten in W10 (T10.4).

A laptop webcam watches you squat, push up or hold a plank, counts only the reps that meet the range-of-motion gate,
and (from W3) tells you what to fix. Everything runs locally on a Windows laptop; Colab is used only for offline research.

## Quick start (Windows PowerShell)

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1     # first time; then open a new terminal

uv run python -m pytest -q                                             # ~200 tests, ~20 s, no camera needed
uv run python -m coach --profile synthetic --exercise squat            # synthetic skeleton, no camera/model
uv run python -m coach --exercise squat --view lateral --subject s01   # real camera: setup check -> count -> record
```

Always `uv run python -m …`, never `uv run pytest` / `uv run coach` — see
[Troubleshooting](docs/en/setup_quickstart.md#troubleshooting) (Windows Smart App Control).

| Document | Language |
|---|---|
| [Setup quickstart + troubleshooting](docs/en/setup_quickstart.md) | EN |
| [Coordinate & sign conventions](docs/en/conventions.md) | EN (zh: `docs/conventions.md`) |
| [Session recording format](docs/en/recording_format.md) | EN |
| Step-by-step setup `docs/setup/00–06` | zh-TW |
| Weekly runbooks `docs/runbook_w0_w1.md`, `docs/runbook_w2.md` | zh-TW |
| Open questions for the author `docs/NEEDS_FROM_YOU_v2.md` | zh-TW |
| [Changelog](CHANGELOG.md) | EN |

## Architecture (as of W2)

```
FrameSource ──► PoseBackend ──► Tier1Pipeline ──────────────► SetSession ──► overlay / recorder
(camera|video|   (mediapipe|     One Euro (2 branches)         SetupValidator (6 checks)
 synthetic|       synthetic|     body frame (ISB), gravity      RepFSM (pure, event-based)
 replay)          replay)        view azimuth, features (12)    ViewContract (frozen view)
```

- **Registry + explicit plugin list** (`core/registry.py`, `plugins.py`): sources and backends are chosen by config.
- **Layered, strict config** (`config/defaults.yaml` → profile → user → `--set`): unknown keys are errors.
- **Pure core**: `Tier1Pipeline` and `RepFSM` do no I/O, so they are unit-tested with synthetic signals and replayed deterministically.
- **Replay-first**: every live run records raw poses; any change can be re-evaluated on past recordings.

## Week 0–2 tasks

| Task | Code | Verified by |
|---|---|---|
| T0.1–T0.6 minimal loop, env, MediaPipe, Colab | `tools/smoke_test.py`, `tools/audio_latency.py`, `notebooks/00_smoke.ipynb` | JSON in `docs/devlog/` |
| T0.7 *(added)* reproducibility (model lock, env report, CI) | `tools/fetch_models.py`, `tools/env_report.py`, `.github/workflows/ci.yml` | CI on Windows + Linux |
| T1.1–T1.7 contracts, config, filtering, body frame, gravity/roll, view | `core/`, `perception/`, `filtering/`, `geometry/` | `tests/test_contracts.py`, `test_geometry.py`, `test_view.py` |
| T1.8 *(added)* synthetic ground-truth rig + conventions | `sim/rig.py`, `docs/conventions.md` | geometry tests with known truth |
| W1 fixes: Smart App Control, camera fallback | `tools/setup/*.ps1`, `source/camera.py`, `tools/camera_probe.py` | `tests/test_camera_open.py` |
| T2.1 feature layer (None-aware) | `features/core.py` | `tests/test_features.py` |
| T2.2–T2.3 rep FSM + unit tests | `engine/fsm.py` | `tests/test_fsm.py` |
| T2.4 squat threshold fitting | `tools/fit_fsm.py` | `docs/devlog/w2_fit/` |
| T2.5 session recorder | `recording/` | `tests/test_recorder.py` |
| T2.6 setup validator | `engine/setup_check.py` | `tests/test_setup_check.py` |
| T2.7 debug UI | `app/overlay.py` | `tests/test_overlay.py` |
| T2.8 *(added)* replay-first regression | `source/replay.py` | `tests/test_session_e2e.py` |
| T2.9 *(added)* recording protocol & data hygiene | `tools/session_meta.py`, `docs/runbook_w2.md` §4 | — |
| W2 acceptance (10 squats incl. 3 half reps, …) | | `tests/test_session_e2e.py`, `tests/test_view_contract.py` |

## Repository layout

```
config/          defaults.yaml + profiles/ (laptop_demo, gpu_full, headless_eval, synthetic, replay)
knowledge/       view_contract.yaml (W2); cue library (W3), exercise knowledge (W6)
src/coach/
  core/          registry, config, profiler, capabilities, paths, version
  perception/    PoseFrame, named skeleton indices, model files, tier1 backends
  source/        camera (auto API/index fallback), video, synthetic, replay
  filtering/     One Euro
  geometry/      angles, ISB body frame, scale, calibration, view azimuth
  features/      named, None-aware features
  engine/        RepFSM, setup validator, view contract
  recording/     SessionRecorder, session loader
  sim/           synthetic skeleton rig with ground truth
  app/           pipeline (no I/O), session, live window, overlay
tools/           measurement, acceptance and maintenance tools; setup/*.ps1
notebooks/       Colab research notebooks (not part of the product)
tests/           pytest
docs/            setup/, en/, runbooks, conventions, study/, devlog/
data/ models/    not in Git (only README and models.lock.json)
```

## Privacy

Recordings are written to `COACH_DATA_DIR`, outside the repository, and are never committed. Subjects are identified
by codes (`s01`, …). Recordings of other people are not uploaded to cloud services until the consent form covers it.

## License

Course project. Third-party: MediaPipe (Apache-2.0), OpenCV contrib (Apache-2.0).
