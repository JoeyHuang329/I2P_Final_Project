# coach — single-camera bodyweight training coach

[繁體中文](README.zh-TW.md)

> **Status: Week 3 of 10** (version 0.3.0). W0–W2 foundation (geometry, squat rep counting, setup validator, recorder,
> replay) plus W3: push-up counting with a posture gate, plank time-under-tension (`HoldFSM`), bilingual UI and cue
> library (zh-TW / en), pre-synthesised reflex voice cues with a low-latency audio engine, the first L0 fault detector
> (plank sag) and latency-measurement tools. The remaining detectors come in W4, programming in W6.
> The final English README is rewritten in W10 (T10.4).

A laptop webcam watches you squat, push up or hold a plank, counts only the reps that meet the range-of-motion gate,
and (from W3) tells you what to fix. Everything runs locally on a Windows laptop; Colab is used only for offline research.

## Quick start (Windows PowerShell)

```powershell
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1     # first time; then open a new terminal

uv run python -m pytest -q                                             # ~260 tests, ~40 s, no camera needed
uv run python -m coach --profile synthetic --exercise squat            # synthetic skeleton, no camera/model
uv run python -m coach --exercise squat --view lateral --subject s01   # real camera: setup check -> count -> record
uv run python -m coach --exercise plank --view lateral --lang en       # W3: plank timer + spoken sag warning
uv run python tools/synth_cues.py --lang all --engine sapi             # W3: build the voice-cue cache (once)
```

Always `uv run python -m …`, never `uv run pytest` / `uv run coach` — see
[Troubleshooting](docs/en/setup_quickstart.md#troubleshooting) (Windows Smart App Control).

| Document | Language |
|---|---|
| [Setup quickstart + troubleshooting](docs/en/setup_quickstart.md) | EN |
| [Coordinate & sign conventions](docs/en/conventions.md) | EN (zh: `docs/conventions.md`) |
| [Session recording format](docs/en/recording_format.md) | EN |
| Step-by-step setup `docs/setup/00–07` (07 = audio & TTS) | zh-TW |
| Weekly runbooks `docs/runbook_w0_w1.md`, `docs/runbook_w2.md`, `docs/runbook_w3.md` | zh-TW |
| Open questions for the author `docs/NEEDS_FROM_YOU_v3.md` | zh-TW |
| [Changelog](CHANGELOG.md) | EN |

## Architecture (as of W3)

```
FrameSource ──► PoseBackend ──► Tier1Pipeline ──────────────► SetSession ──────────► overlay / recorder
(camera|video|   (mediapipe|     One Euro (2 branches)         SetupValidator (6 checks)   │
 synthetic|       synthetic|     body frame (ISB), gravity      RepFSM | HoldFSM            │ CueRequest
 replay)          replay)        view azimuth, features (13)    L0 detectors (PL_SAG)       ▼
                                 + L0-branch features           ViewContract (frozen)    AudioEngine
                                                                                         (pre-synthesised WAV,
                                                                                          PortAudio callback)
```

- **Registry + explicit plugin list** (`core/registry.py`, `plugins.py`): sources and backends are chosen by config.
- **Layered, strict config** (`config/defaults.yaml` → profile → user → `--set`): unknown keys are errors.
- **Pure core**: `Tier1Pipeline` and `RepFSM` do no I/O, so they are unit-tested with synthetic signals and replayed deterministically.
- **Replay-first**: every live run records raw poses; any change can be re-evaluated on past recordings.
- **Reflexes are looked up, not generated**: safety cues are synthesised at build time; at run time the audio
  callback only copies samples, and every cue logs `t_frame → t_decided → t_request → t_first_write` for latency analysis.

## Week 0–3 tasks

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
| T3.1 push-up counting + posture gate | `engine/fsm.py`, `features/core.py` | `tests/test_session_e2e.py` |
| T3.2 plank `HoldFSM` (total / effective time, breaks) | `engine/hold.py` | `tests/test_hold.py` |
| T3.3 i18n + cue library | `i18n/`, `knowledge/cues/`, `i18n.py`, `app/text.py` | `tests/test_cues.py`, `tests/test_overlay.py` |
| T3.4 pre-synthesised voice cues | `tools/synth_cues.py`, `audio/bank.py` | `tests/test_audio.py` |
| T3.5 audio engine | `audio/engine.py`, `tools/audio_check.py` | `tests/test_audio.py` |
| T3.6 end-to-end latency (high-speed video) | `tools/latency_report.py`, `tools/latency_hs.py`, `--flash` | `docs/devlog/w3_latency/` |
| T3.7 first L0 detector: plank sag | `engine/detectors/` | `tests/test_detectors.py` |
| Golden-session regression *(added)* | `tools/golden.py`, `tests/data/golden/` | `tests/test_golden.py` |

## Repository layout

```
config/          defaults.yaml + profiles/ (laptop_demo, gpu_full, headless_eval, synthetic, replay)
knowledge/       view_contract.yaml (W2), cues/ (W3); exercise knowledge (W6)
i18n/            UI strings (zh_TW, en)
src/coach/
  core/          registry, config, profiler, capabilities, paths, version
  perception/    PoseFrame, named skeleton indices, model files, tier1 backends
  source/        camera (auto API/index fallback), video, synthetic, replay
  filtering/     One Euro
  geometry/      angles, ISB body frame, scale, calibration, view azimuth
  features/      named, None-aware features
  engine/        RepFSM, HoldFSM, detectors/, setup validator, view contract
  audio/         WAV utilities, cue bank, low-latency audio engine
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

Course project. Third-party: MediaPipe (Apache-2.0), OpenCV contrib (Apache-2.0), Pillow (MIT-CMU),
sounddevice/PortAudio (MIT). Build-time only: edge-tts (an unofficial client of a Microsoft online service — fine for
a course project, to be replaced for any commercial use), Kokoro (Apache-2.0).
