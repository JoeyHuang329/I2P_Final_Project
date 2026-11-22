# MVP evidence pack in one go (v1 pack C). Run from the repo root in PowerShell 7:
#     pwsh tools/mvp_report.ps1                # tests + report
#     pwsh tools/mvp_report.ps1 -SkipTests     # report only (after you edited ground_truth.csv)
# Ground truth: docs/mvp/ground_truth.csv (tools/eval.py gt-template --since <date> adds blank rows)
# Output: docs/mvp/MVP_REPORT.md, docs/mvp/eval/*, build/junit.xml, docs/devlog/w3_latency/internal_<latest>.md
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
New-Item -ItemType Directory -Force build | Out-Null
if (-not $SkipTests) {
    uv run python -m pytest -q --junitxml build/junit.xml
    if ($LASTEXITCODE -ne 0) { Write-Warning "pytest reported failures; the report will show them" }
}
uv run python tools/eval.py report --junit build/junit.xml
uv run python tools/latency_report.py --latest
Write-Host "`n[mvp] open docs/mvp/MVP_REPORT.md; every ⟨TBD⟩ is a number that still needs a recording or a label"
