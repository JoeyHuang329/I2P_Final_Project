# Camera tracking update (local v1 extension)

This is a source-file update for the earlier Fitness_Coach_Expanded project.
It does not change the GitHub repository, exercise catalog or dependencies.

## Install on Windows

1. Stop the running coach (Ctrl+C in the terminal).
2. Extract the update ZIP directly into your existing Fitness_Coach_Expanded
   folder, next to pyproject.toml. Allow replacement of the included files.
3. Run `uv run python -m coach.web --lang en` from that folder.
   If you already have the project environment and full model, no reinstall
   or model download is needed.

## What changed

- Two-person detection is enabled by default. Start standing alone for a few
  frames to establish the target; then ordinary background traffic is allowed.
- Position, motion, torso scale and a small, transient clothing-colour
  descriptor maintain continuity even if detection order changes.
- Visible nearby passersby, including incomplete secondary detections, are
  ignored when the original target remains confidently matched. Setup and
  prescription checks also accept a confidently locked target with others present.
- A momentary genuine obstruction does not end the set. Short tracking gaps
  retain the rep state; long unavailable/ambiguous observations reject the
  unfinished rep or interrupt plank timing. Completed reps are preserved.
- Transient pose-inference exceptions become missing-frame observations rather
  than ending the session. Bilingual tracking hints identify real loss.
- Recording/replay preserves lock status and reads earlier recordings too.

## Validation and limits

Run `uv run python -m pytest tests/test_subject_lock.py` for the 14 targeted
tests, including simulated moving passersby, close crossing, result reordering,
brief and longer occlusion, recovery after an inference error, preserving
counts, hold timing and replay. These tests use synthetic or mocked pose
landmarks, not real webcam footage.

No ordinary 2D webcam can recover an entirely hidden body reliably or guarantee
identity if two similar-looking people overlap. Return to the original position
if tracking is lost, or restart the set if necessary. The additional pose can
cost CPU time when another person is visible. The existing latest-frame capture
policy is retained to avoid building a queue of stale frames.
