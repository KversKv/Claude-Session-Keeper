# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

project_dir = Path(SPECPATH)

analysis = Analysis(
    [str(project_dir / "main.py")],
    pathex=[str(project_dir / "src")],
    binaries=[],
    datas=[
        (str(project_dir / "assets" / "cc-session-keeper.ico"), "assets"),
        (str(project_dir / "assets" / "cc-session-keeper.png"), "assets"),
        (str(project_dir / "assets" / "cc-session-keeper.svg"), "assets"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pandas", "paramiko"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="cc-session-keeper",
    icon=str(project_dir / "assets" / "cc-session-keeper.ico"),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

collection = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="cc-session-keeper",
)
