"""Temporary clipboard staging for the verified UIA selection paste path.

Only fully rendered, restorable memory formats can be staged. An ordinary Edit
control uses its own operation and never enters this path.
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
                 "text/html", "text/plain", "UTF8_STRING",
                 "Chromium Web Custom MIME Data Format",
                 "Chromium internal source RFH token",
                 "Chromium internal source URL"}
MAX_BACKUP = 16 * 1024 * 1024
CLIPBOARD_REFUSALS = frozenset({"clipboard_busy", "clipboard_changed", "clipboard_unsupported"})


class ClipboardStageError(RuntimeError):
    """Report a bounded clipboard reason without exposing Windows data."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _bind(fn, result, *args):
    fn.restype, fn.argtypes = result, args


class WindowsPaste:
    """One owner window, one candidate write, rollback only while still the owner."""

    def __init__(self, user, kernel, *, log=lambda _line: None):
        self.user, self.kernel = user, kernel
        self.log = log
        self.window = None
        self.pending = None
        self.originals = {}
        self.sequence = None
        self.data = None
        self.committed = False
        self.restore_consumed = False
        self.failure = None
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
    def _open(self, phase, *, current=None):
        for attempt in range(8):
            if current is not None and not current():
                raise ClipboardStageError("clipboard_changed")
            if self.user.OpenClipboard(self.window):
                break
            if attempt < 7:
                time.sleep(.05)
        else:
            self._log_busy(phase)
            raise ClipboardStageError("clipboard_busy")
        try:
            yield
        finally:
            self.user.CloseClipboard()

    def _snapshot(self, sequence, owner):
        budget, fmt = MAX_BACKUP, 0
        while True:
            # The app loads user32 with use_last_error=True. Zero is also the
            # normal end of enumeration, so check its thread-local error.
            c.set_last_error(0)
            fmt = self.user.EnumClipboardFormats(fmt)
            if not fmt:
                if c.get_last_error():
                    return self._refuse("clipboard_unsupported")
                return True
            if fmt in self.originals or len(self.originals) >= 24:
                return self._refuse("clipboard_unsupported")
            if fmt not in MEMORY_FORMATS:
                if not 0xC000 <= fmt <= 0xFFFF:
                    return self._refuse("clipboard_unsupported")
                name = c.create_unicode_buffer(128)
                length = self.user.GetClipboardFormatNameW(fmt, name, len(name))
                if length != len(name.value) or name.value not in NAMED_FORMATS:
                    return self._refuse("clipboard_unsupported")
            handle = self.user.GetClipboardData(fmt)
            # A read can ask Windows to render delayed data. Only stage a
            # complete snapshot from the generation originally inspected.
            if not self._matches_clipboard(sequence, owner):
                return self._refuse("clipboard_changed")
            size = self.kernel.GlobalSize(handle) if handle else 0
            if not 0 < size <= budget:
                return self._refuse("clipboard_unsupported")
            address = self.kernel.GlobalLock(handle)
            if not address:
                return self._refuse("clipboard_unsupported")
            try:
                backup = self._allocate(address, size)
            finally:
                self.kernel.GlobalUnlock(handle)
            # GlobalAlloc may round the requested size. Compare both actual
            # sizes before relying on opaque, byte-for-byte restoration.
            if self.kernel.GlobalSize(backup) != size:
                self.kernel.GlobalFree(backup)
                return self._refuse("clipboard_unsupported")
            self.originals[fmt] = backup
            budget -= size

    def _restore_open(self):
        if not self.user.EmptyClipboard():
            raise RuntimeError("Cannot restore clipboard")
        for fmt, handle in tuple(self.originals.items()):
            if self.user.SetClipboardData(fmt, handle):
                del self.originals[fmt]  # ownership transferred
        if self.originals:
            raise RuntimeError("Incomplete clipboard restoration")

    def _matches_clipboard(self, sequence, owner):
        return (self.user.GetClipboardOwner() == owner
                and self.user.GetClipboardSequenceNumber() == sequence)

    def _same_owner(self):
        return bool(self.sequence and self._matches_clipboard(self.sequence, self.window))

    def _owned_open(self):
        if not self._same_owner():
            return False
        handle = self.user.GetClipboardData(CF_UNICODETEXT)
        if not handle or self.kernel.GlobalSize(handle) < len(self.data):
            return False
        address = self.kernel.GlobalLock(handle)
        if not address:
            return False
        try:
            return c.string_at(address, len(self.data)) == self.data and self._same_owner()
        finally:
            self.kernel.GlobalUnlock(handle)

    def owned(self):
        if not self._same_owner():
            return self._refuse("clipboard_changed")
        if not self.user.OpenClipboard(self.window):
            self._log_busy("ownership_open")
            return self._refuse("clipboard_busy")
        try:
            owned = self._owned_open()
        finally:
            self.user.CloseClipboard()
        if not owned or not self._same_owner():
            return self._refuse("clipboard_changed")
        return True

    def commit(self):
        self.committed = True

    def restore_on_exit(self):
        """Permit restoration again once independent readback proves consumption."""
        self.restore_consumed = True

    def _refuse(self, reason):
        self.failure = reason
        return False

    def _log_busy(self, phase):
        self.log(f"writeback stage=clipboard code=clipboard_busy phase={phase}")

    def _stage(self, text, check):
        before = self.user.GetClipboardSequenceNumber()
        if not before:
            self._log_busy("snapshot_sequence")
            return self._refuse("clipboard_busy")
        owner = self.user.GetClipboardOwner()
        # HWND_MESSAGE is not visible and cannot activate or displace the editor.
        self.window = self.user.CreateWindowExW(0, "STATIC", "", 0, 0, 0, 0, 0, -3, None, None, None)
        if not self.window:
            return self._refuse("write_error")
        self.data = text.encode("utf-16-le") + b"\0\0"
        self.pending = self._allocate(self.data, len(self.data))
        with self._open("snapshot_open"):
            if not self._matches_clipboard(before, owner):
                return self._refuse("clipboard_changed")
            if not self._snapshot(before, owner):
                return False
        # Never call an external UIA provider while holding the clipboard lock.
        if not check():
            return False
        # No wait between final validation and publication. Any contention aborts.
        if not self.user.OpenClipboard(self.window):
            self._log_busy("publish_open")
            return self._refuse("clipboard_busy")
        try:
            if not self._matches_clipboard(before, owner):
                return self._refuse("clipboard_changed")
            if not self.user.EmptyClipboard():
                self._log_busy("publish_empty")
                return self._refuse("clipboard_busy")
            if not self.user.SetClipboardData(CF_UNICODETEXT, self.pending):
                self._restore_open()
                raise RuntimeError("Cannot stage clipboard")
            self.pending = None
        finally:
            self.user.CloseClipboard()
        # Closing can synthesize other text formats and advance the sequence.
        # A reader can briefly hold the clipboard immediately after publication.
        # Only this first verification can wait. The caller still rechecks the
        # editor and then calls owned() without waiting before sending input.
        self.sequence = self.user.GetClipboardSequenceNumber()
        try:
            with self._open("published_open", current=self._same_owner):
                owned = self._owned_open()
        except ClipboardStageError as exc:
            return self._refuse(exc.reason)
        if not owned or not self._same_owner():
            return self._refuse("clipboard_changed")
        self.log("writeback stage=clipboard code=owned")
        return True

    @contextmanager
    def stage(self, text, check):
        try:
            yield self if self._stage(text, check) else None
        finally:
            try:
                if (not self.committed or self.restore_consumed) and self._same_owner():
                    try:
                        with self._open("restore_open"):
                            if self._owned_open():
                                self._restore_open()
                    except Exception:
                        if not self.restore_consumed:
                            raise RuntimeError("Cannot restore clipboard") from None
                        self.log("writeback stage=clipboard code=restore_unavailable")
            finally:
                for handle in self.originals.values():
                    self.kernel.GlobalFree(handle)
                if self.pending:
                    self.kernel.GlobalFree(self.pending)
                if self.window:
                    self.user.DestroyWindow(self.window)
