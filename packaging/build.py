"""Builds dist/Spona-Setup-<version>.exe, the installer for Windows.

    pip install -r packaging/requirements.txt
    python packaging/build.py

Needs Inno Setup 6 (winget install JRSoftware.InnoSetup).
"""

import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
# go-ios takes the pictures of an iPhone's screen. Raise both lines together, from its release page.
GO_IOS = "https://github.com/danielpaulus/go-ios/releases/download/v1.3.2/go-ios-win.zip"
GO_IOS_SHA256 = "939c6bcaafed183a92afb9f79cc11b1f935fa6389bfc94d3902e3f52c4dff3fe"


def find_compiler() -> str | None:
    on_path = shutil.which("ISCC")
    if on_path:
        return on_path
    folders = (
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs"),
        os.environ.get("ProgramFiles(x86)", ""),
        os.environ.get("ProgramFiles", ""),
    )
    return next(
        (str(path) for path in (Path(folder) / "Inno Setup 6" / "ISCC.exe" for folder in folders) if path.is_file()), None
    )


def get_go_ios() -> Path:
    kept = BUILD / "downloads" / f"go-ios-{GO_IOS_SHA256[:12]}.zip"
    if not kept.is_file():
        kept.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(GO_IOS, timeout=120) as answer:
            kept.write_bytes(answer.read())
    data = kept.read_bytes()
    if hashlib.sha256(data).hexdigest() != GO_IOS_SHA256:
        kept.unlink()
        raise SystemExit("go-ios is not the file it should be, nothing was built")
    target = BUILD / "tools" / "ios.exe"
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        target.write_bytes(archive.read("ios.exe"))
    return target


def main() -> int:
    version = re.search(r'"([\d.]+)"', (ROOT / "spona" / "__init__.py").read_text(encoding="utf-8")).group(1)
    compiler = find_compiler()
    if compiler is None:
        print("Inno Setup 6 is missing: winget install JRSoftware.InnoSetup")
        return 1
    get_go_ios()
    shutil.rmtree(BUILD / "app", ignore_errors=True)
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", str(ROOT / "packaging" / "spona.spec"), "--noconfirm", "--clean",
            "--log-level", "WARN", "--distpath", str(BUILD / "app"), "--workpath", str(BUILD / "work"),
        ],
        check=True,
        cwd=ROOT,
    )
    subprocess.run([compiler, "/Q", f"/DAppVersion={version}", str(ROOT / "packaging" / "spona.iss")], check=True)
    installer = ROOT / "dist" / f"Spona-Setup-{version}.exe"
    files = [path for path in (BUILD / "app" / "Spona").rglob("*") if path.is_file()]
    print(f"{len(files)} files, {sum(path.stat().st_size for path in files) / 1e6:.0f} MB installed")
    print(f"{installer.name}, {installer.stat().st_size / 1e6:.1f} MB")
    print(f"SHA-256 {hashlib.sha256(installer.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
