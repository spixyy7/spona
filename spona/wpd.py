"""Deletes a screenshot on an iPhone the way File Explorer does, through Windows Portable Devices.

The camera folder can also be reached over AFC (ios.py), but a file taken away there stays behind in the Photos app as an
empty square: Photos keeps its own list. Asked through this door, the iPhone deletes the picture itself, from both.
"""
import ctypes
import os
import re
from ctypes import wintypes
from uuid import UUID

from .adb import AdbError

ICLOUD = "the iPhone didn't allow it. With iCloud Photos on, delete it in Photos on the phone"
NOT_SEEN = "Windows doesn't show the iPhone's photos. Unlock it and try again"
LOOK_AT_MOST = 400  # things looked at from the newest back, for one picture


class DeleteError(AdbError):
    pass


class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    def __init__(self, text: str):
        super().__init__((ctypes.c_ubyte * 16)(*UUID(text).bytes_le))


class _Key(ctypes.Structure):
    _fields_ = [("group", _Guid), ("number", wintypes.DWORD)]


class _Variant(ctypes.Structure):  # a PROPVARIANT that holds a text or an error
    _fields_ = [
        ("kind", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort * 3),
        ("value", ctypes.c_void_p),
        ("more", ctypes.c_void_p),
    ]


_OBJECT = "EF6B490D-5CD8-437A-AFFC-DA8B60EE4A3C"
_SIZE = _Key(_Guid(_OBJECT), 11)
_FILE_NAME = _Key(_Guid(_OBJECT), 12)
_DEVICE_SERIAL = _Key(_Guid("26D4979A-E643-4626-9E2B-736DC0C92FDC"), 9)
_VT_LPWSTR = 31


class _Com:
    """One COM object: call(n, ...) is its method number n, and it is let go at the end."""

    def __init__(self, pointer: ctypes.c_void_p):
        self.pointer = pointer

    def call(self, number: int, *arguments) -> None:
        table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        kinds = [type(a) if isinstance(a, ctypes._SimpleCData) else ctypes.c_wchar_p if isinstance(a, str) else ctypes.c_void_p for a in arguments]
        ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *kinds)(table[number])(self.pointer, *arguments)

    def give(self, number: int, *arguments) -> "_Com":
        made = ctypes.c_void_p()
        self.call(number, *arguments, ctypes.byref(made))
        return _Com(made)

    def __del__(self):
        if self.pointer:
            table = ctypes.cast(self.pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)(table[2])(self.pointer)
            self.pointer = None


def _make(kind: str, face: str) -> _Com:
    made = ctypes.c_void_p()
    ctypes.OleDLL("ole32").CoCreateInstance(
        ctypes.byref(_Guid(kind)), None, 1, ctypes.byref(_Guid(face)), ctypes.byref(made)
    )
    return _Com(made)


def _take(text: ctypes.c_void_p) -> str:
    """The text COM gave, whose memory is ours to free."""
    if not text.value:
        return ""
    value = ctypes.wstring_at(text.value)
    ctypes.windll.ole32.CoTaskMemFree(text)
    return value


def folder_order(name: str) -> tuple[int, str]:
    """The newest first: 202612_a, 202612_b, 202611_a (by month, iOS 27), or 135APPLE, 134APPLE (older ones)."""
    number, rest = re.match(r"(\d*)(.*)", name).groups()
    return -int(number or 0), rest


def from_both_ends(things: list[str]):
    """The first, the last, the second, the last but one, ...: an iPhone lists the newest first, an older iOS last."""
    for index in range((len(things) + 1) // 2):
        yield things[index]
        if len(things) - 1 - index > index:
            yield things[-1 - index]


class CameraFolder:
    """One iPhone's pictures as Windows shows them."""

    def __init__(self, serial_number: str):
        manager = _make("0AF10CEC-2ECD-4B92-9581-34F6AE0637F3", "A1567595-4C2F-4574-A6FA-ECEF917B9A40")
        count = wintypes.DWORD(0)
        manager.call(3, None, ctypes.byref(count))
        names = (ctypes.c_void_p * count.value)()
        if count.value:
            manager.call(3, names, ctypes.byref(count))
        found = [_take(ctypes.c_void_p(name)) for name in names]
        for name in found:
            if "vid_05ac" in name.lower() and self._open(name) and self._text("DEVICE", _DEVICE_SERIAL) == serial_number:
                return
        raise DeleteError(NOT_SEEN)

    def _open(self, name: str) -> bool:
        self._device = _make("F7C0039A-4762-488A-B4B3-760EF9A1BA9B", "625E2DF8-6392-4CF0-9AD1-3CFA5F17775C")
        who = _make("0C15D503-D017-47CE-9016-7B3F978721CC", "6848F6F2-3155-4F86-B6F5-263EEEAB3143")
        try:
            self._device.call(3, name, who.pointer)
            self._content = self._device.give(5)
            self._properties = self._content.give(4)
        except OSError:
            return False
        return True

    def _values(self, thing: str, *keys: _Key) -> _Com:
        wanted = _make("DE2D022D-2480-43BE-97F0-D1FA2CF98F4F", "DADA2357-E0AD-492E-98DB-DD61C53BA353")
        for key in keys:
            wanted.call(5, ctypes.byref(key))
        return self._properties.give(5, thing, wanted.pointer)

    def _text(self, thing: str, key: _Key) -> str:
        text = ctypes.c_void_p()
        try:
            self._values(thing, key).call(8, ctypes.byref(key), ctypes.byref(text))
        except OSError:
            return ""
        return _take(text)

    def _name_and_size(self, thing: str) -> tuple[str, int]:
        text, size = ctypes.c_void_p(), ctypes.c_ulonglong()
        try:
            values = self._values(thing, _FILE_NAME, _SIZE)
            values.call(8, ctypes.byref(_FILE_NAME), ctypes.byref(text))
            name = _take(text)
            values.call(14, ctypes.byref(_SIZE), ctypes.byref(size))
        except OSError:
            return "", -1
        return name, size.value

    def _inside(self, thing: str) -> list[str]:
        walk = self._content.give(3, wintypes.DWORD(0), thing, None)
        found = []
        while True:
            some, got = (ctypes.c_void_p * 64)(), wintypes.ULONG(0)
            walk.call(3, wintypes.ULONG(64), some, ctypes.byref(got))
            found += [_take(ctypes.c_void_p(some[index])) for index in range(got.value)]
            if got.value < 64:
                return found

    def _newest_first(self):
        """The pictures, those just taken first: what is deleted from Spona was nearly always just taken."""
        for store in self._inside("DEVICE"):
            folders = [(folder_order(self._text(folder, _FILE_NAME)), folder) for folder in self._inside(store)]
            for _order, folder in sorted(folders):
                yield from from_both_ends(self._inside(folder))

    def find(self, wanted: dict[tuple[str, int], str]) -> dict[str, str]:
        """{(file name, size in bytes): path} → {path: what Windows calls it}. Both must be the same, or it isn't it."""
        left, found = dict(wanted), {}
        for number, thing in enumerate(self._newest_first()):
            if not left or number >= LOOK_AT_MOST:
                break
            path = left.pop(self._name_and_size(thing), None)
            if path is not None:
                found[path] = thing
        return found

    def delete(self, thing: str) -> None:
        things = _make("08A99E2F-6D6D-4B80-AF5A-BAF2BCBE4CB9", "89B2E422-4F1B-4316-BCEF-A44AFEA83EB3")
        text = ctypes.create_unicode_buffer(thing)
        which = _Variant(kind=_VT_LPWSTR, value=ctypes.addressof(text))
        things.call(5, ctypes.byref(which))
        self._content.call(8, wintypes.DWORD(0), things.pointer, None)


def delete_pictures(serial_number: str, sizes: dict[str, int]) -> None:
    """Asks the iPhone with this serial number to delete these pictures: {path in its camera folder: size in bytes}."""
    try:
        # Kept for as long as the thread lives: what COM gave may be let go a little later than this returns.
        ctypes.OleDLL("ole32").CoInitializeEx(None, 0)
    except OSError:
        pass
    try:
        folder = CameraFolder(serial_number)
        found = folder.find({(os.path.basename(path), size): path for path, size in sizes.items()})
        if not found:
            raise DeleteError("it wasn't found among the iPhone's newest photos")
        refused = 0
        for thing in found.values():
            try:
                folder.delete(thing)
            except OSError:
                refused += 1
        if refused == len(found):
            raise DeleteError(ICLOUD)
    except OSError as error:
        raise DeleteError(NOT_SEEN) from error
