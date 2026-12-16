"""Android phones (adb) and iPhones (ios) behind one set of calls, told apart by their serial."""

from .adb import Adb, AdbError, Device
from .ios import IPhones, is_iphone


class Phones:
    def __init__(self, adb: Adb | None, iphones: IPhones):
        self.adb = adb
        self.iphones = iphones

    def _of(self, serial: str):
        if is_iphone(serial):
            return self.iphones
        if self.adb is None:
            raise AdbError("adb is missing")
        return self.adb

    def start_server(self) -> None:
        self.iphones.start()
        if self.adb is not None:
            self.adb.start_server()

    def stop(self) -> None:
        self.iphones.stop()

    def devices(self) -> list[Device]:
        iphones = self.iphones.devices()
        if self.adb is None:
            return iphones
        try:
            return self.adb.devices() + iphones
        except AdbError:
            if iphones:
                return iphones
            raise

    def describe(self, device: Device) -> Device:
        return self._of(device.serial).describe(device)

    def screen_state(self, serial: str):
        return self._of(serial).screen_state(serial)

    def wake(self, serial: str) -> None:
        self._of(serial).wake(serial)

    def sleep(self, serial: str) -> None:
        self._of(serial).sleep(serial)

    def unlock(self, serial: str, secret: str | None):
        return self._of(serial).unlock(serial, secret)

    def screencap(self, serial: str) -> bytes:
        return self._of(serial).screencap(serial)

    def recent_screenshots(self, serial: str, folders) -> list[tuple[str, int, int]]:
        return self._of(serial).recent_screenshots(serial, folders)

    def file_size(self, serial: str, path: str) -> int:
        return self._of(serial).file_size(serial, path)

    def read_file(self, serial: str, path: str) -> bytes:
        return self._of(serial).read_file(serial, path)

    def delete_files(self, serial: str, paths: list[str]) -> int:
        return self._of(serial).delete_files(serial, paths)

    def restore_files(self, serial: str, items: list[tuple[str, str]]) -> int:
        if is_iphone(serial):
            return 0
        return self._of(serial).restore_files(serial, items)
