# Hold-still setup update

For the separate Fitness_Coach_Training project (22 exercise cards), not the
original upstream repository. Stop the running coach before extracting this
small update directly into the existing project directory, next to
`pyproject.toml`. Allow replacement of the included files. Run
`uv run python -m coach.web --lang en` as usual. No dependency or model
changes are needed.

The hold-still check now measures short-window displacement of reliable
visible landmarks, rather than the difference between raw and smoothed
landmarks. It excludes hidden or unreliable far-side landmarks, compares
median positions in time slices, and tolerates normal small movements and
camera jitter. It still rejects sustained movement and requires the existing
one-second setup hold. A gap in frames does not count as holding still.

The default movement tolerance is 0.065 of torso length. The configuration
key `setup.max_jitter` is retained for compatibility, but its meaning is now
robust movement displacement rather than raw/filter residual RMS. Existing
user overrides may need retuning. All other setup gates and rep detectors
are unchanged.

The included tests cover simulated camera noise, missing far-side joints,
single-frame spikes, moving limbs, drift, and recovery after movement.
Real webcam calibration has not been validated on the user's computer.

Run `uv run python -m pytest tests/test_setup_check.py` to test locally.
