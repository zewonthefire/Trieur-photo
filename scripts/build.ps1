# Reconstruit l'exécutable Windows et son archive .zip.
#   powershell -ExecutionPolicy Bypass -File scripts\build.ps1 [-SkipTests]
param([switch]$SkipTests)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

uv sync --extra dev --extra build
uv run python scripts/fetch_exiftool.py

if (-not $SkipTests) {
    uv run ruff check src tests
    uv run mypy
    uv run lint-imports
    uv run pytest
    if ($LASTEXITCODE -ne 0) { throw "Les tests ont échoué." }
}

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue
uv run pyinstaller packaging/trieur.spec --noconfirm
if ($LASTEXITCODE -ne 0) { throw "PyInstaller a échoué." }

& dist\TrieurPhoto\trieur-cli.exe --self-test
if ($LASTEXITCODE -ne 0) { throw "L'auto-test de l'exécutable a échoué." }

$version = (uv run python -c "import trieur; print(trieur.__version__)").Trim()
$zip = "dist\TrieurPhoto-$version-win64.zip"
Compress-Archive -Path dist\TrieurPhoto -DestinationPath $zip -Force
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
"$hash  $(Split-Path -Leaf $zip)" | Out-File -Encoding ascii "$zip.sha256"
Write-Host "Construit : $zip"
Write-Host "SHA-256  : $hash"
