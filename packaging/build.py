"""Builds dist/Spona-Setup-<version>.exe, the installer for Windows.

    pip install -r packaging/requirements.txt
    python packaging/build.py

Needs Inno Setup 6 (winget install JRSoftware.InnoSetup).
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"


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


def main() -> int:
    version = re.search(r'"([\d.]+)"', (ROOT / "spona" / "__init__.py").read_text(encoding="utf-8")).group(1)
    compiler = find_compiler()
    if compiler is None:
        print("Inno Setup 6 is missing: winget install JRSoftware.InnoSetup")
        return 1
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
