# IFCmerge — Windows Installer Build Guide

## What you'll get

After building, you'll have **two options**:

| Output | Description |
|---|---|
| `dist\IFCmerge.exe` | **Standalone EXE** — single file, no install needed, runs anywhere |
| `installer_output\IFCmerge_Setup_v2.0.exe` | **Full installer** — Start Menu, desktop icon, .ifc association, uninstaller |

---

## Requirements (one-time setup)

### 1. Python 3.9+
- Download: https://python.org/downloads
- ⚠️ During install, **tick "Add Python to PATH"**
- Verify: open Command Prompt, type `python --version`

### 2. Inno Setup 6 (for the installer — optional)
- Download: https://jrsoftware.org/isdl.php
- Just install with defaults
- If you skip this, you'll still get the standalone `.exe`

---

## Build Steps

### Option A — Double-click (easiest)
1. Unzip this folder
2. Double-click **`BUILD.bat`**
3. Wait ~2–3 minutes
4. Find outputs in `dist\` and `installer_output\`

### Option B — PowerShell
```powershell
# Open PowerShell in this folder, then:
.\build_windows.ps1

# For a portable ZIP as well:
.\build_windows.ps1 -Portable

# If you don't have Inno Setup yet:
.\build_windows.ps1 -SkipInno
```

---

## What the build script does automatically

```
BUILD.bat / build_windows.ps1
    │
    ├─ [1] Checks Python is installed
    ├─ [2] pip install pyinstaller pillow
    ├─ [3] python generate_icon.py  →  assets/icon.ico
    ├─ [4] pyinstaller IFCmerge.spec
    │         └─ bundles Python + tkinter + app into single EXE
    │            no Python install needed on end-user machines
    └─ [5] ISCC.exe installer/IFCmerge_Setup.iss
              └─ wraps EXE into a proper Windows installer
```

---

## Folder Structure

```
ifcmerge_installer/
├── BUILD.bat                    ← Double-click to build
├── build_windows.ps1            ← PowerShell build script
├── IFCmerge.spec                ← PyInstaller configuration
├── version_info.txt             ← Windows EXE metadata
├── LICENSE.txt                  ← Required by installer
├── README_WINDOWS.md            ← This file
├── generate_icon.py             ← Creates assets/icon.ico
│
├── src/
│   └── ifc_merger_app.py        ← Main application source
│
├── assets/
│   └── icon.ico                 ← App icon (auto-generated)
│
└── installer/
    └── IFCmerge_Setup.iss       ← Inno Setup script
```

---

## What the installer provides

When end users run `IFCmerge_Setup_v2.0.exe`:

- ✅ Installs to `C:\Program Files\IFCmerge\` (or user folder — no admin needed)
- ✅ Start Menu shortcut
- ✅ Optional desktop shortcut
- ✅ Registers `.ifc` file association (double-click .ifc to open)
- ✅ Appears in Add/Remove Programs for clean uninstall
- ✅ Works on Windows 10 and Windows 11 (64-bit)
- ✅ No Python required on end-user machines

---

## Troubleshooting

**`python` not recognized:**
Reinstall Python and tick "Add to PATH", or use `py` instead of `python`.

**PyInstaller antivirus warning:**
Some antivirus flags PyInstaller EXEs. This is a false positive common with all
PyInstaller apps. Add an exception, or submit to VirusTotal to verify.

**`dist\IFCmerge.exe` crashes on launch:**
Run from Command Prompt to see the error:
```
dist\IFCmerge.exe
```

**Build takes too long (>10 min):**
UPX compression is enabled. Disable it by editing `IFCmerge.spec`:
change `upx=True` to `upx=False` — faster build, slightly larger EXE.
