# PyInstaller spec: one-folder, windowed build with the bundled ExifTool.
# Build:  pyinstaller packaging/trieur.spec --noconfirm
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

ROOT = Path(SPECPATH).parent  # noqa: F821 - provided by PyInstaller
EXIFTOOL = ROOT / "resources" / "exiftool"

datas = [(str(EXIFTOOL), "exiftool"), (str(ROOT / "LICENSE"), "."),
         (str(ROOT / "THIRD_PARTY_LICENSES.md"), ".")]
# Google Photos module: Playwright's driver (Node, no browser: the installed Edge or
# Chrome is used) and the HEIF decoder.
datas += collect_data_files("playwright")
binaries = collect_dynamic_libs("pillow_heif")

a = Analysis(  # noqa: F821
    [str(ROOT / "src" / "trieur" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    binaries=binaries,
    hiddenimports=["tzdata", "zoneinfo", "pillow_heif", "playwright.sync_api"],
    excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtWebEngineCore", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtSql",
              "PySide6.QtTest", "pytest", "hypothesis", "PIL.ImageQt", "PIL.ImageTk"],
    noarchive=False,
)
pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="TrieurPhoto", console=False,
    icon=str(ROOT / "packaging" / "trieur.ico"), version=str(ROOT / "packaging" / "version.txt"),
    upx=False,
)
cli = EXE(  # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="trieur-cli", console=True,
    icon=str(ROOT / "packaging" / "trieur.ico"), upx=False,
)
coll = COLLECT(exe, cli, a.binaries, a.datas, name="TrieurPhoto", upx=False)  # noqa: F821
