# Bodyweight Coach V3

## Desktop installation

Use the separate Windows x64 download. Extract the installer ZIP, run BodyweightCoach_V3_Setup.exe and launch Bodyweight Coach V3 from the desktop or Start menu. Keep Microsoft Edge WebView2 Runtime installed. The installer contains Python, Coach dependencies and the full pose model. Optional AI downloads require internet and your selection inside Coach. Windows camera privacy settings must allow desktop apps.

The installer is unsigned. The app stores new workouts under %LOCALAPPDATA%\BodyweightCoach\data unless COACH_DATA_DIR is set. A previous browser build may have used another folder. Uninstall through Windows Installed apps. Uninstalling leaves workout data, Ollama and its models in place.

## Source launch for development


1. Extract the entire ZIP to a new folder.
2. Double-click `Launch_Coach_Auto.bat` beside `pyproject.toml`. Keep the console open while using Coach. Internet access is usually needed for first-time Python and package setup. The full MediaPipe pose model is downloaded and verified if missing from the source checkout.
3. Allow camera access. For a quick demo choose **Skip for now** in Local AI setup. Pick an exercise and follow the camera positioning prompts.
4. Press Ctrl+C in the console to stop Coach.

## Squat setup

In the app, start with your side toward the camera and keep your full body in view. Standard, chair and wide squats skip the front-facing stance measurement by default. Select **Check stance width first** only if you want the extra measurement. Then face the camera and turn sideways when prompted. The app cannot assess foot spacing from the side. Split squats keep the side-view split-length check.

## Boss Battle

Select **Take down Kiln** for squats, or open any variation and check **Boss Battle** before starting. Follow the normal camera instructions. You can play during a model download or with AI skipped. The download bar shows progress for the layers Ollama has reported so far.

Kiln has 60 to 140 HP depending on the exercise difficulty. Each valid rep or three cumulative seconds of effective plank time deals 10 damage plus 2 per consecutive hit, capped at 20. Rejected reps and hold breaks reset the combo. There is no countdown. Stop whenever you need a break. Victory freezes the score. End the set to view the results, select an installed model for a review, or choose Rematch.

## Optional local AI

The Local AI setup card opens on first launch if models are missing. Choose **Install Gemma 3 4B (recommended)** for the default model, **Install GPT-OSS 20B only**, **Install both models**, or **Skip for now**. After your consent, Coach automatically installs Ollama using Windows WinGet if needed, starts its loopback service, and downloads only missing selected models, showing progress on the home page. On other operating systems, install Ollama separately. If WinGet is missing or installation fails, use the official installer at https://ollama.com/download/windows and retry. The choice is saved in the Coach data directory; models use Ollama's own model storage. If you skipped setup, return to the card whenever you want. If a download is interrupted, retry; Ollama can reuse downloaded layers. The app does not bundle model weights or Ollama. Allow at least 30 GB of free disk space for both models and setup overhead; GPT-OSS 20B may exceed available RAM on a 16 GB PC. Regular coaching remains available without AI and while downloading. Only selected models are downloaded; neither is loaded for inference until requested. Installed models work offline. Later launches can restart the local service without downloading anything.

Complete a set, then choose **Gemma 3 4B** or **GPT-OSS 20B** on the summary screen. Normal summary data remains visible even without a model. A rule-based preview appears immediately, then the selected model writes a short analysis and next-set focus using measured evidence and vetted exercise cues. You can try the other model after the first finishes. If inference fails, the preview remains. A new workout/replay/calibration cannot start during inference; models are requested to unload after their response. No camera frames, raw video, or subject names are sent to Ollama.

## Weekly workout planner

Open **Workout planner** from the navigation, or **Plan my next workouts** on a set summary. Choose a goal, experience level, 2 or 3 training days, 15/20/30 minutes per session and optional equipment. A rule-based plan appears first. When enabled, the selected local model picks eligible catalog variations and explains the weekly plan; the app controls set targets and recovery days. If the model's output is incomplete, the entire plan is regenerated once. If local AI is missing, busy or the retry fails, the rule-based plan remains available.

Click an exercise in the plan to open its card and start a set manually. Use the optional prior-set checkbox to consider accepted/attempted reps from the selected completed camera set; replay and synthetic results are excluded. No camera frames or names are sent to Ollama. Download a plain-text plan for later use. Plans are suggestions, not medical assessments or automatic progression prescriptions.

Click **Workout insights** for recorded history, daily progress, per-rep feedback and ghost skeleton comparison. The reference is a previously accepted rep from the same subject/card/view, not an expert-certified ideal. Use distinct subject IDs for different people. Plank history is supported, but ghost comparison is for rep-based exercises only. AI commentary is prompted to stay within measured evidence and vetted cues, with rule-based advice as a fallback. AI wording is not a clinical or definitive form assessment.


To test an installed model with sample data, run `uv run python tools/check_model.py gemma3:4b` or `uv run python tools/check_model.py gpt-oss:20b` in this folder.

## Included changes

This source distribution combines GitHub V2 f017eb5, the privacy clarification from main 6e7bf30, and the integrated Coach V3 upgrade. V2 already includes v1, the extended exercise catalog, subject lock, stillness fixes and Windows build scripts. The V3 integration covers the earlier workout insights and AI patches. The model check utility supports both model choices. No patch installers are needed. Use the batch launcher for the updated source. An existing Windows EXE needs a rebuild to include these changes.
