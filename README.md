# SPP Coach — a single-camera bodyweight training coach

[繁體中文](README.zh-TW.md) · I2P final project, Team 21 · v4, December 2026

A laptop webcam (or a phone) watches you train. The coach shows you how to set up, **checks on camera** that you did, counts **only** the reps that meet the standard, tells you **why** a rep did not count, and warns you by voice when your form breaks down. In Traditional Chinese or English.

Counting and safety use fixed, testable rules. **No language model, GPU or internet connection is needed for them.**

| Two players at once: laptop camera and phone | Review of a set, with the measured angle |
|---|---|
| ![Split screen of two players](docs/images/versus.png) | ![Review of a plank with the body-line angle](docs/images/review.png) |
| **An exercise card** | **"Tell the coach what you want to train"** |
| ![Squat card with ready pose and camera placement](docs/images/card.png) | ![Chat that builds a workout](docs/images/chat.png) |

<sub>Pictures use a synthetic person, not a recording of a real one.</sub>

## Contents

[What it does](#what-it-does) · [Quick start](#quick-start) · [Phone camera and multiplayer](#phone-camera-and-multiplayer) · [Cloud version](#cloud-version) · [Exercises](#exercises) · [How it works](#how-it-works) · [What has been verified](#what-has-been-verified) · [Configuration](#configuration) · [Tests](#tests) · [Repository layout](#repository-layout) · [Troubleshooting](#troubleshooting) · [Known limitations](#known-limitations) · [Documentation](#documentation) · [Privacy and licences](#privacy-and-licences)

## What it does

| | What you get |
|---|---|
| **Setup check** | Whole body in view, distance, camera level, viewing angle, light, holding still. A failing check shows the measured value and the target |
| **Strict counting** | Half reps, bouncing and unsafe reps do not count. A plank counts only the seconds held in a good position; lying on the floor does not count |
| **Reasons, not just numbers** | A rejected rep shows what was measured, what was needed and which joint was responsible |
| **Safety cues** | Sagging hips in push-ups and planks: a short beep, then a spoken cue |
| **Set review** | Replay with the skeleton, the angle, the limit line and slow motion; download as an annotated video |
| **Workouts** | A weekly plan or a chat ("legs, 15 minutes, my knee hurts") builds a workout that runs by itself: sets, automatic stop, rest timer |
| **Progress** | Keep going after the target for a bonus; a personal standard that adapts; XP, levels and history for every player |
| **Multiplayer** | Boss battle in turns, time trial or endurance, side by side with a second player on a phone |
| **Phone as camera** | Scan a QR code. The phone finds the body points itself; **no picture leaves the phone** |
| **Accounts and cloud** | Google sign-in or guest, separate records per person, files for Google Cloud Run |
| **Optional local AI** | Gemma 3 4B or GPT-OSS 20B (beta) through Ollama comments on a finished set. Everything works without it |

## Quick start

Windows 10/11, a webcam and PowerShell. Python 3.11 is managed by [uv](https://docs.astral.sh/uv/); conda, WSL and Docker are not needed.

```powershell
git clone https://github.com/JoeyHuang329/I2P_Final_Project.git D:\Projects\coach
cd D:\Projects\coach

# once: tools, environment variables, packages, pose model, tests
powershell -ExecutionPolicy Bypass -File .\tools\setup\bootstrap.ps1
```

Open a **new** terminal, then build the voice files (once, needs internet):

```powershell
uv sync --locked --group tts
uv run python -m coach.build cues
```

Start the coach:

```powershell
uv run python -m coach.web --profile demo          # everything that was tested with real people
uv run python -m coach.web                         # the basic coach, newer features off
uv run python -m coach.web --profile demo --lang en
```

The browser opens `http://127.0.0.1:8765/`. Stop with `Ctrl+C`.

1. Put the camera about 3 m away at waist height, and stand **side-on** (jumping jacks: face the camera).
2. Choose an exercise, look at **Get ready like this**, and press start.
3. Hold still until the checks turn green, then train.
4. Press **Review this set** on the result page.

**No camera?** Choose *Try with a synthetic body* on a card, or run `uv run python -m coach --profile synthetic --variation sq_std --headless --no-audio --no-record`.

<details><summary>Manual installation</summary>

```powershell
uv sync --locked
uv run python tools/fetch_models.py --variant full
$env:COACH_DATA_DIR = "D:\proj\data"        # optional, default .\data
$env:COACH_MODELS_DIR = "D:\proj\models"    # optional, default .\models
```
</details>

`installer/BodyweightCoach_V3_Setup.exe` is the older **V3** desktop app and does not contain the v4 features.

## Phone camera and multiplayer

```powershell
uv run python -m coach.web --profile demo           # window 1
pwsh tools/tunnel.ps1                               # window 2: PowerShell 7 and cloudflared
```

Start the server first, then the tunnel. If you restart the server, restart the tunnel too.

| To | Do this |
|---|---|
| Use a phone as the camera | Scan the QR code on the home page, press **Open camera**, then start an exercise with the phone camera on the laptop |
| Take turns on one laptop | **Multiplayer** → by turns → add a player → start. Boss HP carries over from turn to turn |
| Play at the same time | **Multiplayer** → at the same time → the second player scans the QR code **of the room**, types a name and opens the camera |

Joining needs no account. Through the tunnel only the phone and join pages can be reached; every other page answers *Forbidden*. The phone also works over mobile data and reconnects after losing the network.

## Cloud version

`--profile cloud` runs the same program without a local administrator: each person signs in with Google or continues as a guest, uses the camera of their own device, and sees only their own records.

It was first deployed to Google Cloud Run on 2026-12-26. **It has no multiplayer, set review or local AI**, and whether records survive a new deployment has not been checked yet. Steps, costs and how to stop it: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Exercises

22 cards in six families. Each card is one block of YAML in `catalog/`.

| Family | Cards | Camera | Status |
|---|---|---|---|
| Squat | standard, to a chair, wide, split | side | Standard squat tested with a real person, laptop and phone |
| Push-up | wall, incline, kneeling, standard, narrow | side (narrow: oblique) | Used in real sets; no labelled accuracy numbers |
| Plank | standard, kneeling, long lever | side | Standard plank tested; the other two only with synthetic data |
| Jumping jack | standard, step, cross | front | Standard and step jacks tested; cross jack without recorded results |
| Side plank *(beta)* | one | front | Not verified, never put into automatic plans |
| Burpee *(beta)* | standard, no jump, with push-up | side | Not verified, never put into automatic plans |
| Leg raise *(beta)* | double, single, bent knee | side | Real tests were poor: the far leg is hidden. Never put into automatic plans |

## How it works

```
camera / phone / recording / synthetic person
   └─ 33 body points (MediaPipe Pose, CPU)            the phone runs this step itself
       └─ smoothing · viewing angle · named features (knee angle, body line, shoulder lift …)
           └─ setup check → prescription → counting (state machine) → safety detectors
               ├─ voice (pre-built WAV files)
               ├─ live page, phone, rooms
               └─ recording → review, history, evaluation
```

| Problem | Choice | Why |
|---|---|---|
| Body points in real time on a laptop CPU, including feet | MediaPipe Pose Landmarker (33 points) | The common 17-point models have no feet; heavier models want a GPU |
| Does this rep count? | A state machine with separate enter and exit angles, minimum times and a posture check | Deterministic, testable, and a recording replays to the same result |
| One camera distorts angles | A *view contract* lists which measurement can be trusted from which direction | If it cannot be seen, the coach stays silent instead of guessing |
| Trembling points against fast warnings | One Euro filter with two branches | One is smooth for counting, one is fast for safety |
| A straight body can also be lying down | Planks also need the shoulder clearly above the elbow | Found in a real test on 2026-12-26: 31.3 s were counted while lying; now 0 s |
| A slow phone network | Every frame carries the phone's capture time | Delay does not change the tempo or the count |
| AI makes things up | The model never sets reps, never counts, and must answer in a fixed schema. A guess in the chat is confirmed with the user first | Every AI feature has a rule-based fallback |
| A public tunnel into a private laptop | One allow-list in `web/access.py`; everything else is 403 | A new page without an entry fails a test |

A ten-minute walk through the code: [docs/ARCHITECTURE_TOUR.md](docs/ARCHITECTURE_TOUR.md).

## What has been verified

Synthetic tests prove the logic. Only real recordings say something about accuracy, so the two are kept apart here.

| With a real person | Result |
|---|---|
| Jumping jacks done correctly (standard 5, step 10) | 15 of 15 counted |
| Jumping jacks done wrong on purpose (2 sets) | No false valid rep |
| Standard squat, one long set | 30 valid; the one extra attempt was walking back to the laptop |
| Standard plank, 7 recordings replayed | Lying down: 31.3 s → 0 s. The others lost at most 0.96 s, none of it a proper plank (getting ready or shifting position) |
| iPhone as camera, Wi-Fi and mobile data | Counts correctly and reconnects |
| Two players at once, laptop and iPhone | A complete match worked |

**What these numbers do not say:** they come from a few sets, mainly by one person in one room. The push-up and safety-cue accuracy targets in [docs/mvp/MVP_REPORT.md](docs/mvp/MVP_REPORT.md) are still not filled in. Details (in Chinese): [E09](docs/v4/E09_1226實測結果與修正.md), [problem log](docs/v4/問題紀錄_coach.md).

## Configuration

`config/defaults.yaml` → `config/profiles/<name>.yaml` → `--set key=value`. Unknown keys are errors.

| Profile | Use |
|---|---|
| `demo` | All features that were tested with real people |
| `preview` | The same plus Google sign-in |
| `cloud` | Public server without a local administrator |
| `synthetic`, `replay` | Without a camera; run a recording again |
| `judge` | Skeleton-only preview, returns to the home page when idle |

```powershell
uv run python -m coach.web --set engine.fsm.squat.bottom_enter=85
```

Common changes, each with a proof command: [docs/CHANGE_DRILLS.md](docs/CHANGE_DRILLS.md). All switches: [docs/flags.md](docs/flags.md).

## Tests

```powershell
uv run python -m pytest -m "not camera and not model"
uv run python -m ruff check src tests tools
```

1,252 tests in 71 files pass on Linux (2026-12-26; 2 need hardware or files and are skipped). GitHub Actions runs them on Windows and Ubuntu for pushes to `main` and `v4` and for pull requests. They need no camera, model or Ollama. Three synthetic "golden" recordings must give exactly the same count after every change.

## Repository layout

```
catalog/      exercise cards            config/    all thresholds, feature switches, profiles
knowledge/    muscles, voice cues, view contract, chat vocabulary
i18n/         interface text in both languages
src/coach/
  source/ perception/ filtering/ geometry/ features/    from frame to numbers
  engine/       counting, setup check, prescription, safety detectors, standards, XP
  app/          pipeline, one set, engine thread, chat rules, match rules
  web/          FastAPI pages, plans, rooms, phone, sign-in, cloud
  recording/ eval/ sim/ audio/ build/ kb/
tools/        tunnel, deployment, evaluation and diagnosis scripts
tests/        automated tests           docs/      see docs/README.md
```

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Errno 10048`, or changes do not appear | An old server still uses port 8765. Close it; the page you see is the old program |
| `WinError 4551` | Smart App Control blocked a file in a new `.venv`. Do not switch it off. Use an environment that already works, or run `bootstrap.ps1`; always start with `uv run python -m …` |
| `ModelMissingError` | `uv run python tools/fetch_models.py --variant full`, or correct `COACH_MODELS_DIR` |
| Only beeps, no voice | Build the voice files again (see [Quick start](#quick-start)) |
| No QR code on the home page | Start the server first, then the tunnel |
| Phone shows *Forbidden* | Scan the QR code. The bare tunnel address is closed on purpose |
| Google: `origin_mismatch` | Add the exact address to the OAuth client; see [DEPLOYMENT.md](docs/DEPLOYMENT.md#problems) |
| Every rep is a half rep | Stand more side-on and keep the whole body in view |

## Known limitations

- The direction is checked only before counting starts. Turning afterwards makes the count less reliable.
- Knees caving in during squats cannot be judged from the side, so that cue stays silent in side-on squats.
- Up to four players are allowed at once; only two were tested with real people.
- With a phone camera there is a skeleton but no picture, so the review has no video either.
- Cues in the cloud version travel over the network and may be late.
- This is a course project, not a medical device. Stop if you feel unwell.

**Next:** cloud rooms owned by an account instead of a laptop, labelled recordings of more people, and a better camera angle for leg raises.

## Documentation

The technical report (Traditional Chinese): [proposal](docs/report/01_提案說明書.md), [methods](docs/report/02_方法說明書.md), [versions compared](docs/report/03_版本差異_本機_Tunnel_Google.md), [theory and methodology](docs/report/04_技術方法論_十大重點.md), [perception](docs/report/05_感知與量測.md), [reliability and security](docs/report/06_可靠性_安全與隱私.md), [architecture](docs/report/07_軟體架構與可重現性.md).

[docs/README.md](docs/README.md) lists every document. Start with the [architecture tour](docs/ARCHITECTURE_TOUR.md), the [change drills](docs/CHANGE_DRILLS.md), [deployment](docs/DEPLOYMENT.md) and the [changelog](CHANGELOG.md).

## Privacy and licences

- On the laptop, recordings stay in `COACH_DATA_DIR` and are never committed. The repository contains no recordings of people.
- With a phone camera or in the cloud, only body points, counts and training records are sent. Google sign-in stores the account's fixed number and display name, not the email address or picture.
- Course final project, all rights reserved by the authors.
- Third-party: MediaPipe and OpenCV (Apache-2.0), FastAPI, pydantic and Jinja2 (MIT / BSD), NumPy and SciPy (BSD), sounddevice (MIT), google-auth and requests (Apache-2.0). Voice files are built with edge-tts, an unofficial client for a Microsoft service, which would have to be replaced for commercial use.
