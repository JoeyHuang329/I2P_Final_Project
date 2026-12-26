"""Run in the build folder containing win/runtime and win/BodyweightCoach.exe."""
from pathlib import Path
import shutil
root = Path(__file__).resolve().parents[1]
stage = Path("win")
assert (stage/"BodyweightCoach.exe").is_file()
assert (stage/"runtime/pythonw.exe").is_file()
for sub in ("src/coach","assets","config","knowledge","catalog","i18n","models"):
    shutil.copytree(root/sub,stage/sub,dirs_exist_ok=True,ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.tmp"))
(stage/'packaging').mkdir(exist_ok=True)
for file in ("desktop_entry.py","coach.ico"):
    shutil.copy2(root/'packaging'/file,stage/'packaging'/file)
for path in stage.rglob('__pycache__'):
    shutil.rmtree(path)
with open("remove-files.nsh","w",encoding="utf-8-sig") as out:
    for path in sorted(stage.rglob('*'),reverse=True):
        cmd="RMDir" if path.is_dir() else "Delete"
        relative=str(path.relative_to(stage)).replace("/","\\").replace("$","$$")
        print(f'{cmd} "$INSTDIR\\{relative}"',file=out)
