# Single entry point for dev/CI tasks. Usage: ./tasks.ps1 <setup|lint|format|types|security|test-unit|test-int|check>
param([Parameter(Position=0)][string]$Task = "check")
$ErrorActionPreference = "Stop"
$env:UV_LINK_MODE = "copy"
# Native tools (uv, pip-audit) write progress to stderr; judge success by exit code only.
function Run($cmd) {
  Write-Host ">> $cmd" -ForegroundColor Cyan
  $prev = $ErrorActionPreference; $ErrorActionPreference = "Continue"
  Invoke-Expression "$cmd 2>&1" | ForEach-Object { "$_" }
  $code = $LASTEXITCODE; $ErrorActionPreference = $prev
  if ($code -ne 0) { throw "failed (exit $code): $cmd" }
}
switch ($Task) {
  "setup"     { Run "uv sync --locked"; Run "uv run pre-commit install --hook-type pre-push" }
  "lint"      {
    Run "uv run ruff check ."
    # Format is enforced on NEW files only (legacy baseline, ADR-003).
    $ErrorActionPreference = "Continue"
    $changed = @(git ls-files -o --exclude-standard -- '*.py' 2>$null)
    $ErrorActionPreference = "Stop"
    if ($changed.Count -gt 0) { Run ("uv run ruff format --check " + ($changed -join " ")) }
  }
  "format"    { Run "uv run ruff format ." }
  "types"     { Run "uv run mypy" }
  "security"  { Run "uv run bandit -c pyproject.toml -r app server.py -q -ll"; Run "uv run pip-audit --strict --skip-editable --ignore-vuln CVE-2026-137940" }
  "test-unit" { Run "uv run pytest tests/unit -m unit -n 0" }
  "test-int"  { Run "uv run pytest tests/integration -m integration -n 0" }
  "check"     { & $PSCommandPath lint; & $PSCommandPath types; & $PSCommandPath security; & $PSCommandPath test-unit }
  default     { throw "unknown task $Task" }
}
