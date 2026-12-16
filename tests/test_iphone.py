"""python -m unittest discover tests

The iPhone here is made up: a small server that speaks like Apple's service on Windows, lockdown and AFC, without TLS.
"""

import plistlib
import socket
import struct
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from PySide6.QtCore import QBuffer, QByteArray, QCoreApplication, QSize
from PySide6.QtGui import QColor, QColorSpace, QImage

from spona import ios
from spona.adb import AdbError, Device
from spona.phones import Phones
from spona.workers import PhoneScreenshotWatcher, grab_screen

UDID = "00000000-0000000000000001"
SERIAL = ios.PREFIX + UDID
WIDTH, HEIGHT = 60, 130


def png(width=WIDTH, height=HEIGHT, deep=False) -> bytes:
    image = QImage(width, height, QImage.Format.Format_RGBX64 if deep else QImage.Format.Format_RGB32)
    image.fill(QColor("#2a7de1"))
    if deep:
        image.setColorSpace(QColorSpace(QColorSpace.NamedColorSpace.DisplayP3))
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return data.data()


class FakePhone:
    def __init__(self):
        self.connected = True
        self.trusted = True
        self.locked = False
        self.files = {}
        self.server = socket.create_server(("127.0.0.1", 0))
        self.address = self.server.getsockname()
        threading.Thread(target=self._accept, daemon=True).start()

    def close(self):
        self.server.close()

    def _accept(self):
        while True:
            try:
                connection, _address = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(connection,), daemon=True).start()

    def _serve(self, connection):
        with connection:
            try:
                self._talk(connection)
            except (OSError, AdbError, struct.error):
                pass

    def _talk(self, connection):
        while True:
            length = struct.unpack("<IIII", ios._receive(connection, 16))[0]
            message = plistlib.loads(ios._receive(connection, length - 16))
            kind, answer = message["MessageType"], {"Number": 0}
            if kind == "ListDevices":
                entry = {"DeviceID": 7, "Properties": {"ConnectionType": "USB", "SerialNumber": UDID}}
                answer = {"DeviceList": [entry] if self.connected else []}
            elif kind == "ReadPairRecord":
                record = plistlib.dumps({"HostID": "HOST", "SystemBUID": "PC"})
                answer = {"PairRecordData": record} if self.trusted else {"Number": 2}
            body = plistlib.dumps(answer)
            connection.sendall(struct.pack("<IIII", 16 + len(body), 1, 8, 1) + body)
            if kind == "Connect":
                port = socket.ntohs(message["PortNumber"])
                return self._lockdown(connection) if port == ios.LOCKDOWN_PORT else self._afc(connection)

    def _lockdown(self, connection):
        values = {
            "MarketingName": "iPhone 16 Pro", "ProductType": "iPhone17,1", "ProductVersion": "27.3",
            "ScreenWidth": WIDTH, "ScreenHeight": HEIGHT, "DeveloperModeStatus": True,
        }
        while True:
            message = plistlib.loads(ios._receive(connection, struct.unpack(">I", ios._receive(connection, 4))[0]))
            if message["Request"] == "StartSession":
                answer = {"SessionID": "1", "EnableSessionSSL": False}
            elif message["Request"] == "StartService":
                answer = {"Port": 5000}
            else:
                answer = {"Value": self.locked if message["Key"] == "PasswordProtected" else values.get(message["Key"], "")}
            body = plistlib.dumps(answer)
            connection.sendall(struct.pack(">I", len(body)) + body)

    def _afc(self, connection):
        opened = {}
        while True:
            _magic, whole, _first, number, operation = struct.unpack("<8sQQQQ", ios._receive(connection, 40))
            payload = ios._receive(connection, whole - 40)
            path = payload.rstrip(b"\0").decode("utf-8", "replace")
            answer, head, data = ios.AFC_DATA, b"", b""
            if operation == ios.AFC_LIST:
                below = {name[len(path) + 1:].split("/")[0] for name in self.files if name.startswith(path + "/")}
                data = b"\0".join(name.encode() for name in [".", "..", *sorted(below)]) + b"\0"
            elif operation == ios.AFC_INFO and path in self.files:
                content, modified = self.files[path]
                data = f"st_size\0{len(content)}\0st_mtime\0{modified * 10**9}\0".encode()
            elif operation == ios.AFC_OPEN:
                name = payload[8:].rstrip(b"\0").decode()
                opened[1] = [self.files[name][0], 0]
                answer, head = ios.AFC_HANDLE, struct.pack("<Q", 1)
            elif operation == ios.AFC_READ:
                _handle, size = struct.unpack("<QQ", payload)
                content, start = opened[1]
                data = content[start : start + size]
                opened[1][1] += len(data)
            else:
                answer, head = ios.AFC_STATUS, struct.pack("<Q", 0 if operation == ios.AFC_CLOSE else 8)
            length = 40 + len(head)
            connection.sendall(ios.AFC_MAGIC + struct.pack("<QQQQ", length + len(data), length, number, answer) + head + data)


def wait_for(check, seconds=6.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if found := check():
            return found
        time.sleep(0.02)
    return check()


class Reading(unittest.TestCase):
    def test_serial(self):
        self.assertTrue(ios.is_iphone(SERIAL))
        self.assertFalse(ios.is_iphone("R5CT1234"))
        self.assertFalse(Device(SERIAL, "device", system="iOS").network)

    def test_what_is_a_screenshot(self):
        self.assertEqual(ios.png_size(png()), (WIDTH, HEIGHT))
        self.assertIsNone(ios.png_size(b"\xff\xd8 a photo, not a PNG, long enough to read"))
        self.assertTrue(ios.is_screenshot((2622, 1206), (1206, 2622)))
        self.assertFalse(ios.is_screenshot((800, 600), (1206, 2622)))
        self.assertTrue(ios.is_screenshot((800, 600), None))

    def test_newest_last(self):
        names = ["/DCIM/101APPLE/IMG_0002.PNG", "/DCIM/100APPLE/IMG_9999.PNG", "/DCIM/101APPLE/IMG_0010.PNG"]
        self.assertEqual(sorted(names, key=ios.shot_order), [names[1], names[0], names[2]])

    def test_colours_every_program_understands(self):
        image = QImage.fromData(ios.plain_png(png(deep=True)))
        self.assertEqual((image.width(), image.height(), image.depth()), (WIDTH, HEIGHT, 32))
        same = png()
        self.assertIs(ios.plain_png(same), same)
        self.assertEqual(ios.plain_png(b"not a picture"), b"not a picture")

    def test_what_the_helper_says(self):
        said = b'{"level":"INFO","msg":"starting"}\nnot json\n{"level":"FATAL","msg":"screenshot failed","err":"InvalidService"}\n'
        self.assertEqual(ios.tool_error(said), "screenshot failed InvalidService")
        self.assertEqual(ios.tool_error(b""), "")


class Talking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.phone = FakePhone()
        self.addCleanup(self.phone.close)
        # The certificates are the real phone's business; here the talk is plain.
        for patch in (
            mock.patch.object(ios, "_open_usbmux", lambda timeout=5.0: socket.create_connection(self.phone.address, timeout)),
            mock.patch.object(ios, "_trust_context", lambda record: None),
            mock.patch.object(ios, "LOOK_EVERY", 0.05),
            mock.patch.object(ios, "LIST_EVERY", 0.05),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.iphones = ios.IPhones("", self.folder)
        self.addCleanup(self.iphones.stop)

    def test_comes_and_goes(self):
        self.iphones.start()
        device = wait_for(self.iphones.devices)[0]
        self.assertEqual((device.serial, device.state, device.name, device.transport), (SERIAL, "device", "iPhone 16 Pro", "USB"))
        self.assertEqual((device.system, device.android, device.locked), ("iOS", "27.3", False))
        self.phone.locked = True
        self.assertTrue(wait_for(lambda: self.iphones.devices()[0].locked))
        self.phone.connected = False
        self.assertTrue(wait_for(lambda: not self.iphones.devices()))

    def test_not_trusted_yet(self):
        self.phone.trusted = False
        self.iphones.start()
        self.assertEqual(wait_for(self.iphones.devices)[0].state, "unauthorized")
        self.phone.trusted = True
        self.assertTrue(wait_for(lambda: self.iphones.devices()[0].ready))

    def test_no_apple_service(self):
        self.phone.close()
        with mock.patch.object(ios, "_open_usbmux", side_effect=ConnectionRefusedError):
            self.iphones.start()
            time.sleep(0.2)
            self.assertEqual(self.iphones.devices(), [])

    def test_new_screenshots_come_once(self):
        old, photo, shot = "/DCIM/100APPLE/IMG_0001.PNG", "/DCIM/100APPLE/IMG_0002.PNG", "/DCIM/100APPLE/IMG_0003.PNG"
        self.phone.files[old] = (png(), 1000)
        self.iphones.start()
        wait_for(self.iphones.devices)
        phones = Phones(None, self.iphones)
        watcher = PhoneScreenshotWatcher(phones, QSize(40, 40), interval=0.05)
        came = []
        watcher.received.connect(lambda serial, path, remote, moved, image, thumb: came.append((serial, path, remote, moved, image.width())))
        watcher.configure({SERIAL: (self.folder / "shots", False)})
        watcher.start()
        self.addCleanup(watcher.stop)
        time.sleep(0.4)
        self.phone.files[photo] = (png(90, 90), 2000)
        self.phone.files[shot] = (png(deep=True), 2001)
        self.assertTrue(wait_for(lambda: came))
        time.sleep(0.4)
        QCoreApplication.processEvents()
        self.assertEqual([(serial, remote, moved, width) for serial, _path, remote, moved, width in came], [(SERIAL, shot, False, WIDTH)])
        self.assertEqual(QImage(came[0][1]).depth(), 32)
        self.assertEqual(len(self.phone.files), 3)

    def test_what_an_iphone_does_not_do(self):
        self.iphones.start()
        wait_for(self.iphones.devices)
        phones = Phones(None, self.iphones)
        self.assertEqual(phones.delete_files(SERIAL, ["/DCIM/100APPLE/IMG_0001.PNG"]), 0)
        with self.assertRaises(AdbError):
            phones.sleep(SERIAL)
        with self.assertRaises(AdbError):
            phones.screencap("an-android-phone")
        with self.assertRaises(AdbError):
            grab_screen(phones, SERIAL)


if __name__ == "__main__":
    unittest.main()
