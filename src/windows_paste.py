"""Temporary clipboard staging for confirmed, UIA-only replacements on Windows.

Only fully rendered, restorable memory formats can be staged. An ordinary Edit
control uses its own selection operation and never enters this path.
"""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import time

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 2
# Never interpret GDI objects, private handles or delayed application objects
# as byte buffers. Refuse to stage if any format cannot be preserved.
MEMORY_FORMATS = {1, 7, 8, 13, 15, 16, 17}
NAMED_FORMATS = {"HTML Format", "Rich Text Format", "Rich Text Format Without Objects",
                 "text/html", "text/plain", "UTF8_STRING"}
MAX_BACKUP = 16 * 1024 * 1024


def _bind(fn, result, *args):
    fn.restype, fn.argtypes = result, args


class WindowsPaste:
    """One owner window, one candidate write, rollback only while still the owner."""

    def __init__(self, user, kernel):
        self.user, self.kernel = user, kernel
        self.window = None
        self.pending = None
        self.originals = {}
        self.sequence = None
        self.committed = False
        _bind(user.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
              c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
        _bind(user.DestroyWindow, w.BOOL, w.HWND)
        _bind(user.GetClipboardOwner, w.HWND)
        _bind(user.EnumClipboardFormats, w.UINT, w.UINT)
        _bind(user.GetClipboardFormatNameW, c.c_int, w.UINT, w.LPWSTR, c.c_int)
        _bind(kernel.GlobalSize, c.c_size_t, w.HGLOBAL)
        _bind(kernel.GlobalFree, w.HGLOBAL, w.HGLOBAL)

    def _allocate(self, source, size):
        handle = self.kernel.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            raise MemoryError()
        address = self.kernel.GlobalLock(handle)
        if not address:
            self.kernel.GlobalFree(handle)
            raise RuntimeError("Cannot lock paste storage")
        try:
            c.memmove(address, source, size)
        finally:
            self.kernel.GlobalUnlock(handle)
        return handle

    @contextmanager
    def _open(self):
        for _ in range(8):
            if self.user.OpenClipboard(self.window):
                break
            time.sleep(.05)
        else:
            raise RuntimeError("Clipboard busy")
        try:
            yield
        finally:
            self.user.CloseClipboard()

    def _snapshot(self):
        budget, fmt = MAX_BACKUP, 0
        while True:
            c.set_last_error(0)
            fmt = self.user.EnumClipboardFormats(fmt)
            if not fmt:
                return c.get_last_error() == 0
            if fmt in self.originals or len(self.originals) >= 24:
                return False
            if fmt not in MEMORY_FORMATS:
                name = c.create_unicode_buffer(128)
                if (not self.user.GetClipboardFormatNameW(fmt, name, len(name))
                        or name.value not in NAMED_FORMATS):
                    return False
            handle = self.user.GetClipboardData(fmt)
            size = self.kernel.GlobalSize(handle) if handle else 0
            if not 0 < size <= budget:
                return False
            address = self.kernel.GlobalLock(handle)
            if not address:
                return False
            try:
                self.originals[fmt] = self._allocate(address, size)
            finally:
                self.kernel.GlobalUnlock(handle)
            budget -= size

    def _restore_open(self):
        if not self.user.EmptyClipboard():
            raise RuntimeError("Cannot restore clipboard")
        for fmt, handle in tuple(self.originals.items()):
            if self.user.SetClipboardData(fmt, handle):
                del self.originals[fmt]  # ownership transferred
        if self.originals:
            raise RuntimeError("Incomplete clipboard restoration")

    def owned(self):
        return (self.sequence and self.user.GetClipboardOwner() == self.window
                and self.user.GetClipboardSequenceNumber() == self.sequence)

    def commit(self):
        self.committed = True

    def _stage(self, text, check):
        before = self.user.GetClipboardSequenceNumber()
        if not before:
            return False
        # HWND_MESSAGE is not visible and cannot activate or displace the editor.
        self.window = self.user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, -3, None, None, None)
        if not self.window:
            return False
        data = text.encode("utf-16-le") + b"\0\0"
        self.pending = self._allocate(data, len(data))
        with self._open():
            if before != self.user.GetClipboardSequenceNumber() or not self._snapshot():
                return False
        # Never call an external UIA provider while holding the clipboard lock.
        if not check():
            return False
        # No wait between final validation and publication. Any contention aborts.
        if not self.user.OpenClipboard(self.window):
            return False
        try:
            if before != self.user.GetClipboardSequenceNumber() or not self.user.EmptyClipboard():
                return False
            if not self.user.SetClipboardData(CF_UNICODETEXT, self.pending):
                self._restore_open()
                raise RuntimeError("Cannot stage clipboard")
            self.pending = None
            self.sequence = self.user.GetClipboardSequenceNumber()
            if not self.sequence:
                self._restore_open()
                return False
            return True
        finally:
            self.user.CloseClipboard()

    @contextmanager
    def stage(self, text, check):
        try:
            yield self if self._stage(text, check) else None
        finally:
            try:
                if not self.committed and self.owned():
                    with self._open():
                        if self.owned():
                            self._restore_open()
            finally:
                for handle in self.originals.values():
                    self.kernel.GlobalFree(handle)
                if self.pending:
                    self.kernel.GlobalFree(self.pending)
                if self.window:
                    self.user.DestroyWindow(self.window)
