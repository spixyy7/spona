import http.client
import json
import os
import plistlib
import re
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray
from PySide6.QtGui import QColorSpace, QImage

from .adb import CREATE_NO_WINDOW, PNG_SIGNATURE, AdbError, Device, ScreenState, UnlockOutcome
from .jobs import end_with_spona
from .settings import APP_NAME, config_directory
from .wpd import delete_pictures

PREFIX = "iphone-"
IOS_EXECUTABLE = "ios.exe" if sys.platform == "win32" else "ios"
USBMUX_ADDRESS = ("127.0.0.1", 27015)
USBMUX_SOCKET = "/var/run/usbmuxd"
LOCKDOWN_PORT = 62078
LOOK_EVERY = 1.0
LOOK_AGAIN_WITHOUT_APPLE = 12.0
LIST_EVERY = 0.8
NEWEST = 6
FILE_LIMIT = 80 * 1024 * 1024
CAMERA_FOLDER = "/DCIM"
TRUST_TRIES = 40
DELETE_WAIT = 6.0
DEVELOPER_MODE_OFF = "turn on Developer Mode on the iPhone: Settings › Privacy & Security › Developer Mode"

AFC_MAGIC = b"CFA6LPAA"
AFC_STATUS, AFC_DATA, AFC_LIST, AFC_INFO, AFC_OPEN, AFC_HANDLE, AFC_READ, AFC_CLOSE = 1, 2, 3, 10, 13, 14, 15, 20


class IPhoneError(AdbError):
    pass


class NotTrusted(IPhoneError):
    pass


def is_iphone(serial: str) -> bool:
    return serial.startswith(PREFIX)


def find_ios(preferred: str | None = None) -> str | None:
    if preferred and Path(preferred).is_file():
        return preferred
    for folder in (Path(__file__).resolve().parent, config_directory() / "tools"):
        if (folder / IOS_EXECUTABLE).is_file():
            return str(folder / IOS_EXECUTABLE)
    return None


def shot_order(path: str) -> tuple[str, int, str]:
    folder, _, name = path.rpartition("/")
    digits = re.search(r"\d+", name)
    return folder, int(digits.group()) if digits else 0, name


def png_size(head: bytes) -> tuple[int, int] | None:
    if len(head) < 24 or not head.startswith(PNG_SIGNATURE) or head[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", head[16:24])


def is_screenshot(size: tuple[int, int] | None, screen: tuple[int, int] | None) -> bool:
    if size is None:
        return False
    if not screen or not all(screen):
        return True
    return sorted(size) == sorted(screen)


def plain_png(data: bytes) -> bytes:
    """An iPhone's picture is 16 bits a colour in Display P3. Most programs paste that with dull colours."""
    image = QImage.fromData(data)
    if image.isNull():
        return data
    plain = QColorSpace(QColorSpace.NamedColorSpace.SRgb)
    if image.depth() <= 32 and (not image.colorSpace().isValid() or image.colorSpace() == plain):
        return data
    if image.colorSpace().isValid():
        image.convertToColorSpace(plain)
    image = image.convertToFormat(QImage.Format.Format_RGB32)
    result = QByteArray()
    buffer = QBuffer(result)
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    return result.data() if image.save(buffer, "PNG") else data


def tool_error(output: bytes) -> str:
    said = ""
    for line in output.decode("utf-8", "replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and str(entry.get("level", "")).lower() in ("error", "fatal"):
            detail = entry.get("err") or entry.get("error") or ""
            said = " ".join(str(part) for part in (entry.get("msg"), detail) if part) or said
    return said


def _receive(connection, size: int) -> bytes:
    parts = []
    while size:
        part = connection.recv(min(size, 1 << 20))
        if not part:
            raise IPhoneError("the iPhone closed the connection")
        parts.append(part)
        size -= len(part)
    return b"".join(parts)


def _open_usbmux(timeout: float = 5.0) -> socket.socket:
    if sys.platform == "win32":
        return socket.create_connection(USBMUX_ADDRESS, timeout)
    connection = socket.socket(socket.AF_UNIX)
    connection.settimeout(timeout)
    connection.connect(USBMUX_SOCKET)
    return connection


def _ask_usbmux(connection, message: dict) -> dict:
    body = plistlib.dumps({"ClientVersionString": APP_NAME, "ProgName": APP_NAME, "kLibUSBMuxVersion": 3, **message})
    connection.sendall(struct.pack("<IIII", 16 + len(body), 1, 8, 1) + body)
    length = struct.unpack("<IIII", _receive(connection, 16))[0]
    return plistlib.loads(_receive(connection, length - 16))


def usbmux(message: dict) -> dict:
    with _open_usbmux() as connection:
        return _ask_usbmux(connection, message)


def open_port(device_id: int, port: int, timeout: float = 10.0) -> socket.socket:
    connection = _open_usbmux(timeout)
    try:
        answer = _ask_usbmux(
            connection, {"MessageType": "Connect", "DeviceID": device_id, "PortNumber": socket.htons(port)}
        )
        if answer.get("Number") != 0:
            raise IPhoneError("the iPhone doesn't answer, unplug it and plug it in again")
    except BaseException:
        connection.close()
        raise
    return connection


def _ask_lockdown(connection, message: dict) -> dict:
    body = plistlib.dumps({"Label": APP_NAME, **message})
    connection.sendall(struct.pack(">I", len(body)) + body)
    return plistlib.loads(_receive(connection, struct.unpack(">I", _receive(connection, 4))[0]))


def _trust_context(record: dict) -> ssl.SSLContext:
    # The phone and the PC know each other by the certificates they made when the phone was trusted, not by a name.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.set_ciphers("ALL:@SECLEVEL=0")
    handle, path = tempfile.mkstemp(prefix="spona-")
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(record["HostCertificate"] + b"\n" + record["HostPrivateKey"])
        context.load_cert_chain(path)
    finally:
        os.remove(path)
    return context


class Files:
    """The phone's camera folder, read over AFC. Nothing is ever written or deleted this way (wpd.py deletes)."""

    def __init__(self, connection):
        self._connection = connection
        self._number = 0

    def close(self) -> None:
        self._connection.close()

    def _ask(self, operation: int, payload: bytes) -> tuple[int, bytes, bytes]:
        self._number += 1
        length = 40 + len(payload)
        self._connection.sendall(AFC_MAGIC + struct.pack("<QQQQ", length, length, self._number, operation) + payload)
        head = _receive(self._connection, 40)
        if not head.startswith(AFC_MAGIC):
            raise IPhoneError("the iPhone sent something Spona can't read")
        whole, first, _number, answer = struct.unpack("<QQQQ", head[8:])
        if not 40 <= first <= whole <= FILE_LIMIT:
            raise IPhoneError("the iPhone sent something Spona can't read")
        body = _receive(self._connection, whole - 40)
        return answer, body[: first - 40], body[first - 40 :]

    def _data(self, operation: int, payload: bytes) -> bytes:
        answer, head, data = self._ask(operation, payload)
        if answer != AFC_DATA:
            code = struct.unpack("<Q", head[:8])[0] if answer == AFC_STATUS and len(head) >= 8 else -1
            raise FileNotFoundError(f"the iPhone didn't give the file ({code})")
        return data

    def list(self, path: str) -> list[str]:
        names = self._data(AFC_LIST, path.encode() + b"\0").split(b"\0")
        return [name.decode("utf-8", "replace") for name in names if name and name not in (b".", b"..")]

    def info(self, path: str) -> tuple[int, int]:
        parts = self._data(AFC_INFO, path.encode() + b"\0").split(b"\0")
        values = dict(zip(parts[::2], parts[1::2]))
        return int(values.get(b"st_size", 0)), int(values.get(b"st_mtime", 0)) // 1_000_000_000

    def read(self, path: str, limit: int = FILE_LIMIT) -> bytes:
        answer, handle, _data = self._ask(AFC_OPEN, struct.pack("<Q", 1) + path.encode() + b"\0")
        if answer != AFC_HANDLE or len(handle) < 8:
            raise FileNotFoundError("the iPhone didn't give the file")
        parts, size = [], 0
        try:
            while size < limit:
                part = self._data(AFC_READ, handle[:8] + struct.pack("<Q", min(1 << 20, limit - size)))
                if not part:
                    break
                parts.append(part)
                size += len(part)
        finally:
            self._ask(AFC_CLOSE, handle[:8])
        return b"".join(parts)


class Phone:
    def __init__(self, udid: str, device_id: int):
        self.udid = udid
        self.device_id = device_id
        self.details: dict[str, str] = {}
        self.screen: tuple[int, int] | None = None
        self.asked_trust = False
        self._lock = threading.RLock()
        self._lockdown = None
        self._context: ssl.SSLContext | None = None
        self._files: Files | None = None
        self._listed: list[tuple[str, int, int]] = []
        self._listed_at = 0.0
        self._kinds: dict[str, bool] = {}

    def close(self) -> None:
        with self._lock:
            for connection in (self._lockdown, self._files):
                if connection is not None:
                    try:
                        connection.close()
                    except OSError:
                        pass
            self._lockdown = self._files = None

    def _session(self):
        if self._lockdown is not None:
            return self._lockdown
        record = usbmux({"MessageType": "ReadPairRecord", "PairRecordID": self.udid}).get("PairRecordData")
        if not record:
            raise NotTrusted("tap “Trust” on the iPhone")
        record = plistlib.loads(record)
        connection = open_port(self.device_id, LOCKDOWN_PORT)
        try:
            answer = _ask_lockdown(
                connection,
                {"Request": "StartSession", "HostID": record["HostID"], "SystemBUID": record["SystemBUID"]},
            )
            if "SessionID" not in answer:
                error = str(answer.get("Error") or "")
                if error == "PasswordProtected":
                    raise IPhoneError("unlock the iPhone once")
                raise NotTrusted("tap “Trust” on the iPhone")
            if self._context is None:
                self._context = _trust_context(record)
            if answer.get("EnableSessionSSL"):
                connection = self._context.wrap_socket(connection)
        except BaseException:
            connection.close()
            raise
        self._lockdown = connection
        return connection

    def _guarded(self, work):
        with self._lock:
            for attempt in range(2):
                fresh = self._lockdown is None and self._files is None
                try:
                    return work()
                except FileNotFoundError:
                    raise
                except (OSError, EOFError, ValueError, KeyError, struct.error, IPhoneError) as error:
                    self.close()
                    if isinstance(error, NotTrusted) or fresh or attempt:
                        if isinstance(error, IPhoneError):
                            raise
                        raise IPhoneError("the iPhone doesn't answer, unplug it and plug it in again") from error

    def value(self, key: str, domain: str | None = None):
        message = {"Request": "GetValue", "Key": key}
        if domain:
            message["Domain"] = domain
        return self._guarded(lambda: _ask_lockdown(self._session(), message).get("Value"))

    def look(self) -> bool:
        """Whether it is locked. Reads its name and screen the first time."""
        if not self.details:
            found = {key: str(self.value(key) or "") for key in ("MarketingName", "DeviceName", "ProductType", "ProductVersion")}
            width = self.value("ScreenWidth", "com.apple.mobile.iTunes")
            height = self.value("ScreenHeight", "com.apple.mobile.iTunes")
            self.screen = (int(width), int(height)) if width and height else None
            self.details = found
        return bool(self.value("PasswordProtected"))

    def developer_mode(self) -> bool:
        return bool(self.value("DeveloperModeStatus", "com.apple.security.mac.amfi"))

    def _open_files(self) -> Files:
        if self._files is None:
            answer = _ask_lockdown(self._session(), {"Request": "StartService", "Service": "com.apple.afc"})
            if "Port" not in answer:
                raise IPhoneError("unlock the iPhone, its pictures can't be read yet")
            connection = open_port(self.device_id, answer["Port"])
            if answer.get("EnableServiceSSL"):
                connection = self._context.wrap_socket(connection)
            self._files = Files(connection)
        return self._files

    def read(self, path: str) -> bytes:
        try:
            return self._guarded(lambda: self._open_files().read(path))
        except FileNotFoundError as error:
            raise IPhoneError(str(error)) from error

    def size(self, path: str) -> int:
        try:
            return self._guarded(lambda: self._open_files().info(path))[0]
        except FileNotFoundError:
            return -1

    def holds_screenshot(self, path: str) -> bool:
        head = self._guarded(lambda: self._open_files().read(path, 24))
        return is_screenshot(png_size(head), self.screen)

    def newest_screenshots(self) -> list[tuple[str, int, int]]:
        if time.monotonic() - self._listed_at >= LIST_EVERY:
            self._listed = self._guarded(self._look_for_screenshots)
            self._listed_at = time.monotonic()
        return self._listed

    def _look_for_screenshots(self) -> list[tuple[str, int, int]]:
        files = self._open_files()
        folders = sorted(name for name in files.list(CAMERA_FOLDER) if not name.startswith("."))
        paths = []
        for folder in folders[-2:]:
            place = f"{CAMERA_FOLDER}/{folder}"
            paths += [f"{place}/{name}" for name in files.list(place) if name.lower().endswith(".png")]
        found = []
        for path in sorted(paths, key=shot_order)[-NEWEST:]:
            try:
                size, modified = files.info(path)
                if path not in self._kinds and size >= 24:
                    self._kinds[path] = is_screenshot(png_size(files.read(path, 24)), self.screen)
            except FileNotFoundError:
                continue
            if self._kinds.get(path):
                found.append((path, size, modified))
        return found


class Tunnel:
    """go-ios's way to the phone's developer services (iOS 17 and later). Runs while an iPhone is connected."""

    def __init__(self, ios: str, folder: Path):
        self._ios = ios
        self._folder = folder
        self._lock = threading.Lock()
        self._process: subprocess.Popen | None = None
        self._port = 0

    def _known(self) -> set[str]:
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=2)
        try:
            connection.request("GET", "/tunnels")
            found = json.loads(connection.getresponse().read() or b"[]")
        except (OSError, ValueError, http.client.HTTPException):
            return set()
        finally:
            connection.close()
        entries = found if isinstance(found, list) else [found]
        return {str(entry.get("udid")) for entry in entries if isinstance(entry, dict)}

    def port(self, udid: str, wait: float = 15.0) -> int:
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self._start()
            end = time.monotonic() + wait
            while udid not in self._known():
                if self._process is None or self._process.poll() is not None:
                    raise IPhoneError("the helper for iPhone screenshots stopped")
                if time.monotonic() > end:
                    raise IPhoneError("the iPhone isn't ready yet, unlock it and try again")
                time.sleep(0.15)
            return self._port

    def _start(self) -> None:
        self._folder.mkdir(parents=True, exist_ok=True)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self._port = probe.getsockname()[1]
        command = [
            self._ios, "tunnel", "start", "--userspace", f"--tunnel-info-port={self._port}",
            f"--pair-record-path={self._folder}",
        ]
        try:
            self._process = subprocess.Popen(
                command,
                cwd=self._folder,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
        except OSError as error:
            self._process = None
            raise IPhoneError(f"the helper for iPhone screenshots can't be started: {error}") from error
        end_with_spona(self._process)

    def stop(self) -> None:
        process, self._process = self._process, None
        if process is not None and process.poll() is None:
            process.kill()
            try:
                process.wait(3)
            except subprocess.TimeoutExpired:
                pass


class IPhones:
    def __init__(self, ios: str | None = None, folder: Path | None = None):
        self._ios = ios if ios is not None else find_ios()
        self._folder = folder or config_directory() / "iphone"
        self._tunnel = Tunnel(self._ios, self._folder) if self._ios else None
        self._lock = threading.Lock()
        self._phones: dict[str, Phone] = {}
        self._devices: list[Device] = []
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._watch, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stopping.set()
        if self._thread is not None:
            self._thread.join(3)
        with self._lock:
            phones, self._phones, self._devices = list(self._phones.values()), {}, []
        for phone in phones:
            phone.close()
        if self._tunnel is not None:
            self._tunnel.stop()

    def devices(self) -> list[Device]:
        with self._lock:
            return list(self._devices)

    def _watch(self) -> None:
        while not self._stopping.is_set():
            wait = LOOK_EVERY
            try:
                found = self._connected()
            except (OSError, EOFError, ValueError, struct.error, IPhoneError):
                found, wait = {}, LOOK_AGAIN_WITHOUT_APPLE
            self._update(found)
            self._stopping.wait(wait)

    @staticmethod
    def _connected() -> dict[str, int]:
        found = {}
        for entry in usbmux({"MessageType": "ListDevices"}).get("DeviceList", []):
            properties = entry.get("Properties", {})
            if properties.get("ConnectionType") == "USB" and properties.get("SerialNumber"):
                found[str(properties["SerialNumber"])] = int(entry["DeviceID"])
        return found

    def _update(self, found: dict[str, int]) -> None:
        with self._lock:
            gone = [udid for udid, phone in self._phones.items() if found.get(udid) != phone.device_id]
            closing = [self._phones.pop(udid) for udid in gone]
            for udid, device_id in found.items():
                if udid not in self._phones:
                    self._phones[udid] = Phone(udid, device_id)
            phones = [self._phones[udid] for udid in sorted(found)]
        for phone in closing:
            phone.close()
        devices = [self._device(phone) for phone in phones]
        with self._lock:
            self._devices = devices

    def _device(self, phone: Phone) -> Device:
        state, locked = "device", None
        try:
            locked = phone.look()
        except NotTrusted:
            state = "unauthorized"
            self._ask_trust(phone)
        except IPhoneError:
            state = "offline"
        else:
            self._warm(phone)
        details = phone.details
        serial = PREFIX + phone.udid
        return Device(
            serial=serial,
            state=state,
            model=details.get("ProductType", ""),
            manufacturer="Apple",
            market_name=details.get("MarketingName") or details.get("DeviceName") or "iPhone",
            android=details.get("ProductVersion", ""),
            locked=locked,
            hardware_serial=serial,
            system="iOS",
        )

    def _warm(self, phone: Phone) -> None:
        if self._tunnel is None or getattr(phone, "warmed", False):
            return
        phone.warmed = True
        threading.Thread(target=self._open_tunnel, args=(phone,), daemon=True).start()

    def _open_tunnel(self, phone: Phone) -> None:
        try:
            if phone.developer_mode():
                self._tunnel.port(phone.udid)
        except IPhoneError:
            pass

    def _ask_trust(self, phone: Phone) -> None:
        if self._ios is None or phone.asked_trust:
            return
        phone.asked_trust = True
        threading.Thread(target=self._wait_for_trust, args=(phone,), daemon=True).start()

    def _wait_for_trust(self, phone: Phone) -> None:
        for _attempt in range(TRUST_TRIES):
            with self._lock:
                if self._phones.get(phone.udid) is not phone:
                    return
            try:
                done = self._tool(["pair"], phone.udid, timeout=20)
            except IPhoneError:
                done = None
            if done is not None and (done.returncode == 0 or b"UserDeniedPairing" in done.stdout + done.stderr):
                return
            if self._stopping.wait(3):
                return

    def _tool(self, arguments: list[str], udid: str, timeout: float = 20.0) -> subprocess.CompletedProcess:
        if self._ios is None:
            raise IPhoneError("the helper for iPhone screenshots is missing, install Spona again")
        self._folder.mkdir(parents=True, exist_ok=True)
        try:
            return subprocess.run(
                [self._ios, *arguments, f"--udid={udid}"],
                cwd=self._folder,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=timeout,
                creationflags=CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired as error:
            raise IPhoneError("the iPhone did not respond in time") from error
        except OSError as error:
            raise IPhoneError(f"the helper for iPhone screenshots can't be started: {error}") from error

    def _phone(self, serial: str) -> Phone:
        with self._lock:
            phone = self._phones.get(serial[len(PREFIX):])
        if phone is None:
            raise IPhoneError("the iPhone isn't connected any more")
        return phone

    def describe(self, device: Device) -> Device:
        return device

    def screen_state(self, serial: str) -> ScreenState:
        found = next((device for device in self.devices() if device.serial == serial), None)
        return ScreenState(True, bool(found and found.locked))

    def screencap(self, serial: str) -> bytes:
        phone = self._phone(serial)
        if self._tunnel is None:
            raise IPhoneError("the helper for iPhone screenshots is missing, install Spona again")
        if not phone.developer_mode():
            raise IPhoneError(DEVELOPER_MODE_OFF)
        said = self._try_screencap(phone)
        if isinstance(said, bytes):
            return plain_png(said)
        # After a restart the phone may want its developer files again; go-ios brings them.
        self._tool(["image", "auto", f"--basedir={self._folder / 'images'}"], phone.udid, timeout=90)
        said = self._try_screencap(phone)
        if isinstance(said, bytes):
            return plain_png(said)
        raise IPhoneError(said or "the iPhone did not return a screenshot")

    def _try_screencap(self, phone: Phone) -> bytes | str:
        target = Path(tempfile.gettempdir()) / APP_NAME / "iphone" / f"{uuid.uuid4().hex}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        port = self._tunnel.port(phone.udid)
        try:
            done = self._tool(["screenshot", f"--tunnel-info-port={port}", f"--output={target}"], phone.udid)
            data = target.read_bytes() if target.is_file() else b""
        finally:
            target.unlink(missing_ok=True)
        if done.returncode == 0 and data.startswith(PNG_SIGNATURE):
            return data
        return tool_error(done.stderr + b"\n" + done.stdout)[:200]

    def recent_screenshots(self, serial: str, _folders=None) -> list[tuple[str, int, int]]:
        return self._phone(serial).newest_screenshots()

    def file_size(self, serial: str, path: str) -> int:
        return self._phone(serial).size(path)

    def read_file(self, serial: str, path: str) -> bytes:
        return plain_png(self._phone(serial).read(path))

    def delete_files(self, serial: str, paths: list[str]) -> int:
        """Asked of the phone through Windows (wpd.py), so Photos forgets them too. Only a file whose name and size are
        both the ones it has now is deleted, and one counts as deleted once it is gone from the camera folder."""
        phone = self._phone(serial)
        sizes = {path: phone.size(path) for path in paths}
        there = {path: size for path, size in sizes.items() if size > 0}
        if not all(phone.holds_screenshot(path) for path in there):
            raise IPhoneError("another photo has that name by now, nothing was deleted")
        if not there:
            return len(paths)
        delete_pictures(str(phone.value("SerialNumber") or ""), there)
        end = time.monotonic() + DELETE_WAIT
        while True:
            left = sum(phone.size(path) > 0 for path in there)
            if not left or time.monotonic() > end:
                return len(paths) - left
            time.sleep(0.2)

    def restore_files(self, _serial: str, _items: list[tuple[str, str]]) -> int:
        raise IPhoneError("a deleted screenshot can't be put back on an iPhone")

    def unlock(self, serial: str, _secret: str | None) -> UnlockOutcome:
        if not self.screen_state(serial).locked:
            return UnlockOutcome.ALREADY
        raise IPhoneError("an iPhone can only be unlocked on the phone itself")

    def sleep(self, _serial: str) -> None:
        raise IPhoneError("an iPhone can only be locked on the phone itself")

