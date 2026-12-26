# Bodyweight Coach: consolidated development package

Prepared 2026-12-22 for review, local staging and a future feature-branch push.
The archived training source was based on team v1 commit 3608244. The current
v1 branch was independently checked and matches that commit. No remote writes
were performed.

## Included changes

| Area | Contents |
| --- | --- |
| Original Coach | Push-ups (5 variations), squats (4), planks (4); existing prescription, calibration, recording/replay and bilingual UI |
| New exercise families | Burpees: standard, no jump and push-up; leg raises: double leg, single leg and bent knee; jumping jacks: standard, step and cross |
| New detectors | Prototype movement/phase-specific counting, posture checks, synthetic movement generators and negative tests for incomplete or incorrect variants |
| Sensor update | Two-person detection, original subject lock, tolerance of background passersby, reordered detections and brief occlusion; completed rep preservation and replay compatibility |
| Stillness update | Robust short-window displacement scaled by torso length; filters unreliable landmarks, tolerates small camera jitter, rejects sustained movement and does not count gaps as stillness |
| User interface | Existing interactive exercise selection, coach feedback and summaries; 22 animated exercise cards; 44 front/back muscle maps; English and Traditional Chinese text |
| Launcher | Launch_Coach.bat opens the existing English browser interface from the project folder |
| Windows desktop | Desktop shell, local FastAPI server, WebView2 rendering, PyInstaller spec, ICO, build batch scripts, portable ZIP output and optional Inno Setup installer |
| Build hygiene | Isolated .venv-build; package model directory forced to repository models during builds; frozen Coach uses its bundled pose models |
| Git readiness | Ignore local artifacts and diagnostics; branch CI desktop smoke check; manual Windows ZIP build workflow; push guide, updated README and changelog |

The 22-card catalog contains all 13 existing cards plus the nine new
equipment-free variants. No mobile/Android prototype, presentation PDFs or
poster source are included; those are separate from the Coach source tree.

## Main source areas

- catalog/, knowledge/packs/, knowledge/cues/, i18n/: variations and knowledge.
- src/coach/engine/, src/coach/features/, src/coach/sim/: counting and exercises.
- src/coach/perception/tier1/subject_lock.py and mediapipe_backend.py: subject lock.
- src/coach/engine/setup_check.py and config/defaults.yaml: hold-still behavior.
- src/coach/web/ and src/coach/app/: interface, background coaching and sessions.
- src/coach/desktop.py and packaging/: native shell and packaging configuration.
- tests/: 34 test modules, including the 23 parametrized new-movement cases,
  14 subject-lock cases and 27 setup-check cases.
- Prior detailed notes: SENSOR_UPDATE.md, STILLNESS_UPDATE.md, WINDOWS_APP.md.

## Validation

From the previous desktop packaging session: source HTTP startup and 32
setup/asset tests passed. This session rechecked the exact consolidated snapshot:
Python files parse, YAML loads, and all 22 cards have two muscle maps and an
animation. The package was staged through Git's ignore rules. Dependency
resolution from uv.lock succeeded in offline mode, but the locked SciPy wheel
was not available in the local cache. The full runtime tests therefore could
not be rerun in this restricted environment; the previous results are not
a substitute for testing this updated build.

The new exercises and the subject lock are synthetic/mocked prototypes, not
verified on physical camera recordings. New dedicated safety detectors were
not added. Voice WAVs are not bundled in the source archive; absent WAVs use
the existing beep/text fallback. EXE, camera, audio and installer tests on
Windows are still required. The manual GitHub build is untested.

## Excluded from the package

Git metadata, downloaded pose models (only checksum/URL lock is retained),
virtual environments, compiled binaries, release output, caches, user
recordings, calibration data, personal settings, secrets and old camera/device
diagnostics under docs/devlog/env/. The original project documentation,
synthetic skeleton regression fixtures, generated UI assets and author/license
information are retained. Removing diagnostic files from this ZIP does not
remove any existing tracked upstream files.

Original project version metadata is preserved as 0.3.0; this is an unreleased
feature branch, not a claimed tagged release. See PUSH_GUIDE.md.
