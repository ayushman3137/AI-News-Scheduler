$ErrorActionPreference='Stop'
Push-Location $PSScriptRoot
try {
    $py = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    & $py -m pip check
    if ($LASTEXITCODE) {throw 'Dependency errors'}
    & $py scheduler.py doctor
    if ($LASTEXITCODE) {throw 'Health check failed'}
    & $py -m pytest -q
    if ($LASTEXITCODE) {throw 'Test failure'}
} finally {
    Pop-Location
}
