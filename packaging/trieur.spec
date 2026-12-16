# PyInstaller spec: one-folder, windowed build with the bundled ExifTool.
# Build:  pyinstaller packaging/trieur.spec --noconfirm
from pathlib import Path

ROOT = Path(SPECPATH).parent  # noqa: F821 - provided by PyInstaller
EXIFTOOL = ROOT / "resources" / "exiftool"

datas = [(str(EXIFTOOL), "exiftool"), (str(ROOT / "LICENSE"), "."),
         (str(ROOT / "THIRD_PARTY_LICENSES.md"), ".")]

a = Analysis(  # noqa: F821
    [str(ROOT / "src" / "trieur" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    datas=datas,
    hiddenimports=["tzdata", "zoneinfo"],
    excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtWebEngineCore", "PySide6.QtQml",
              "PySide6.QtQuick", "PySide6.Qt3DCore", "PySide6.QtMultimedia", "PySide6.QtSql",
              "PySide6.QtTest", "PIL", "numpy", "pytest", "hypothesis"],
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
