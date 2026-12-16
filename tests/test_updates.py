"""python -m unittest discover tests"""

import hashlib
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QCoreApplication

from spona import updates

INSTALLER = os.urandom(700_000)


def release(version="9.1.0", **changes) -> dict:
    asset = {
        "name": f"Spona-Setup-{version}.exe",
        "size": len(INSTALLER),
        "digest": "sha256:" + hashlib.sha256(INSTALLER).hexdigest(),
        "browser_download_url": updates.DOWNLOADS + f"v{version}/Spona-Setup-{version}.exe",
    }
    asset.update(changes)
    return {"tag_name": f"v{version}", "body": "New things\r\n\r\n## Install\r\nRun it", "assets": [asset]}


class Reading(unittest.TestCase):
    def read(self, data):
        return updates.read_release(json.dumps(data).encode())

    def test_versions(self):
        self.assertTrue(updates.is_newer("v0.10.0", "0.9.9"))
        self.assertTrue(updates.is_newer("1.0", "0.9.9"))
        self.assertFalse(updates.is_newer("0.6", "0.6.0"))
        self.assertFalse(updates.is_newer("v0.5.9", "0.6.0"))
        self.assertFalse(updates.is_newer("nightly", "0.6.0"))

    def test_release(self):
        found = self.read(release())
        self.assertEqual((found.version, found.notes, found.installable), ("9.1.0", "New things", True))

    def test_only_our_own_checked_installer_is_taken(self):
        for changes in (
            {"browser_download_url": "https://example.com/Spona-Setup-9.1.0.exe"},
            {"browser_download_url": "http://github.com/spixyy7/spona/releases/download/v9.1.0/Spona-Setup-9.1.0.exe"},
            {"digest": None},
            {"digest": "md5:1234"},
            {"name": "..\\..\\evil.exe"},
            {"size": 0},
            {"size": updates.MAX_INSTALLER + 1},
        ):
            with self.subTest(changes):
                self.assertFalse(self.read(release(**changes)).installable)

    def test_answers_that_are_not_a_release(self):
        for data in (b"", b"<html>", b"[]", b"{}", b'{"tag_name": "latest"}'):
            self.assertIsNone(updates.read_release(data))
        self.assertIsNone(self.read({**release(), "prerelease": True}))
        self.assertIsNone(self.read({**release(), "draft": True}))


class Updating(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                status, body = test.answers.get(self.path, (404, b""))
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                for start in range(0, len(body), 65_536):
                    try:
                        self.wfile.write(body[start:start + 65_536])
                    except OSError:
                        return
                    time.sleep(test.pause)

            def log_message(self, *_arguments):
                pass

        self.pause = 0.0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.site = f"http://127.0.0.1:{self.server.server_port}/"
        self.answers = {"/file": (200, INSTALLER)}
        self.offer()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name) / "update"
        for patch in (
            mock.patch.dict(os.environ, {updates.TEST_FEED_VARIABLE: self.site + "latest"}),
            mock.patch.object(updates, "FOLDER", self.folder),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.started = []
        self.updater = updates.Updater(
            current="0.6.0", installed=True, launch=lambda path: self.started.append(path.read_bytes())
        )
        self.closing = []
        self.updater.closing.connect(lambda: self.closing.append(True))

    def offer(self, version="9.1.0", **changes):
        data = release(version, **{"browser_download_url": self.site + "file", **changes})
        self.answers["/latest"] = (200, json.dumps(data).encode())

    def wait(self, ready):
        until = time.monotonic() + 10
        while not ready():
            self.assertLess(time.monotonic(), until, self.updater.text())
            self.app.processEvents()
            time.sleep(0.002)

    def check(self):
        self.updater.check()
        self.wait(lambda: not self.updater.busy)

    def test_update(self):
        self.check()
        self.assertEqual(self.updater.text(), "Spona 9.1.0 is out. You have 0.6.0.")
        self.updater.install()
        self.wait(lambda: self.closing)
        self.assertEqual(self.started, [INSTALLER])

    def test_already_newest(self):
        self.offer("0.6.0")
        self.check()
        self.assertIsNone(self.updater.release)
        self.assertEqual(self.updater.text(), "Spona 0.6.0 is the newest version.")
        self.updater.install()
        self.assertEqual(self.updater.busy, "")

    def test_a_changed_file_is_never_started(self):
        for body in (INSTALLER[:-1] + b"!", INSTALLER[:-5], INSTALLER + b"more"):
            with self.subTest(len(body)):
                self.answers["/file"] = (200, body)
                self.check()
                self.updater.install()
                self.wait(lambda: not self.updater.busy)
                self.assertEqual(self.updater.kind(), "error")
                self.assertEqual((self.started, self.closing), ([], []))
                self.assertFalse(self.folder.exists() and any(self.folder.iterdir()))

    def test_failures_can_be_tried_again(self):
        self.answers["/latest"] = (500, b"")
        self.check()
        self.assertEqual(self.updater.text(), updates.UNREACHABLE)
        self.offer()
        self.answers["/file"] = (503, b"")
        self.check()
        self.updater.install()
        self.wait(lambda: not self.updater.busy)
        self.assertEqual(self.updater.kind(), "error")
        self.answers["/file"] = (200, INSTALLER)
        self.updater.install()
        self.wait(lambda: self.closing)
        self.assertEqual(self.started, [INSTALLER])

    def test_cancel(self):
        self.pause = 0.05
        self.check()
        self.updater.install()
        self.wait(lambda: self.updater.progress > 0)
        self.updater.cancel()
        self.wait(lambda: not self.updater.busy)
        self.assertEqual((self.updater.error, self.started, self.closing), ("", [], []))

    def test_source_copy_is_not_replaced(self):
        self.updater.installed = False
        self.check()
        self.updater.install()
        self.assertEqual(self.updater.busy, "")


if __name__ == "__main__":
    unittest.main()
