from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

from . import __version__

REPOSITORY = "spixyy7/spona"
FEED = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download/"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
TEST_FEED_VARIABLE = "SPONA_UPDATE_FEED"
TEST_FEED = re.compile(r"^http://127\.0\.0\.1:\d+/")
INSTALLER_NAME = re.compile(r"^Spona-Setup-\d+(?:\.\d+)*\.exe$")
SHA256 = re.compile(r"^sha256:([0-9a-f]{64})$")
FOLDER = Path(tempfile.gettempdir()) / "Spona" / "update"
MAX_INSTALLER = 400 * 1024 * 1024
FIRST_CHECK_MS = 4_000
CHECK_EVERY_MS = 6 * 60 * 60 * 1000
INSTALLED = bool(getattr(sys, "frozen", False))
UNREACHABLE = "GitHub can't be reached. Check your internet connection."


@dataclass(frozen=True)
class Release:
    version: str
    notes: str
    page: str
    name: str = ""
    url: str = ""
    size: int = 0
    sha256: str = ""

    @property
    def installable(self) -> bool:
        return bool(self.url and self.sha256)


def version_key(text: str) -> tuple[int, ...] | None:
    match = re.match(r"^v?(\d+(?:\.\d+){0,3})$", str(text).strip())
    if match is None:
        return None
    numbers = [int(part) for part in match.group(1).split(".")]
    return tuple(numbers + [0] * (4 - len(numbers)))


def is_newer(candidate: str, current: str) -> bool:
    new, old = version_key(candidate), version_key(current)
    return new is not None and old is not None and new > old


def read_release(data: bytes, downloads: str = DOWNLOADS) -> Release | None:
    try:
        entry = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(entry, dict) or entry.get("draft") or entry.get("prerelease"):
        return None
    tag = str(entry.get("tag_name") or "")
    if version_key(tag) is None:
        return None
    notes = str(entry.get("body") or "").replace("\r\n", "\n").split("\n## Install")[0].strip()
    found = {"version": tag.lstrip("v"), "notes": notes, "page": RELEASES_PAGE}
    for asset in entry.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name, url, size = str(asset.get("name") or ""), str(asset.get("browser_download_url") or ""), asset.get("size")
        digest = SHA256.match(str(asset.get("digest") or ""))
        if not INSTALLER_NAME.match(name) or not url.startswith(downloads) or digest is None:
            continue
        if isinstance(size, int) and 0 < size <= MAX_INSTALLER:
            return Release(**found, name=name, url=url, size=size, sha256=digest.group(1))
    return Release(**found)


def windows_proxy() -> QNetworkProxy:
    direct = QNetworkProxy(QNetworkProxy.ProxyType.NoProxy)
    if sys.platform != "win32":
        return direct
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        ) as key:
            if not winreg.QueryValueEx(key, "ProxyEnable")[0]:
                return direct
            server = str(winreg.QueryValueEx(key, "ProxyServer")[0])
    except OSError:
        return direct
    if "=" in server:
        parts = dict(part.split("=", 1) for part in server.split(";") if "=" in part)
        server = parts.get("https") or parts.get("http") or ""
    host, _separator, port = server.split("://")[-1].strip("/ ").rpartition(":")
    if not host or not port.isdigit():
        return direct
    return QNetworkProxy(QNetworkProxy.ProxyType.HttpProxy, host, int(port))


def start_installer(path: Path) -> None:
    ctypes.windll.kernel32.SetDllDirectoryW(None)
    subprocess.Popen(
        [str(path), "/SILENT", "/SP-", "/NOCANCEL", "/NORESTART", "/UPDATED=1"],
        cwd=tempfile.gettempdir(),
        env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )


class Updater(QObject):
    changed = Signal()
    found = Signal()
    closing = Signal()

    def __init__(self, parent=None, current: str = __version__, installed: bool = INSTALLED, launch=start_installer):
        super().__init__(parent)
        test_feed = os.environ.get(TEST_FEED_VARIABLE, "")
        testing = bool(TEST_FEED.match(test_feed))
        self._feed = test_feed if testing else FEED
        self._testing = testing
        self._downloads = TEST_FEED.match(test_feed).group(0) if testing else DOWNLOADS
        self._launch = launch
        self._network = QNetworkAccessManager(self)
        self._network.setTransferTimeout(30_000)
        self._reply: QNetworkReply | None = None
        self._file = None
        self._hash = None
        self._received = 0
        self._shown = 0
        self._stopped = ""
        self._timer = QTimer(self)
        self._timer.setInterval(CHECK_EVERY_MS)
        self._timer.timeout.connect(self.check)
        self._first = QTimer(self)
        self._first.setSingleShot(True)
        self._first.setInterval(FIRST_CHECK_MS)
        self._first.timeout.connect(self.check)
        self.current = current
        self.installed = installed
        self.release: Release | None = None
        self.busy = ""
        self.error = ""
        self.checked = False

    @property
    def progress(self) -> int:
        size = self.release.size if self.release is not None else 0
        return min(100, self._received * 100 // size) if size else 0

    def text(self) -> str:
        if self.busy == "checking":
            return "Checking…"
        if self.busy == "downloading":
            return f"Downloading Spona {self.release.version}  ·  {self.progress} %"
        if self.busy == "starting":
            return "Spona closes now and opens again when it is updated."
        if self.error:
            return self.error
        if self.release is not None:
            return f"Spona {self.release.version} is out. You have {self.current}."
        if self.checked:
            return f"Spona {self.current} is the newest version."
        return f"You have Spona {self.current}."

    def kind(self) -> str:
        if self.error and not self.busy:
            return "error"
        return "ok" if self.release is not None and not self.busy else ""

    def set_automatic(self, enabled: bool) -> None:
        for timer in (self._first, self._timer):
            timer.start() if enabled else timer.stop()

    def check(self) -> None:
        if self.busy:
            return
        self._clean()
        self._begin("checking")
        request = QNetworkRequest(QUrl(self._feed))
        request.setRawHeader(b"Accept", b"application/vnd.github+json")
        self._get(request, self._on_checked)

    def install(self) -> None:
        if self.busy or self.release is None or not self.installed or not self.release.installable:
            return
        self._begin("downloading")
        self._received = self._shown = 0
        self._stopped = ""
        self._hash = hashlib.sha256()
        try:
            FOLDER.mkdir(parents=True, exist_ok=True)
            self._file = open(FOLDER / (self.release.name + ".part"), "wb")
        except OSError as error:
            self._fail(f"The update can't be saved: {error.strerror or error}")
            return
        self._get(QNetworkRequest(QUrl(self.release.url)), self._on_downloaded)
        self._reply.readyRead.connect(self._on_data)

    def cancel(self) -> None:
        if self.busy == "downloading":
            self._stop("cancelled")

    def _stop(self, reason: str) -> None:
        if self._reply is not None and not self._stopped:
            self._stopped = reason
            self._reply.abort()

    def _get(self, request: QNetworkRequest, finished) -> None:
        self._network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy) if self._testing else windows_proxy())
        request.setRawHeader(b"User-Agent", f"Spona/{self.current}".encode("ascii", "replace"))
        self._reply = self._network.get(request)
        self._reply.finished.connect(finished)

    def _begin(self, busy: str) -> None:
        self.busy = busy
        self.error = ""
        self.changed.emit()

    def _fail(self, text: str) -> None:
        self._close_file()
        self.busy = ""
        self.error = text
        self.changed.emit()

    def _take_reply(self) -> QNetworkReply:
        reply, self._reply = self._reply, None
        reply.deleteLater()
        return reply

    def _on_checked(self) -> None:
        reply = self._take_reply()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if reply.error() != QNetworkReply.NetworkError.NoError:
            busy = status in (403, 429)
            self._fail("GitHub answers too many questions from here. Try again in an hour." if busy else UNREACHABLE)
            return
        release = read_release(reply.readAll().data(), self._downloads)
        if release is None:
            self._fail("GitHub sent an answer Spona doesn't understand.")
            return
        known = self.release.version if self.release is not None else ""
        self.release = release if is_newer(release.version, self.current) else None
        self.checked = True
        self.busy = ""
        self.changed.emit()
        if self.release is not None and self.release.version != known:
            self.found.emit()

    def _on_data(self) -> None:
        if self._file is None or self._reply is None or self._stopped:
            return
        data = self._reply.readAll().data()
        self._received += len(data)
        if self._received > self.release.size:
            self._stop("The download is not the file it should be, so it was not installed.")
            return
        self._hash.update(data)
        try:
            self._file.write(data)
        except OSError as error:
            self._stop(f"The update can't be saved: {error.strerror or error}")
            return
        if self.progress != self._shown:
            self._shown = self.progress
            self.changed.emit()

    def _on_downloaded(self) -> None:
        self._on_data()
        reply = self._take_reply()
        self._close_file()
        if self._stopped:
            self._clean()
            self._fail("" if self._stopped == "cancelled" else self._stopped)
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._fail("The download stopped. Try again.")
            return
        if self._received != self.release.size or self._hash.hexdigest() != self.release.sha256:
            self._clean()
            self._fail("The download came in damaged, so it was not installed. Try again.")
            return
        installer = FOLDER / self.release.name
        try:
            os.replace(FOLDER / (self.release.name + ".part"), installer)
            self._launch(installer)
        except OSError as error:
            self._fail(f"The installer can't be started: {error.strerror or error}")
            return
        self._begin("starting")
        self.closing.emit()

    def _close_file(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            file.close()

    @staticmethod
    def _clean() -> None:
        shutil.rmtree(FOLDER, ignore_errors=True)
