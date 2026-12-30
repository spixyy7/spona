import io
import secrets
import socket
import ssl
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from spona.mobile import LIMIT, NetworkMonitor, Receiver, Server, addresses, digest


class MobileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.gallery = self.home / "images"
        self.receiver = Receiver(self.home, lambda: self.gallery)
        self.code = bytes.fromhex(self.receiver.invite(["localhost"]).split("|")[-1])

    def request(self, action, key, data=b"", before_body=None):
        stream = io.BytesIO(bytes([action]) + key + len(data).to_bytes(4, "big") + data)
        result = []

        def write(part):
            result.append(part)
            if before_body and len(result) == 1:
                before_body()

        self.receiver.handle(stream, write)
        return b"".join(result)

    def pair(self):
        response = self.request(1, self.code)
        self.assertEqual(response[:1], b"Y")
        self.assertEqual(len(response), 33)
        return response[1:]

    def test_invitation_is_single_use_and_can_expire(self):
        self.pair()
        self.assertEqual(self.request(1, self.code), b"N")
        with patch("spona.mobile.time.monotonic", return_value=10):
            code = bytes.fromhex(self.receiver.invite(["localhost"]).split("|")[-1])
        with patch("spona.mobile.time.monotonic", return_value=311):
            self.assertEqual(self.request(1, code), b"N")

    def test_selected_device_only_and_revocation(self):
        key = self.pair()
        identity = digest(key).hex()
        for kind in (2, 3, 4):
            self.assertEqual(self.request(kind, key, b"x"), b"N")
        self.receiver.select(identity, True)
        self.assertEqual(self.request(3, secrets.token_bytes(32), b"x"), b"N")
        self.assertEqual(self.request(3, key, "veza čć".encode()), b"YY")
        self.assertEqual(self.receiver.text, "veza čć")
        self.assertNotIn(key.hex(), self.receiver.devices.read_text())
        self.receiver = Receiver(self.home, lambda: self.gallery)
        self.assertEqual(self.request(3, key, b"x", lambda: self.receiver.select(identity, False)), b"YN")
        self.assertIsNone(self.receiver.text)
        self.receiver.forget(identity)
        self.receiver.select(identity, True)
        self.assertEqual(self.request(3, key, b"x"), b"N")

    def test_upload_validation_and_duplicates(self):
        key = self.pair()
        self.receiver.select(digest(key).hex(), True)
        self.assertEqual(self.request(2, key, b"invalid"), b"YB")
        self.assertEqual(self.request(3, key, b"\xff"), b"YB")
        result = []
        self.receiver.handle(io.BytesIO(b"\x04" + key + (LIMIT + 1).to_bytes(4, "big")), result.append)
        self.assertEqual(result, [b"Y", b"B"])
        self.assertFalse(self.gallery.exists())
        buf = io.BytesIO()
        Image.new("RGB", (5, 7)).save(buf, "PNG")
        for action in (2, 4):
            self.assertEqual(self.request(action, key, buf.getvalue()), b"YY")
        path, = self.gallery.iterdir()
        self.assertEqual(path.read_bytes(), buf.getvalue())
        self.assertEqual(self.request(2, key, buf.getvalue(), self.receiver.revoke), b"YN")
        self.assertEqual(self.request(3, key, b"data"), b"N")

    def test_tls_and_pinned_identity(self):
        with patch("spona.mobile.PORT", 0):
            server = Server("127.0.0.1", self.receiver)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.start()
        ctx = ssl.create_default_context(cafile=str(self.home / "identity.pem"))
        with socket.create_connection(server.server_address, timeout=3) as raw:
            with ctx.wrap_socket(raw, server_hostname="Spona") as client:
                self.assertEqual(digest(client.getpeercert(binary_form=True)), self.receiver.pin)
                client.sendall(b"\x01" + self.code)
                self.assertEqual(client.recv(1), b"Y")

    def test_detect_live_interfaces_only(self):
        adapters = {
            "Wi-Fi": "192.168.3.7",
            "Tailscale": "100.99.8.7",
            "Ethernet": "10.0.0.7",
            "vEthernet (WSL)": "172.23.1.1",
            "Wi-Fi 2": "203.0.113.5",
            "Other VPN": "10.0.0.5",
        }
        stats = {name: SimpleNamespace(isup=name != "Ethernet") for name in adapters}
        items = {name: [SimpleNamespace(family=socket.AF_INET, address=ip)] for name, ip in adapters.items()}
        with patch("spona.mobile.psutil.net_if_stats", return_value=stats), patch(
            "spona.mobile.psutil.net_if_addrs", return_value=items
        ):
            self.assertEqual(addresses(), {"192.168.3.7": "Wi-Fi", "100.99.8.7": "Tailscale"})

    def test_handover_preserves_selected_phone_and_updates_routes(self):
        key = self.pair()
        self.receiver.select(digest(key).hex(), True)
        monitor = NetworkMonitor(self.receiver)
        wifi = {"192.168.3.7": "Wi-Fi"}
        tail = {"100.99.8.7": "Tailscale"}
        with patch("spona.mobile.Server") as server, patch.object(monitor, "advertise"):
            monitor.update(wifi | tail)
            monitor.update(wifi | tail)
            self.assertEqual(server.call_count, 2)
            monitor.update(tail)
            self.assertEqual(monitor.active, tail)
            self.assertEqual(server.return_value.shutdown.call_count, 1)
            self.assertEqual(self.request(3, key, b"tail"), b"YY" + bytes([1, 100, 99, 8, 7]))
            monitor.update({})
            self.assertFalse(monitor.active)
            monitor.update(wifi)
            self.assertEqual(self.request(3, key, b"wifi"), b"YY" + bytes([2, 192, 168, 3, 7, 100, 99, 8, 7]))
            self.assertEqual(self.receiver.text, "wifi")
            self.assertEqual(Receiver(self.home, lambda: self.gallery).tail, "100.99.8.7")
            monitor.update({})

    def test_unavailable_adapter_retried(self):
        monitor = NetworkMonitor(self.receiver)
        with patch("spona.mobile.Server") as server, patch.object(monitor, "advertise"):
            server.side_effect = OSError("Unavailable")
            monitor.update({"10.0.0.8": "Wi-Fi"})
            self.assertFalse(monitor.active)
            self.assertEqual(monitor.failed, ("Wi-Fi",))
            server.side_effect = None
            monitor.update({"10.0.0.8": "Wi-Fi"})
            self.assertEqual(monitor.active, {"10.0.0.8": "Wi-Fi"})
            self.assertFalse(monitor.failed)
            monitor.update({})
