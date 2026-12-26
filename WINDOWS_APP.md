# Bodyweight Coach V3 for Windows x64

See START_HERE.md for installation. The desktop app uses a local loopback server on a free port and opens a private WebView2 window. The exercise engine runs independently of Ollama. The project has no pre-generated voice cache in this release. It falls back to alert sounds and visual feedback when voice clips are unavailable.

## Developer builds

The existing Windows build path uses Build_Windows.bat with uv, PyInstaller and optionally Inno Setup 6. This builds a separate portable folder and an optional installer. Git ignores pose model files. The build script downloads and verifies them on a fresh checkout. The existing checked-in V3 installer does not contain source-only hotfixes until rebuilt.

The distributed V3 installer instead uses a native x64 launcher and NSIS with a bundled Windows Python runtime. To reproduce that build in an empty staging workspace, keep the full source tree available and follow these steps.

1. Stage the Windows x64 standalone CPython 3.11.18 distribution under win/runtime with pythonw.exe, python.exe, interpreter DLLs, DLLs, Lib, tcl and license. Use uv export --locked --no-dev --no-emit-project to get runtime requirements. Install them plus pywebview 6.2.1 for Windows x64 into win/runtime/Lib/site-packages with uv pip install --target, --python-version 3.11.18 and --python-platform x86_64-pc-windows-msvc.
2. In the source packaging directory compile launcher.c and launcher.rc with Zig 0.13 targeting x86_64-windows-gnu, linking user32, gdi32 and comctl32. Place BodyweightCoach.exe in win and set the Windows GUI subsystem using objcopy --subsystem windows.
3. From the staging workspace run the source packaging/stage.py script to copy app resources and generate remove-files.nsh. Copy the source packaging/coach.ico into packaging/coach.ico under the staging workspace.
4. Run makensis -NOCD against the source packaging/v3.nsi with NSIS 3.11. The result is BodyweightCoach_V3_Setup.exe. Keep user data outside the staging directory.
5. On Windows, run BodyweightCoach.exe --smoke-test with a process wait and check exit code zero, then check window launch, workout, camera release, AI provisioning and uninstall. The smoke test alone does not open the camera or the desktop window.

Startup diagnostics are saved under %LOCALAPPDATA%\BodyweightCoach. If WebView2 is missing, install Microsoft's Evergreen Runtime from https://developer.microsoft.com/microsoft-edge/webview2/.
