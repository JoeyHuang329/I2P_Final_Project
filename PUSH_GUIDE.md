# Prepare the Coach update for GitHub

This is a source snapshot, not a Git history or a committed release. No branch,
commit, pull request or push has been created on GitHub.

## Intended destination

- Team repository: `JoeyHuang329/I2P_Final_Project`
- Base branch: `v1`
- Verified base commit (2026-12-22): `36082442d084901c1d0ccc259c4609d40834040a`
- Suggested feature branch: `amar/training-desktop`
- Suggested commit: `feat: expand bodyweight training, stabilize tracking and add Windows desktop build`

The GitHub connector confirmed that v1 was identical to the saved snapshot's
base commit. The repository is public; preserve the existing proprietary course
project attribution and ask your team before sharing personal data or release binaries.

## Stage locally on Windows

Extract the package into a new directory. Open PowerShell in the extracted
`Bodyweight_Coach_Release` folder, then run:

```powershell
$package = (Get-Location).Path
$repo = Join-Path (Split-Path $package -Parent) "Coach_Push_Review"
git clone --branch v1 https://github.com/JoeyHuang329/I2P_Final_Project.git "$repo"
if ($LASTEXITCODE -ne 0) { throw "Clone failed." }
Set-Location "$repo"
if ((git rev-parse HEAD) -ne "36082442d084901c1d0ccc259c4609d40834040a") {
    throw "Upstream changed; stop and reconcile before copying."
}
git switch -c amar/training-desktop
if ($LASTEXITCODE -ne 0) { throw "Feature branch creation failed." }
robocopy "$package" "$repo" /E /XD .git .venv .venv-build /XF *.zip
if ($LASTEXITCODE -ge 8) { throw "Copy failed." }
git status --short
git diff --stat
git add -A
git diff --cached --stat
git diff --cached --check
```

Robocopy is intentionally not run with /MIR: no upstream files are deleted. The
old diagnostic directory is omitted from this package; if it is already
tracked in the original repository, it is unaffected by copying. Review the
diff (including binary assets and new files) before committing. If the base
check fails, do not blindly replace the team members' newer work.

## Test before commit

```powershell
uv sync --locked
uv run python -m pytest -m "not camera and not model"
uv run python -m ruff check src tests tools
uv run python -m coach.desktop --smoke-test
```

Try `Launch_Coach.bat`, open a synthetic exercise and then test the built-in
camera, short occlusions, stillness gate, and one complete movement for each
exercise family. Run `Build_Windows.bat` for the EXE; verify the portable app
can start with no source environment. See WINDOWS_APP.md.

## When you explicitly decide to publish

Only after reviewing and testing, run the following **separate** commands:

```powershell
git commit -m "feat: expand bodyweight training, stabilize tracking and add Windows desktop build"
git push -u origin amar/training-desktop
```

Open a pull request into v1 rather than pushing directly to main. Do not
force-push. The base repo's public visibility means any pushed source is public.
GitHub Actions CI is configured for this branch. The manual Windows portable
build workflow can be dispatched once GitHub recognizes it on the default
branch; the local build script works without Actions.
