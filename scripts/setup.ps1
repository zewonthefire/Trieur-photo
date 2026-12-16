# Prépare un environnement de développement Windows (Python 3.12 + uv requis).
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Installation de uv..."
    powershell -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
}

uv sync --extra dev --extra build
uv run python scripts/fetch_exiftool.py
Write-Host "Environnement prêt. Tests : uv run pytest   Lancer : uv run trieur-gui"
