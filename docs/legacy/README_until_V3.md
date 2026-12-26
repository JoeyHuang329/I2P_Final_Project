> **Historical.** This README describes v1 to V3 (November–December 2026). The current one is [README.md](../../README.md). Links below may be out of date.

# Bodyweight Coach V3

**Windows x64** · The existing installer is the original V3 build; rebuild for source-only hotfixes. [Download the V3 installer](installer/BodyweightCoach_V3_Setup.exe) from the file page using Download raw file. The unsigned installer includes the full pose model and Python. For a source checkout, install Git LFS and run `git lfs pull` to retrieve the installer.

See [START_HERE.md](START_HERE.md) for desktop setup, local AI and Boss Battle. Build details are in [WINDOWS_APP.md](WINDOWS_APP.md).

# coach — a single-camera bodyweight training coach

[繁體中文](README.zh-TW.md)

## V2 with the V3 updates installed

See [START_HERE.md](START_HERE.md) for the Windows launcher and optional local AI. The sections below document earlier releases.

## Training and desktop extension (December 22, 2026)

This separate source copy is based on v1 at commit `3608244`. It retains the
13 original cards and replaces the previous arm drills with nine new
equipment-free cards (22 total).

- Burpees: standard with jump, no-jump, and push-up burpees.
- Leg raises: double-leg, single-leg, and bent-knee.
- Jumping jacks: standard, step, and cross jacks.

The subject-lock sensor upgrade and hold-still fix are included (see
[SENSOR_UPDATE.md](SENSOR_UPDATE.md) and [STILLNESS_UPDATE.md](STILLNESS_UPDATE.md)).

**Windows:** after initial setup, double-click `Launch_Coach.bat` to open the browser UI.
For the standalone desktop application, run `Build_Windows.bat` and follow
[WINDOWS_APP.md](WINDOWS_APP.md). The package contains build scripts, not a
precompiled EXE. See [PACKING_REPORT.md](PACKING_REPORT.md) for the consolidated
changes and validation limits. The original v1 history below is retained.
The burpee detector checks a complete posture sequence and requires a
jump for jumping variants; push-up burpees also require the push-up.
Leg raises check torso orientation, leg geometry and movement range.
Jacks check coordinated arm/leg poses, not airborne time or ground contact.
Keep the entire body visible, including hands and feet. These are prototype
detectors tested with synthetic movements, not validated on a real webcam.
New dedicated safety detectors are not included. Muscle maps are approximate
and the new knowledge cards are marked draft.

Run on Windows from this extracted directory:

```powershell
uv sync --locked
uv run python tools/fetch_models.py --variant full
uv run python -m coach.web --lang en
```

Try a camera-free demo on any card, or run:

```powershell
uv run python -m coach --profile synthetic --variation bu_std --headless --no-audio --no-record
uv run python -m pytest tests/test_bodyweight.py tests/test_subject_lock.py
```

Animated demonstrations and muscle maps are included. New bilingual cue
text is included; new spoken cue WAVs can be generated with
`uv sync --locked --group tts` then `uv run python -m coach.build cues`.
Original historical 13-card and test-count statements below describe v1.

> **Status: v1 MVP (branch `v1`, code packs A → C, November 2026).** 13 variation cards for push-ups, squats and
> planks, a camera-verified prescription loop (four knobs), three safety detectors, bilingual voice (zh-TW / en),
> a mouse-only browser UI, and an evaluation toolchain that turns recordings into an English report.
> 360 automated tests pass on Windows and Ubuntu CI. Real-person evaluation numbers are being collected
> (see [Evaluation](#8-evaluation) — cells marked ⟨TBD⟩ are filled in by `tools/mvp_report.ps1`).

A laptop webcam watches you do a push-up, squat or plank. You pick a **variation card** (for example *incline
push-up with hands on a chair*). The coach tells you, by voice, how to set up; **checks on camera** that you did;
counts **only** the reps that meet the card's standard; and warns you within a fraction of a second when your
form becomes unsafe — in Traditional Chinese (Taiwan) or English. Everything runs locally on one Windows laptop,
with no GPU, no cloud service and no language model at run time.

---

## Contents

1. [What it does](#1-what-it-does)
2. [Requirements](#2-requirements)
3. [Installation (Windows, PowerShell, uv)](#3-installation-windows-powershell-uv)
4. [Running it](#4-running-it)
5. [The variation cards](#5-the-variation-cards)
6. [How it works](#6-how-it-works)
7. [Recording, replay and golden sessions](#7-recording-replay-and-golden-sessions)
8. [Evaluation](#8-evaluation)
9. [Configuration](#9-configuration)
10. [Testing and CI](#10-testing-and-ci)
11. [Repository layout](#11-repository-layout)
12. [Troubleshooting](#12-troubleshooting)
13. [Roadmap](#13-roadmap)
14. [Known limitations](#14-known-limitations)
15. [Documentation index](#15-documentation-index)
16. [Privacy, licences and credits](#16-privacy-licences-and-credits)

---

## 1. What it does

| Capability | What you see / hear | Where in the code |
|---|---|---|
| **Variation cards** | 13 MVP cards (5 push-up, 4 squat, 4 plank) with an animated mannequin, front/back muscle map with evidence level, how-to, cautions and a camera-placement diagram | `catalog/*.yaml`, `knowledge/packs/`, `src/coach/build/` |
| **Setup check** | 7 checks (full body, distance, camera level, viewing angle, lighting, hold still, one person); each failing check shows the measured value and the target, e.g. *"brightness 38, needs ≥ 45"* | `src/coach/engine/setup_check.py`, `src/coach/app/setup_text.py` |
| **Prescription loop (K1–K4)** | Spoken set-up instructions; the static knobs (K1 incline, K2 width, knee contact) are measured once you are in the start position; per-rep knobs (K3 range of motion, K4 tempo) are checked after every rep; one correction at a time | `src/coach/engine/prescription.py` |
| **Strict counting** | Half reps, bouncing, too-fast reps and reps with a safety fault do not count; plank counts *effective* time under tension | `src/coach/engine/fsm.py`, `hold.py` |
| **Safety warnings** | Push-up hip sag, squat knee valgus, plank sag — an 80 ms beep followed by a short spoken cue | `src/coach/engine/detectors/` |
| **Bilingual voice** | 97 cues × zh-TW / en, synthesised at build time with neural voices; switch language at any time | `knowledge/cues/`, `i18n/`, `src/coach/audio/` |
| **Browser UI** | Home → exercise → card → live → summary, mouse only; self-check page, standing calibration, replay mode, judge mode | `src/coach/web/` |
| **Recording & evaluation** | Every set is recorded (skeleton, events, optional video); recordings can be replayed with the current code and scored against hand-labelled ground truth | `src/coach/recording/`, `src/coach/eval/`, `tools/eval.py` |

### The four mentor promises for the MVP

| Promise | Implemented by | Verified by |
|---|---|---|
| Tests and verification of **safety warnings** | 3 detectors with phase gate, view contract, time-based confirm window, cooldown; latency time-stamps at every stage | Synthetic fault-injection tests; `tools/eval.py safety` (per-rep precision/recall, latency breakdown) |
| **Bilingual voice** | Pre-synthesised edge-tts neural voices (SAPI fallback), WASAPI low-latency playback | i18n parity tests, WAV manifest verification, live playback logs |
| **Counting mechanism** | `RepFSM` with hysteresis, dwell, ROM gate and violation flags; `HoldFSM` for planks | FSM unit tests, synthetic end-to-end tests, `tools/eval.py counting` against ground truth |
| **Prescription loop on four knobs**, verified on camera, for push-ups and squats | Catalog-driven knobs, view-contract gating, two-stage squat set-up | `test_prescription*.py`, `tools/eval.py prescription` |

---

## 2. Requirements

| | Minimum | Development / demo machine |
|---|---|---|
| OS | Windows 10/11 (demo platform); Ubuntu works for tests and CI | Windows 11 |
| CPU | Any recent x86-64 (MediaPipe runs on CPU via XNNPACK) | AMD Ryzen AI 9 465 — pose inference ≈ 18 ms/frame |
| GPU | Not required | RTX 5070 Laptop 8 GB (unused by the MVP) |
| Camera | Built-in or USB webcam, 720p @ 30 fps | Built-in FHD webcam, opened as 1280×720 @ 30 via MSMF |
| Audio | Any output device; WASAPI is preferred automatically | Realtek built-in speakers |
| Room | About 2.5–3 m between you and the camera | — |
| Python | 3.11 (managed by **uv**; no conda) | — |
| Shell | PowerShell 7 (no WSL) | — |

No Docker is used. Internet access is needed only once: to install packages, download the pose model and
synthesise the voice cues.

---

## 3. Installation (Windows, PowerShell, uv)

### 3.1 One-shot bootstrap (first time)

```powershell
git clone https://github.com/JoeyHuang329/I2P_Final_Project.git D:\Projects\coach
Set-Location D:\Projects\coach
git switch v1                                     # the MVP lives on the v1 branch until W10
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
```

`bootstrap.ps1` is idempotent. It:

1. installs Git, uv and the VC++ runtime with winget (`-SkipWinget` to skip);
2. detects **Smart App Control** and, if it is on, uses the signed python.org Python 3.11 instead of uv's;
3. sets the user environment variables `COACH_DATA_DIR` (recordings, calibration, voice cache) and
   `COACH_MODELS_DIR` (pose models), by default under `D:\proj\`;
4. creates `.venv` exactly from `uv.lock` and checks that `ssl`, `cv2` and `mediapipe` import;
5. downloads the MediaPipe Pose Landmarker models and verifies their SHA-256 against `models/models.lock.json`;
6. runs the test suite.

Open a **new** terminal afterwards so the environment variables are visible.

### 3.2 Manual installation

```powershell
uv sync --locked                                  # runtime + dev group (pytest, ruff, matplotlib, pandas, httpx)
uv run python tools/fetch_models.py --variant full
$env:COACH_DATA_DIR = "D:\proj\data"              # optional; defaults to .\data
$env:COACH_MODELS_DIR = "D:\proj\models"          # optional; defaults to .\models
```

### 3.3 Voice cues (once, and after editing any cue text)

```powershell
uv sync --locked --group tts                      # edge-tts (+ comtypes for SAPI on Windows)
uv run python -m coach.build cues                 # 97 cues x 2 languages; falls back to SAPI if edge-tts fails
uv sync --locked                                  # drop the build-only group again
```

The WAV files and a `manifest.json` (SHA-256 of each file and of its text) go to
`<COACH_DATA_DIR>\cache\audio\<lang>\`. If a cue is missing at run time the engine plays a beep and the home
page self-check turns red.

### 3.4 Verify

```powershell
uv run python -m pytest -q                        # 360 passed, 2 skipped (~2–4 min)
uv run python -m ruff check src tests tools       # All checks passed!
uv run python tools/env_report.py                 # OS, CPU, camera, audio, package versions
```

> Always run tools as **`uv run python -m …`**, never `uv run pytest` or `uv run coach`: Smart App Control blocks
> the unsigned `.exe` launchers in `.venv\Scripts\`.

---

## 4. Running it

### 4.1 Browser UI (recommended)

```powershell
uv run python -m coach.web                        # opens http://127.0.0.1:8765/
# or double-click tools\setup\start_coach.cmd
```

1. **Home** — the self-check (catalog, knowledge, card images, voice cache, pose model, camera, calibration, font,
   data folder) should be all green; red items show how to fix them.
2. **Standing calibration** — face the camera, stand straight for ~3 s. This fixes camera roll, gravity direction
   and your reference shoulder-to-torso ratio; every later set loads it automatically. *Do this whenever the camera
   moves.*
3. **Choose an exercise → a card** — read the card, optionally tick *slow down* (K4), press **Start**.
4. **Live page** — the setup checklist turns green (stand still for 1 s), the card is introduced, you get into the
   start position and the static knobs are confirmed (or corrected), then counting starts.
5. **Summary** — valid / attempted reps, why each invalid rep did not count, per-knob compliance, safety alerts,
   muscle map.

Other modes: **Replay** (home page → pick a recording; same pipeline, no camera) and **language switch** (top
right; screen and voice change together).

```powershell
uv run python -m coach.web --profile judge        # judge mode: skeleton-only preview, 60 s idle → home
uv run python -m coach.web --profile synthetic    # no camera: a synthetic mannequin performs the card
uv run python -m coach.web --lang en --port 8766
```

### 4.2 Command line (OpenCV window)

```powershell
uv run python -m coach --list-variations
uv run python -m coach --variation pu_incline --subject s01
uv run python -m coach --variation sq_std --slow --condition "error:K4+K3"      # condition = what you were told to do
uv run python -m coach --variation pu_std --calib "$env:COACH_DATA_DIR\calib\last_standing.json"
uv run python -m coach --exercise plank --view lateral --lang en
uv run python -m coach --profile synthetic --variation pu_narrow                 # no camera, known ground truth
```

Keys in the window: `c` standing calibration, `l` switch language, `a` mute, `s` screenshot
(`<COACH_DATA_DIR>\screens\`), `m` mirror, `r` raw skeleton, `p` profiler report, `q` / `Esc` quit.
At the end of a set you are asked for your RIR (reps in reserve); press Enter to skip.

### 4.3 Setup doctor (text-mode diagnosis of the 7 checks)

```powershell
uv run python tools/setup_doctor.py --variation pu_std --seconds 30
uv run python tools/setup_doctor.py --variation pu_std --scenario T3     # print test scenario T3 first
```

```
t=  3.5  ✓Full body ✓Distance ·Camera level ✓View ✓Lighting ✗Hold still ·One person | Hold still: still moving, freeze for ~1 s · jitter 0.052, needs ≤ 0.030
```

At the end it prints the share of time each check failed and when "all pass for 1 s" first happened.
[`docs/setup_test_scenarios.md`](docs/setup_test_scenarios.md) lists 15 scenarios that deliberately turn each
check red (wave a hand, switch off the light, walk out of frame, …).

---

## 5. The variation cards

All thresholds live in `catalog/*.yaml` (card overrides) and `config/defaults.yaml` (defaults). Angles in degrees.
"View" is the person's azimuth |φ| relative to the camera: 0° = facing it, 90° = side-on.

### Push-ups — counting signal: 2D elbow angle (shoulder–elbow–wrist)

| Card | View | Top / descend / bottom enter / bottom exit | K1 incline (toe → wrist) | K2 width | K3 bottom | Safety |
|---|---|---|---|---|---|---|
| `pu_wall` wall | side 65–90° | 160 / 150 / 100 / 110 | 45–80° | — | ≤ 100° | PU_SAG |
| `pu_incline` hands on chair | side | 160 / 150 / 95 / 105 | 10–32° | — | ≤ 95° | PU_SAG |
| `pu_knee` kneeling | side | 160 / 150 / 90 / 100 | −8–10° + knees on floor | — | ≤ 90° | PU_SAG (shoulder–hip–knee) |
| `pu_std` standard | side | 160 / 150 / 90 / 100 | −8–10° | — | ≤ 90° | PU_SAG |
| `pu_narrow` narrow | oblique-side 45–65° | 150 / 140 / 95 / 105 | — | wrist ÷ shoulder width 0.4–0.8 | ≤ 95° | PU_SAG |

### Squats — counting signal: 2D knee angle (hip–knee–ankle); two-stage set-up

Stance width is measured **facing** the camera; the coach then says *"turn sideways"* and counts from the side.

| Card | Set-up → counting view | Top / descend / bottom enter / bottom exit | K2 ankle ÷ shoulder width | K3 bottom |
|---|---|---|---|---|
| `sq_chair` to a chair | frontal 0–25° → side 65–90° | 165 / 155 / 115 / 125 | 0.9–1.4 | 85–115° (touch the chair edge) |
| `sq_std` standard | frontal → side | 165 / 155 / 95 / 105 | 0.9–1.4 | ≤ 95° |
| `sq_wide` wide | frontal → side | 165 / 155 / 100 / 110 | 1.4–2.0 | ≤ 100° |
| `sq_split` split squat | side (single stage) | 150 / 140 / 100 / 110 (front-knee angle, 3D) | split length ÷ leg length 0.8–1.3 | ≤ 100° |

### Planks — time under tension, signal: signed body-line angle (+ = sag, − = pike)

| Card | View | Valid band | Safety |
|---|---|---|---|
| `pl_std` forearm | side | −10° … +8° | PL_SAG (> 8°) |
| `pl_knee` kneeling | side | −10° … +8° (shoulder–hip–knee) | PL_SAG |
| `pl_long` long lever | side | −10° … +8° | PL_SAG |
| `pl_side` side plank | frontal | −10° … +8° | — |

**K4 tempo** (all rep cards): when *slow down* is on, every eccentric phase must last 2.5–4.0 s.

---

## 6. How it works

### 6.1 Pipeline

```
Camera (MSMF 1280x720@30) ─► capture thread (perf_counter time stamps)
  └─► Tier1Pipeline
        MediaPipe Pose Landmarker (full, CPU) ─► 33 2D keypoints + world 3D + visibility
        roll correction · scale (torso length) · view azimuth φ (3 estimators, fused, frozen per set)
        One Euro filter: stable branch (counting, display) / low-latency branch (safety detectors)
        feature layer: named, unit-carrying, None-able features (elbow angle, body line, width ratios, …)
  └─► SetSession (one per set)
        setup check (7) ─► prescription (setup → prescribe → [turn] → counting)
        RepFSM / HoldFSM · safety detectors (phase gate, view contract, confirm window, cooldown)
        CuePolicy ─► AudioEngine (pre-synthesised WAV, PortAudio callback, WASAPI)
  └─► Recorder: tier1.npz (skeleton), events.jsonl, meta.json, video.mp4 (optional)
Web: FastAPI ── EngineService (background thread runs all of the above) ── MJPEG preview + SSE state
```

### 6.2 Key design decisions (problem → choice → why)

| Problem | Choice | Why (alternatives considered) |
|---|---|---|
| Whole-body keypoints in real time on a laptop CPU, **including feet** (K1 is a toe-to-wrist line) | **MediaPipe Pose Landmarker (BlazePose, full)**: 33 keypoints incl. heel and toe, plus world 3D | MoveNet / YOLO-pose have 17 COCO points and no feet; OpenPose is heavy and research-licensed; RTMPose/RTMW need a GPU (kept as an optional, disabled Tier 2) |
| Keypoint jitter vs. warning latency | **One Euro filter**, applied after normalising by torso length, in **two branches** (min cut-off 1.0 for counting, 3.0 for safety) | A Kalman filter needs a motion model; a moving average has a fixed lag |
| A single 2D camera distorts angles depending on where the person faces | Estimate the azimuth φ, **freeze it per set**, and consult a **view contract** (`knowledge/view_contract.yaml`) that says in which φ range each measurement is reliable, degraded or off | A synthetic sweep (`tools/view_sweep.py`) showed 2D width ratios are stable at 0–55°, 2D joint angles need ≥ 55–60°, and world-3D values are too noisy |
| Squat stance must be seen from the front, squat depth from the side | **Two-stage squat**: measure stance frontally, then "turn sideways" and count | No single angle passes both (at 45°: 3D knee error 10.4° > 8°, 3D stance error 0.48 > 0.15) |
| Width knobs (hands, feet) | **2D ratios** (wrist ÷ shoulder distance, ankle ÷ shoulder distance) | Both distances lie on the body's left–right axis and shrink together when the person turns |
| "Does this rep count?" | Pure-function **finite state machine**: hysteresis, minimum dwell, ROM gate (half rep), violation flag; posture gate for push-ups | Deterministic, unit-testable with synthetic signals, replayable on recordings |
| Corrections must not overwhelm or punish | Prescription loop: **one correction at a time**, measure only in the start position (median of 0.5 s), "unknown" when the view cannot see it, **never block counting** (decision D8) | — |
| Warnings fast but not trigger-happy | Time-based **confirm window** (80–120 ms), phase gate, cooldown 4 s, thresholds × 1.25 in degraded views | Frame-count windows vary with frame rate |
| Voice that is fast, consistent and offline | **Pre-synthesise** all 97 cues at build time (edge-tts neural voices, SAPI fallback); play from memory through a PortAudio callback | Run-time cloud TTS adds 300–800 ms and needs the network; no LLM at run time |
| Mouse-only UI without losing latency | Camera owned by Python; browser is a **display** (server-side MJPEG + SSE); server-rendered Jinja, ~75 lines of JS | getUserMedia/WebRTC adds an encode/network hop; an SPA adds a front-end toolchain |
| Prove changes on the judges' laptop | Everything tunable is YAML; **replay-first** evaluation; golden recordings in the test suite | — |

### 6.3 Safety detectors

| Code | Exercise | Signal | Threshold (reliable / degraded) | Confirm | Reliable view |
|---|---|---|---|---|---|
| `PU_SAG` | push-up | body-line angle (kneeling: shoulder–hip–knee) | > 10° / > 12.5° | 100 ms | 65–90° (degraded 40–65°) |
| `SQ_VALGUS` | squat | knee ÷ ankle separation, drop vs. this set's standing baseline | ≥ 25% / ≥ 31% | 120 ms | 0–25° (degraded 25–50°) |
| `PL_SAG` | plank | body-line angle | > 8° / > 10° | 80 ms | 65–90° (degraded 45–65°) |

A detected fault marks the current rep invalid and plays an L0 cue (beep + voice) that interrupts lower-priority
speech. Because two-stage squats count from the side, `SQ_VALGUS` is silent there by design ("if it cannot be seen,
do not say it").

### 6.4 Latency is measured, not assumed

Each warning records `t_onset` → `t_confirm` → `t_decided` → `t_request` → `t_first_write` → DAC delay.
`tools/latency_report.py --latest` and `tools/eval.py safety` split the time into the deliberate confirm window and
processing + audio. On the demo laptop the audio part alone is ≈ 8 ms (request → first write, P50) + ≈ 11 ms
(DAC buffer).

---

## 7. Recording, replay and golden sessions

Every set is written to `<COACH_DATA_DIR>\sessions\<date>_<time>_<subject>_<exercise>_<view>\`:

| File | Content |
|---|---|
| `tier1.npz` | per-frame raw keypoints, visibility, world 3D, time stamps |
| `events.jsonl` | phase changes, reps, knob checks, detections, cues with latency time stamps |
| `meta.json` | app version (`<version>+g<sha>`), card, condition, calibration at start, config snapshot, summary |
| `video.mp4` | optional; never committed |

```powershell
uv run python -m coach --profile replay --set source.replay.session="D:\proj\data\sessions\<dir>"
uv run python tools/eval.py replay <dir>                  # live vs. replay, min angle of every rep
uv run python tools/golden.py add "<session dir>" --name s01_pu_incline_demo --expect-valid 3 --expect-attempted 5
uv run python tools/golden.py check                       # re-run every golden session
```

Golden sessions (`tests/data/golden/`) keep the **skeleton only** plus the expected result you counted yourself, the
card and the K4 switch; `tests/test_golden.py` replays them on every test run.

---

## 8. Evaluation

The evaluation re-plays your recordings with the **current** code (using the card, K4 switch and calibration they
were recorded with) and compares them with hand-written ground truth.

```powershell
uv run python tools/eval.py gt-template --since 2026-11-23          # one blank row per new recording
uv run python tools/eval.py gt-set <dir> --attempted 8 --valid 4 --faults "3:PU_SAG;6:PU_SAG"
uv run python tools/eval.py gt-set <dir> --knobs "incline=22"        # optional: protractor / phone level
pwsh tools/mvp_report.ps1                                            # tests + counting + prescription + safety + latency
```

| Output | Content |
|---|---|
| `docs/mvp/ground_truth.csv` | what the person was **told** to do and actually did (not what the system said) |
| `docs/mvp/eval/counting.md` + `figs/` | true vs. replay vs. live counts; per-rep bottom-angle bar charts with thresholds |
| `docs/mvp/eval/prescription.md` | confirmation rate and time; K1/K2 error vs. measured truth |
| `docs/mvp/eval/safety.md` | per-rep TP/FP/FN per detector; latency breakdown (target confirm → sound ≤ 200 ms) |
| `docs/mvp/MVP_REPORT.md` | English summary: every promise × measure × target × result |

Acceptance targets were fixed **before** any real data was collected (decision I-5), e.g. exact valid count in
≥ 80 % of sets, rep error rate ≤ 10 %, prescription confirmed in ≥ 90 % of sets, warning p95 ≤ 200 ms.

Current numbers: **⟨TBD⟩** — the 7-segment MVP recording (see `docs/runbook_v1_day2.md` §4) is in progress.
Synthetic results: all end-to-end scenarios in the test suite (correct reps, half reps, injected sag and valgus,
two-stage squats, slow eccentric) produce the expected counts and warnings.

---

## 9. Configuration

Configuration is layered and strict (unknown keys are errors):

```
config/defaults.yaml  →  config/profiles/<profile>.yaml  →  user file (--user)  →  --set key=value
```

| Profile | Use |
|---|---|
| `laptop_demo` | built-in camera index 0 via MSMF, MediaPipe full on CPU |
| `judge` | browser UI for judges: skeleton-only preview, idle → home after 60 s, no debug controls |
| `synthetic` | parametric mannequin instead of a camera (tests, demos without a camera) |
| `replay` | re-run a recording; no new recording |
| `headless_eval` | offline video, no window |
| `gpu_full` | experiments with the optional Tier 2 |

```powershell
uv run python -m coach --print-config                                   # merged config + which layers applied
uv run python -m coach --variation pu_std --set engine.fsm.pushup.bottom_enter=95
uv run python -m coach --set setup.max_jitter=0.04 audio.cooldown_s=6
```

Where to change what:

| To change | Edit |
|---|---|
| A card's knob ranges, FSM thresholds, detectors | `catalog/<exercise>.yaml` |
| Default FSM / detector / setup-check / audio parameters | `config/defaults.yaml` |
| Which viewing angles each measurement trusts | `knowledge/view_contract.yaml` |
| Spoken / on-screen text | `knowledge/cues/<lang>.yaml`, `i18n/<lang>.yaml` (then rebuild cues) |
| Muscles, evidence, how-to | `knowledge/packs/*.yaml` (validate with `uv run python -m coach.kb validate <file>`) |

---

## 10. Testing and CI

```powershell
uv run python -m pytest -q                                  # everything that needs no camera / model file
$env:COACH_TEST_CAMERA = 1; uv run python -m pytest -m camera   # with a real camera
```

| Layer | Examples |
|---|---|
| Unit | FSMs on synthetic signals, One Euro, geometry, features, setup check |
| Contract | no hard-coded CJK strings in `src/`, both languages have the same cue IDs and placeholders, config schema, knowledge-pack validation |
| End-to-end (synthetic mannequin) | every card through the whole pipeline, incl. injected faults, two-stage turns, slow eccentric, web UI, evaluation tools |
| Golden recordings | real-person skeletons + hand-counted answers |

Tests never write to your real `COACH_DATA_DIR` (redirected to a temp folder). GitHub Actions runs lint, tests and
CLI / web / knowledge-pack smoke checks on `windows-latest` and `ubuntu-latest` for every push to `main` and `v1`.
Before each code pack was delivered, the full suite was also run on a clean clone with the patch applied.

---

## 11. Repository layout

```
catalog/            variation cards (pushup, squat, plank)
config/             defaults.yaml + profiles/
knowledge/          view_contract.yaml, cues/ (zh_TW, en), packs/ (knowledge packs), muscles.yaml, kb_rules.yaml
i18n/               UI strings (zh_TW, en)
assets/bodymap/     self-drawn body-map polygons
src/coach/
  core/             config, registry, paths, profiler, version
  perception/       PoseFrame, skeleton indices, model files, Tier 1 backends
  source/           camera (API / index fallback), video, synthetic, replay
  filtering/        One Euro filter
  geometry/         angles, scale, standing calibration, view azimuth
  features/         named, None-aware features
  engine/           RepFSM, HoldFSM, prescription loop, setup check, view contract, detectors/
  audio/            WAV utilities, cue bank, low-latency audio engine
  recording/        session recorder and loader
  sim/              parametric synthetic mannequin (ground truth for tests and sweeps)
  app/              pipeline, set session, live OpenCV window, overlay, engine service, health check
  web/              FastAPI app, templates, static files, generated card images
  kb/               knowledge-pack schema, validator, merge, CLI
  build/            body maps, mannequin GIFs, voice synthesis
  eval/             ground truth, replay, counting / prescription / safety evaluation, MVP report
tools/              measurement, evaluation and maintenance scripts; setup/*.ps1, *.cmd
tests/              pytest (+ data/golden/)
docs/               runbooks, devlogs, mvp/ (sweeps, report, ground truth), setup/, en/
data/  models/      not in Git (only README and models.lock.json)
```

---

## 12. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| "Lighting" red although the room is bright | Brightness is measured **on your body only**: dark clothes or a window behind you | Light from the camera side; wear light clothes |
| "Hold still" never stays green | Any movement (even turning your head to the screen) resets the 1-s timer | Freeze for ~1 s; see scenarios T2/T3 |
| "Full body" red: *too close to the edge: left ankle* | A visible joint is within 3 % of the frame border | Move toward the centre of the frame |
| "Distance" red after lying down for a push-up | A prone body is horizontal and fills less of the frame | Do the setup check **standing**; the prescription takes over once you are down |
| Prescription never confirms | You are not yet in the start position (it waits for the posture), or a knob is out of range | Follow the spoken correction; after 10 s counting starts anyway |
| Every rep is a half rep | Viewing angle at the edge of the reliable range, or the threshold does not suit you | Turn more side-on (check φ in the doctor); compare with `tools/eval.py replay` |
| No voice, only beeps | Cue cache missing or stale | `uv run python -m coach.build cues`; check the home-page self-check |
| Camera fails to open | Another app holds it (Teams, LINE), or Windows Studio Effects is on | Close the app; turn Studio Effects off; `uv run python tools/camera_probe.py` |
| `os error 4551` / `unknown url type: https` | Smart App Control blocks uv's Python | Re-run `bootstrap.ps1` (uses signed python.org Python); always `uv run python -m …` |
| `address already in use` | An old web server is still running | Close it, or `--port 8766` |

More: [`docs/en/setup_quickstart.md`](docs/en/setup_quickstart.md),
`docs/setup/06_windows_troubleshooting.md` (zh-TW).

---

## 13. Roadmap

| Stage | Goal | Gate |
|---|---|---|
| **1. MVP wrap-up** (now) | One real-person number per mentor promise; demo rehearsed; tag `v0.9.0-mvp` | `MVP_REPORT.md` has no ⟨TBD⟩ except later items |
| **2. Complete product** (W8) | Persistent camera, first-run guide, shorter reflex cues, 3 more cards (`pu_decline`, `sq_narrow`, `pl_leglift`), teammate knowledge pack | A stranger finishes a set in 5 min without instructions |
| **3. Validation batch** (W9) | Remaining recordings, InfiniteRep public data, real-person view-contract re-computation, threshold tuning (YAML only) | `docs/report/eval.md` final |
| **4. Reproduction** (W9–W10) | Architecture tour, 8 timed change drills, clean-machine install | Mock exam: 3 changes within target time |
| **5. Delivery** (W10) | English report, 3-minute video, `v1` → `main`, tag `v1.0.0` | Pre-demo checklist all green |

---

## 14. Known limitations

- One subject, one room, one laptop camera so far; numbers do not yet generalise to other bodies.
- View-contract ranges come from a synthetic sweep with an assumed noise model; they will be re-computed on real
  recordings.
- Knee valgus has synthetic evidence only (two-stage squats count from the side, where it cannot be seen).
- Camera exposure-to-capture latency (≈ 1–2 frames) is not visible to the software; it needs a high-speed camera.
- "Hold still" currently mixes keypoint noise and real motion; six reflex cues are longer than 1.5 s; the camera is
  reopened for every set (~1.5 s). All three are scheduled for stage 2.
- The GPU and NPU are unused; fine-grained perception (fingers, scapulae, pelvic tilt) is out of scope for v1.

---

## 15. Documentation index

| Document | Language | Content |
|---|---|---|
| [`docs/runbook_v1_day2.md`](docs/runbook_v1_day2.md) | zh-TW | **Current runbook**: apply pack C, setup scenarios, 7 recordings, evaluation, golden sessions |
| [`docs/setup_test_scenarios.md`](docs/setup_test_scenarios.md) | zh-TW | 15 scenarios for the setup check, with a report form |
| `docs/runbook_v1_day1.md`, `docs/runbook_v1_day1_afternoon.md` | zh-TW | Packs A and B: CLI cards, web UI, self-check |
| `docs/devlog/v1_pack_a.md`, `v1_pack_b.md`, `v1_pack_c.md` | zh-TW | Implementation history and decisions per code pack |
| [`docs/mvp/view_sweep.md`](docs/mvp/view_sweep.md), [`k1_sweep.md`](docs/mvp/k1_sweep.md) | zh-TW | Synthetic sweeps behind the view contract and K1 ranges |
| [`docs/mvp/MVP_REPORT.md`](docs/mvp/MVP_REPORT.md) | EN | Generated evaluation report |
| [`docs/en/setup_quickstart.md`](docs/en/setup_quickstart.md) | EN | Setup and troubleshooting |
| [`docs/en/conventions.md`](docs/en/conventions.md) | EN | Coordinate and sign conventions |
| [`docs/en/recording_format.md`](docs/en/recording_format.md) | EN | Recording format |
| `docs/setup/00–07` | zh-TW | Step-by-step environment setup (07 = audio and TTS) |
| `docs/runbook_w0_w1.md` … `runbook_w3.md` | zh-TW | Weeks 0–3 runbooks |
| [`CHANGELOG.md`](CHANGELOG.md) | EN | Changes per release / code pack |

---

## 16. Privacy, licences and credits

**Privacy.** Recordings, calibration and the voice cache are written to `COACH_DATA_DIR`, outside the repository,
and are never committed. Recordings of other people are not uploaded to cloud services. Subjects are identified by codes (`s01`, …). Golden sessions in the repository contain
skeletons only — no images. The web server listens on `127.0.0.1` only.

**Licence.** Course final project (I2P); proprietary, all rights reserved by the authors.

**Third-party software.** MediaPipe (Apache-2.0), OpenCV contrib (Apache-2.0), NumPy / SciPy (BSD), Pillow
(MIT-CMU), OmegaConf (BSD), pydantic (MIT), FastAPI / Starlette (MIT), Uvicorn (BSD), Jinja2 (BSD),
sounddevice / PortAudio (MIT). Build time only: edge-tts (unofficial client of a Microsoft online service — acceptable
for a course project, to be replaced for any commercial use), Windows SAPI voices.

**Data (planned, stage 3).** InfiniteRep synthetic exercise videos (Infinity AI, CC BY 4.0).
