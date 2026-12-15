param(
    [ValidateSet('Offline', 'Connection', 'Live', 'Settlement', 'Nation')]
    [string]$Mode,
    [ValidateSet('Settlement', 'Nation')]
    [string]$Role
)

$ErrorActionPreference = 'Stop'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)"
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.12+ required.' }
    $options = @()
    if ($Mode) { $options += $Mode }
    if ($Role) { $options += '--role', $Role }
    python -m ml_brain.scripts.jev_smoke @options
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
