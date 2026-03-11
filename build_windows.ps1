# IFCmerge Windows Build Script
# Run this on your Windows machine to produce IFCmerge_Setup_v2.0.exe
#
# Prerequisites (auto-installed by this script if missing):
#   - Python 3.9+ (must be installed manually from python.org)
#   - pip packages: pyinstaller, pillow
#   - Inno Setup 6 (auto-downloaded if not found)

param(
    [switch]$SkipInno,
    [switch]$Portable
)

$ErrorActionPreference = "Stop"
$AppName    = "IFCmerge"
$AppVersion = "2.0"

Write-Host ""
Write-Host "================================================" -ForegroundColor Cyan
Write-Host "  $AppName v$AppVersion — Windows Build Script" -ForegroundColor Cyan
Write-Host "================================================" -ForegroundColor Cyan
Write-Host ""

# ── Check Python ──────────────────────────────────────────
Write-Host "[1/5] Checking Python..." -ForegroundColor Yellow
try {
    $pyver = python --version 2>&1
    Write-Host "      Found: $pyver" -ForegroundColor Green
} catch {
    Write-Host "ERROR: Python not found. Install from https://python.org (tick 'Add to PATH')" -ForegroundColor Red
    exit 1
}

# ── Install pip dependencies ──────────────────────────────
Write-Host "[2/5] Installing pip dependencies..." -ForegroundColor Yellow
python -m pip install --upgrade pip --quiet
python -m pip install pyinstaller pillow --quiet
Write-Host "      PyInstaller + Pillow installed" -ForegroundColor Green

# ── Generate icon ─────────────────────────────────────────
Write-Host "[3/5] Generating app icon..." -ForegroundColor Yellow
python generate_icon.py
Write-Host "      Icon ready" -ForegroundColor Green

# ── Run PyInstaller ───────────────────────────────────────
Write-Host "[4/5] Building EXE with PyInstaller..." -ForegroundColor Yellow
Write-Host "      This may take 1-3 minutes..." -ForegroundColor Gray

if (Test-Path "dist") { Remove-Item "dist" -Recurse -Force }
if (Test-Path "build") { Remove-Item "build" -Recurse -Force }

pyinstaller IFCmerge.spec --noconfirm --clean

if (-not (Test-Path "dist\IFCmerge.exe")) {
    Write-Host "ERROR: PyInstaller failed — dist\IFCmerge.exe not found" -ForegroundColor Red
    exit 1
}

$exeSize = (Get-Item "dist\IFCmerge.exe").Length / 1MB
Write-Host "      EXE built: dist\IFCmerge.exe ($([math]::Round($exeSize,1)) MB)" -ForegroundColor Green

# ── Portable ZIP (optional) ───────────────────────────────
if ($Portable) {
    Write-Host "      Creating portable ZIP..." -ForegroundColor Gray
    Compress-Archive -Path "dist\IFCmerge.exe","README.md" `
                     -DestinationPath "installer_output\IFCmerge_v${AppVersion}_Portable.zip" -Force
    Write-Host "      Portable ZIP ready" -ForegroundColor Green
}

# ── Inno Setup installer ──────────────────────────────────
if (-not $SkipInno) {
    Write-Host "[5/5] Building installer with Inno Setup..." -ForegroundColor Yellow

    # Look for Inno Setup
    $inno = $null
    $innoPaths = @(
        "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
        "C:\Program Files\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    )
    foreach ($p in $innoPaths) {
        if (Test-Path $p) { $inno = $p; break }
    }

    if (-not $inno) {
        Write-Host ""
        Write-Host "  Inno Setup not found. To create the installer:" -ForegroundColor Yellow
        Write-Host "  1. Download from: https://jrsoftware.org/isdl.php" -ForegroundColor White
        Write-Host "  2. Install it" -ForegroundColor White
        Write-Host "  3. Re-run this script" -ForegroundColor White
        Write-Host ""
        Write-Host "  Or run ISCC manually:" -ForegroundColor Gray
        Write-Host "  `"C:\Program Files (x86)\Inno Setup 6\ISCC.exe`" installer\IFCmerge_Setup.iss" -ForegroundColor Gray
        Write-Host ""
        Write-Host "  The standalone EXE is ready at: dist\IFCmerge.exe" -ForegroundColor Green
    } else {
        New-Item -ItemType Directory -Force -Path "installer_output" | Out-Null
        & $inno "installer\IFCmerge_Setup.iss"

        $setupExe = "installer_output\IFCmerge_Setup_v${AppVersion}.exe"
        if (Test-Path $setupExe) {
            $setupSize = (Get-Item $setupExe).Length / 1MB
            Write-Host "      Installer ready: $setupExe ($([math]::Round($setupSize,1)) MB)" -ForegroundColor Green
        }
    }
} else {
    Write-Host "[5/5] Skipping Inno Setup (use -SkipInno flag overridden)" -ForegroundColor Gray
}

# ── Done ─────────────────────────────────────────────────
Write-Host ""
Write-Host "================================================" -ForegroundColor Cyan
Write-Host "  Build Complete!" -ForegroundColor Green
Write-Host "================================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  Standalone EXE  :  dist\IFCmerge.exe" -ForegroundColor White
Write-Host "  Installer       :  installer_output\IFCmerge_Setup_v${AppVersion}.exe" -ForegroundColor White
Write-Host ""
Write-Host "  The installer adds:" -ForegroundColor Gray
Write-Host "    - Start Menu shortcut" -ForegroundColor Gray
Write-Host "    - Optional desktop shortcut" -ForegroundColor Gray
Write-Host "    - .ifc file association" -ForegroundColor Gray
Write-Host "    - Add/Remove Programs entry" -ForegroundColor Gray
Write-Host ""
