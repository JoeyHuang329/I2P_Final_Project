# Changelog

All notable changes to this project. Versions follow `MAJOR.MINOR.PATCH`; every recording stores
`app_version` (`<version>+g<git sha>[.dirty]`) in its `meta.json`.

## [0.2.0] — 2026-10-11 — Week 1 fixes + Week 2

### Fixed (found on the author's Windows 11 laptop)
- **Smart App Control** blocked the uv-managed Python's `_ssl` module (`unknown url type: https`) and the unsigned
  `.venv\Scripts\*.exe` launchers (`os error 4551`). `bootstrap.ps1` v2 now installs python.org Python 3.11 and sets
  `UV_PYTHON_PREFERENCE=only-system` when SAC is on; every command in docs/CI uses `uv run python -m …`;
  `tools/fetch_models.py` falls back to the signed `curl.exe`.
- **Built-in MIPI camera not visible to DirectShow.** Camera opening now tries Media Foundation then DirectShow
  (`source.camera.api: auto`), scans indices (`index: auto`), rejects black frames, retries without MJPG, and reports
  every attempt in `CameraOpenError`. `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` is set before importing OpenCV.

### Added
- `tools/setup/diagnose_windows.ps1` (read-only environment diagnosis), `tools/camera_probe.py`.
- Feature layer `coach.features` — 12 named, None-aware features (T2.1).
- `coach.engine.fsm.RepFSM` — pure, event-based rep counter with hysteresis, dwell, ROM gate, per-rep violations,
  physiological tempo, gap and timeout handling (T2.2) and 20 unit tests (T2.3).
- `tools/fit_fsm.py` — threshold fitting from labelled recordings (`--condition normal|half|pattern:…`) (T2.4).
- `coach.recording` — non-blocking `SessionRecorder` with `video_idx` alignment and atomic `meta.json` (T2.5);
  format documented in `docs/en/recording_format.md`. `tools/session_meta.py` to list/inspect/annotate sessions.
- `coach.engine.setup_check.SetupValidator` — six setup checks with hold time; view frozen when setup passes (T2.6).
- `knowledge/view_contract.yaml` + `coach.engine.view_contract.ViewContract.can_diagnose()`.
- Debug UI: guide silhouette, checklist, counter, phase, signal sparkline (T2.7).
- Minimal replay source/backend (`--profile replay`), pulled forward from W5 (T2.8, added task).
- MediaPipe `num_poses: 2` with subject tracking; `PoseFrame.n_persons`.
- CLI: `--exercise`, `--view`, `--subject`, `--condition`, `--no-record`, `--no-setup-check`.
- `notebooks/01_colab_env_check.ipynb` — Colab as the second machine (lockfile install, tests, env report, cross-machine replay).
- English documentation: `README.md`, `docs/en/{setup_quickstart,conventions,recording_format}.md`; Traditional
  Chinese README moved to `README.zh-TW.md`.

### Changed
- Synthetic source: per-rep depth pattern, standing lead-in, configurable person count; brighter background.
- `models/models.lock.json` is always read from the repository, regardless of `COACH_MODELS_DIR`.
- Ruff ignores E501 (CJK text width).

## [0.1.0] — Weeks 0–1

Foundation: uv environment and Windows bootstrap, camera/video/synthetic sources, MediaPipe Tasks backend,
registry and layered strict config, profiler, One Euro (stable + L0 branches), ISB body frame, gravity and roll
calibration, view azimuth estimation, synthetic ground-truth rig, contract tests, CI on Windows and Linux.
