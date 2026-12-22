# Bodyweight Coach for Windows

This source package combines Fitness_Coach_Training (22 exercise cards) and the
later Stillness Update. It adds a desktop shell, icon, portable packaging and
an optional installer. The exercise and tracking algorithms are unchanged from
that merged source.

## Build once on Windows 10/11 (64-bit)

1. Extract this ZIP to a new folder. Keep the original project as a backup.
2. Make sure `uv` is installed. An internet connection is needed for this build
   to download Python 3.11, dependencies and the verified pose model files.
3. Optional: copy the existing project's `data/cache/audio` into this project's
   `data/cache/audio` if you already generated the voice clips. The archive does
   not contain them; without them the app uses the existing beep/text fallback.
4. Double-click `Build_Windows.bat`. It installs build dependencies in a separate
   `.venv-build` environment, verifies model checksums, packages the app, and
   runs a packaged HTTP startup check. It leaves the normal `.venv` untouched.
5. Open `dist/BodyweightCoach/BodyweightCoach.exe`. The desktop UI uses Microsoft
   Edge WebView2, normally already present on Windows 11. If missing, install the
   Evergreen WebView2 Runtime from https://developer.microsoft.com/microsoft-edge/webview2/.

## Distribute

- `release/BodyweightCoach_Portable.zip`: extract the entire folder and run
  `BodyweightCoach.exe`. Do not separate the executable from `_internal`.
- To produce `release/BodyweightCoach_Setup.exe`, install Inno Setup 6 from
  https://jrsoftware.org/isinfo.php and run `Build_Installer.bat`. If Inno Setup
  was installed before the first build, the first build makes the installer too.
- End users do not need Python, uv, or the internet for normal coaching once the
  app is built with its models and WebView2 is installed. The build is unsigned;
  Windows may show a publisher/SmartScreen warning. Follow your device policy.

The app displays the existing interface in its own window, uses a random
loopback-only local port, and stops the coaching engine and local server when
closed. Webcam tracking begins when you start calibration or an exercise, as
in the original app. The portable and installer editions use the same app data:
`%LOCALAPPDATA%/BodyweightCoach/data`. To retain your calibration, sessions and
voice cache, copy the original project's data contents there (do not overwrite
newer files). The installer leaves your data in place when uninstalled.

## Validation and known limits

Source HTTP startup smoke test passed on Linux, and 32 setup/asset regression
checks passed. Windows packaging, WebView2 rendering, physical camera and audio
were not tested here. For a build on GitHub, use the manual **Windows portable build** Actions workflow
(on a branch containing this workflow, after it is available in the repository).
It packages the portable ZIP and uploads it as a workflow artifact.

The models are downloaded and checksum-verified at build
time; the supplied ZIP is source, not a compiled Windows binary. Voice WAVs
are optional and must be supplied separately if spoken feedback is needed.
Startup failures are logged in `%LOCALAPPDATA%/BodyweightCoach/coach-startup-error.log`.
Runtime logs are stored beside the data directory in `coach.log`.
