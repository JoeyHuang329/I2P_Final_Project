# Start here

Installation is in the [README](README.md#quick-start). This page is about daily use.

```powershell
cd D:\Projects\coach
uv run python -m coach.web --profile demo
```

Close any older coach window first. Otherwise the browser shows the **old** program. You can also double-click `Launch_Coach.bat`, which starts the basic coach without the newer features.

## Before you train

- Camera about 3 m away, at waist height. Light from the camera's side, no window behind you.
- Stand side-on, whole body in view. Jumping jacks: face the camera.
- Follow **Get ready like this** on the card, then hold still for a second until the checks are green.
- **Admin: skip checks** is on the live page for demonstrations. The result page mentions that they were skipped.

## Pages

| Page | What to do there |
|---|---|
| **Home** | Start today's workout, pick an exercise, or press *Tell the coach what you want to train* |
| **Workout planner** | Goal, level, days and minutes give a weekly plan. On a rest day you can still press *Train now anyway* |
| **Live** | Count, reason for a rejected rep, target. After the target you may continue; stopping ends the set |
| **Result** | Valid and tried reps, XP, the new personal standard (can be put back), *Review this set* |
| **Workout insights** | History and progress. *Analyze* opens the details of one set |
| **Multiplayer** | Rooms: boss battle, time trial, endurance |
| **Player menu**, top right | Add or change the player; every player has separate records |

## Boss battle

Tick **Boss Battle** on a card and choose the starting level. Every valid rep, or three seconds of a good plank, does damage. Hits in a row do more; a rejected rep ends the combo. When a boss falls, the next one is one level higher.

## Phone and second player

```powershell
pwsh tools/tunnel.ps1        # second window, after the server has started
```

Scan the QR code on the home page to use the phone as the camera, or the one **in the room** to join a match. Turn the phone sideways and keep the page open. Restart the tunnel whenever you restart the server.

## Optional local AI

The home page can install Ollama and **Gemma 3 4B** (recommended) or **GPT-OSS 20B (beta)**, which needs far more memory. It comments on finished sets and helps to choose exercises. It never counts, never sets reps, and receives no pictures or names. Without it, rule-based texts are shown.

## Beta

Exercises and options marked **beta** have not been verified with real people. They can be tried but are not put into automatic plans. The mat and chair options work, but the exercises that use them were hardly tested.

## Your data

Everything is in `COACH_DATA_DIR` (without it: `data` in the project folder): recordings in `sessions`, and the plan, standard and XP of every player in `players`. To start a demonstration with fresh levels, rename the `players` folder while the server is stopped; the recordings stay.
