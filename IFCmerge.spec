# -*- mode: python ; coding: utf-8 -*-
# IFCmerge — PyInstaller spec (compatible with PyInstaller 5.x and 6.x)

a = Analysis(
    ['ifc_merger_app.py'],
    pathex=[],
    binaries=[],
    datas=[('icon.ico', '.')],
    hiddenimports=[
        'tkinter',
        'tkinter.ttk',
        'tkinter.filedialog',
        'tkinter.messagebox',
        'tkinter.scrolledtext',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'matplotlib', 'numpy', 'scipy', 'PIL', 'cv2',
        'pandas', 'sqlalchemy', 'pytest', 'IPython',
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='IFCmerge',
    debug=False,
    strip=False,
    upx=False,
    console=False,
    icon='icon.ico',
)
