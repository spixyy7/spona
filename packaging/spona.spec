# PyInstaller recipe for Spona.exe. Run by packaging/build.py.
import re
from PyInstaller.utils.hooks import collect_submodules
import sys
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
VERSION = re.search(r'"([\d.]+)"', (ROOT / "spona" / "__init__.py").read_text(encoding="utf-8")).group(1)
NUMBERS = tuple((list(map(int, VERSION.split("."))) + [0, 0, 0])[:4])

# Qt parts Spona never uses: 3D, QML, PDF and SVG drawing, other platforms, other TLS libraries, translations.
UNUSED = re.compile(
    r"opengl32sw|Qt6(Quick|Qml|Pdf|Svg|VirtualKeyboard|OpenGL)|[/\\](qpdf|qsvg\w*|qtuiotouchplugin|qtvirtualkeyboardplugin"
    r"|qminimal|qoffscreen|qdirect2d|qopensslbackend|qicns|qtga|qwbmp|qtiff)\.dll$|[/\\]translations[/\\]",
    re.IGNORECASE,
)

analysis = Analysis(
    [str(ROOT / "Spona.pyw")],
    pathex=[str(ROOT)],
    hiddenimports=collect_submodules("zeroconf"),
    datas=[
        (str(ROOT / "spona" / "clip_helper.dex"), "spona"),
        (str(ROOT / "build" / "tools" / "ios.exe"), "spona"),
        (str(ROOT / "LICENSE"), "licenses"),
        (str(ROOT / "packaging" / "licenses"), "licenses"),
        (str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/python"),
    ],
    excludes=["tkinter", "unittest", "pydoc", "lib2to3", "sqlite3"],
)
analysis.binaries = [entry for entry in analysis.binaries if not UNUSED.search(entry[0])]
analysis.datas = [entry for entry in analysis.datas if not UNUSED.search(entry[0])]

version = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo(
            [
                StringTable(
                    "040904B0",
                    [
                        StringStruct("CompanyName", "spixyy7"),
                        StringStruct("FileDescription", "Spona"),
                        StringStruct("FileVersion", VERSION),
                        StringStruct("InternalName", "Spona"),
                        StringStruct("LegalCopyright", "MIT License"),
                        StringStruct("OriginalFilename", "Spona.exe"),
                        StringStruct("ProductName", "Spona"),
                        StringStruct("ProductVersion", VERSION),
                    ],
                )
            ]
        ),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name="Spona",
    icon=str(ROOT / "assets" / "spona.ico"),
    version=version,
    console=False,
    upx=False,
)
COLLECT(exe, analysis.binaries, analysis.datas, name="Spona", upx=False)
