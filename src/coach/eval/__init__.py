"""MVP evaluation (v1 pack C): replay recordings with the current code and compare with ground truth.

    gt.py           ground_truth.csv schema / IO / template from recordings
    replay.py       replay one recording with its own card, K4 switch and calibration
    counting.py     counting accuracy (attempted / valid) + per-rep ROM figures
    prescription.py knob measurements vs. measured truth (protractor, tape)
    safety.py       per-rep fault detection (precision / recall) + warning latency
    report.py       docs/mvp/MVP_REPORT.md (English, ⟨TBD⟩ where real data is missing)

CLI: uv run python tools/eval.py --help
"""
