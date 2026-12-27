# Build the Windows folder (dist\quadrafiles\) with PyInstaller.
# Usage: powershell -File packaging\windows\build.ps1 [-Version 1.0.1]
# Needs: a Python with quadrafiles installed (pip install .) and pyinstaller.
param([string]$Version = "")
$ErrorActionPreference = "Stop"
$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $root
if (-not $Version) { $Version = (python -c "import quadrafiles; print(quadrafiles.__version__)").Trim() }
$backend = (python -c "import quadrafiles.cli as c; print(c._NATIVE_BACKEND)").Trim()
if ($backend -ne "win") { throw "quadraui has no Windows native backend here (got '$backend')" }
$env:QUADRAFILES_VERSION = $Version
python -m PyInstaller --noconfirm --clean packaging\windows\quadrafiles.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }
Set-Content -Path build\VERSION.txt -Value $Version
Write-Host "Built dist\quadrafiles\ ($Version)"
