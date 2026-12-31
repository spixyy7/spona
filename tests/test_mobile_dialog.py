import io
import os
import secrets
import socket
import ssl
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtWidgets import QApplication, QCheckBox, QWidget

from spona.mobile import Server, digest
from spona.mobile_dialog import MobileDialog


class PairingDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.owner = QWidget()
        self.owner._folder = lambda: Path(temp.name)
        self.owner._notify = Mock()
        with patch.dict(os.environ, LOCALAPPDATA=temp.name), patch("spona.mobile_dialog.NetworkMonitor.start"):
            self.dialog = MobileDialog(self.owner)
        self.addCleanup(self.owner.close)
        self.addCleanup(self.dialog.close)
        self.dialog.timer.stop()
        self.receiver = self.dialog.receiver
        self.dialog.monitor.active = self.receiver.routes = {"127.0.0.1": "Test"}
        self.dialog.show()
        self.dialog.pair()
        self.app.processEvents()

    def test_tls_pairing_hides_qr_without_timer_or_auto_selection(self):
        self.assertTrue(self.dialog.code.isVisible())
        self.assertFalse(self.dialog.code.pixmap().isNull())
        with patch("spona.mobile.PORT", 0):
            server = Server("127.0.0.1", self.receiver)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.start()
        ctx = ssl.create_default_context(cafile=str(self.receiver.devices.parent / "identity.pem"))
        with socket.create_connection(server.server_address, timeout=3) as raw:
            with ctx.wrap_socket(raw, server_hostname="Spona") as client:
                client.sendall(b"\x01" + self.receiver.code)
                with client.makefile("rb") as response:
                    self.assertEqual(response.read(1), b"Y")
                    token = response.read(32)
                    self.assertEqual(len(token), 32)
        deadline = time.monotonic() + 2
        while not self.dialog.success.isVisible() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.005)
        key = digest(token).hex()
        self.assertTrue(self.dialog.success.isVisible())
        self.assertIn("Upareno", self.dialog.success.text())
        self.assertIn(key[:8], self.dialog.success.text())
        self.assertFalse(self.dialog.code.isVisible())
        self.assertTrue(self.dialog.code.pixmap().isNull())
        self.assertIsNone(self.dialog.displayed)
        self.assertEqual(self.receiver.tokens, {key: False})
        self.owner._notify.assert_called_once()
        self.dialog.pair()
        self.assertTrue(self.dialog.code.isVisible())
        self.assertFalse(self.dialog.success.isVisible())
        self.assertFalse(self.dialog.findChild(QCheckBox).isChecked())

    def test_invalid_and_expired_codes_do_not_confirm(self):
        replies = []
        self.receiver.handle(io.BytesIO(b"\x01" + secrets.token_bytes(32)), replies.append)
        self.app.processEvents()
        self.assertEqual(replies, [b"N"])
        self.assertTrue(self.dialog.code.isVisible())
        self.receiver.expires = time.monotonic() - 1
        self.dialog.refresh()
        self.assertFalse(self.dialog.code.isVisible())
        self.assertFalse(self.dialog.success.isVisible())
        self.owner._notify.assert_not_called()

    def test_interrupted_reply_rolls_back_pairing(self):
        with self.assertRaises(BrokenPipeError):
            self.receiver.handle(io.BytesIO(b"\x01" + self.receiver.code), Mock(side_effect=BrokenPipeError))
        self.app.processEvents()
        self.dialog.refresh()
        self.assertEqual(self.receiver.tokens, {})
        self.assertFalse(self.dialog.success.isVisible())
        self.assertFalse(self.dialog.code.isVisible())
        self.owner._notify.assert_not_called()
