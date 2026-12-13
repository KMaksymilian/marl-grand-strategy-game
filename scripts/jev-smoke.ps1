param(
    [ValidateSet('Offline', 'Connection', 'Settlement', 'Nation')]
    [string]$Mode = 'Offline'
)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)"
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12+ required.' }
    python -m ml_brain.scripts.jev_smoke $Mode
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
