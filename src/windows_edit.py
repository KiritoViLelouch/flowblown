"""Narrow readback adapter for focused, writable Unicode Win32 Edit controls."""

import ctypes
from ctypes import wintypes

from undo_replacement import EditorState, fingerprint, utf16


WM_GETTEXT, WM_GETTEXTLENGTH = 0x0D, 0x0E
EM_GETSEL, EM_SETSEL, EM_REPLACESEL, EM_GETPASSWORDCHAR = 0xB0, 0xB1, 0xC2, 0xD2
EM_GETLIMITTEXT = 0xD5
GWL_STYLE, GWL_ID = -16, -12
ES_MULTILINE, ES_PASSWORD, ES_READONLY = 0x04, 0x20, 0x800
MAX_READ_UNITS = 65535


class EditCapacityExceeded(ValueError):
    """The verified edit's text limit would truncate the replacement."""


class WindowsEdit:
    def __init__(self, user, kernel, current_target):
        self.user, self.kernel, self.current_target = user, kernel, current_target
        pointer = ctypes.POINTER
        self._bind(user.IsWindowUnicode, (wintypes.HWND,), wintypes.BOOL)
        self._bind(user.IsWindowEnabled, (wintypes.HWND,), wintypes.BOOL)
        self._bind(user.SendMessageTimeoutW,
                   (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                    wintypes.UINT, wintypes.UINT, pointer(ctypes.c_size_t)), wintypes.LPARAM)
        self._bind(kernel.OpenProcess, (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE)
        self._bind(kernel.CloseHandle, (wintypes.HANDLE,), wintypes.BOOL)
        self._bind(kernel.GetProcessTimes, (wintypes.HANDLE, *(pointer(wintypes.FILETIME),)*4), wintypes.BOOL)

    @staticmethod
    def _bind(function, argtypes, result):
        function.argtypes, function.restype = argtypes, result

    def _send(self, control, message, wparam=0, lparam=0):
        result = ctypes.c_size_t()
        flags = 0x01 | 0x02 | 0x20  # block, abort if hung, fail if window exits
        if not self.user.SendMessageTimeoutW(control, message, wparam, lparam, flags, 75, ctypes.byref(result)):
            return None
        return result.value

    def _identity(self, target):
        if not target or self.current_target() != target:
            return None
        frame, control = target
        user = self.user
        name = ctypes.create_unicode_buffer(64)
        if (not user.GetClassNameW(control, name, len(name)) or name.value.casefold() != "edit"
                or not user.IsWindowUnicode(control) or not user.IsWindowEnabled(control)
                or user.GetWindowLongW(control, GWL_STYLE) & (ES_PASSWORD | ES_READONLY)
                or not user.IsChild(frame, control)):
            return None
        frame_pid, control_pid = wintypes.DWORD(), wintypes.DWORD()
        user.GetWindowThreadProcessId(frame, ctypes.byref(frame_pid))
        thread = user.GetWindowThreadProcessId(control, ctypes.byref(control_pid))
        if (not thread or not control_pid.value or frame_pid.value != control_pid.value
                or self._send(control, EM_GETPASSWORDCHAR) != 0):
            return None
        process = self.kernel.OpenProcess(0x1000, False, control_pid.value)
        if not process:
            return None
        try:
            times = tuple(wintypes.FILETIME() for _ in range(4))
            if not self.kernel.GetProcessTimes(process, *(ctypes.byref(value) for value in times)):
                return None
            birth = (times[0].dwHighDateTime, times[0].dwLowDateTime)
        finally:
            self.kernel.CloseHandle(process)
        return (frame, control, control_pid.value, birth, thread, user.GetWindowLongW(control, GWL_ID), name.value)

    def _selection(self, control):
        start, end = wintypes.DWORD(), wintypes.DWORD()
        if self._send(control, EM_GETSEL, ctypes.addressof(start), ctypes.addressof(end)) is None:
            return None
        return start.value, end.value

    def _text(self, control):
        length = self._send(control, WM_GETTEXTLENGTH)
        if length is None or length > MAX_READ_UNITS:
            return None
        buffer = ctypes.create_unicode_buffer(length + 1)
        size = self._send(control, WM_GETTEXT, len(buffer), ctypes.addressof(buffer))
        value = buffer.value
        if size is None or size != length or size != len(utf16(value))//2:
            return None
        return value

    def read(self, target, *, selection_only=False, identity=None):
        actual = self._identity(target)
        if actual is None or (identity is not None and actual != identity):
            return None
        identity = actual
        control = target[1]
        selection = self._selection(control)
        if selection_only and selection is not None and selection[0] == selection[1]:
            if self._selection(control) == selection and self._identity(target) == identity:
                return EditorState(identity, "", selection)
            return None
        text = self._text(control)
        if (selection is None or text is None or self._selection(control) != selection
                or self._text(control) != text or self._identity(target) != identity):
            return None
        return EditorState(identity, text, selection)

    def select_all(self, target, caret_stamp, *, is_live):
        """Select a verified EDIT's contents without keyboard or clipboard input."""
        before = self.read(target, selection_only=True)
        if (before is None or before.stamp() != caret_stamp
                or before.selection[0] != before.selection[1]):
            return None
        control = target[1]
        length = self._send(control, WM_GETTEXTLENGTH)
        if (length is None or not 0 < length <= MAX_READ_UNITS or not is_live()
                or self._identity(target) != before.identity or self._selection(control) != before.selection
                or self.current_target() != target):
            return None
        if self._send(control, EM_SETSEL, 0, length) is None:
            return None
        after = self.read(target)
        if (after is None or after.identity != before.identity or after.selection != (0, length)
                or len(utf16(after.text)) != length * 2):
            return None
        return after

    def apply(self, target, plan, *, is_live=None):
        """Replace the verified span on this control only. Never retry an ambiguous send."""
        if plan.append and is_live is None:
            return False
        text = ctypes.create_unicode_buffer(plan.replacement)
        before = self.read(target, identity=plan.identity)
        if not plan.matches_before(before):
            return False
        control = target[1]
        if is_live is not None:
            limit = self._send(control, EM_GETLIMITTEXT)
            required = plan.replacement_span[1]
            if not plan.append:
                required += len(utf16(before.text)) // 2 - plan.original_selection[1]
            if limit is None or not is_live() or not plan.matches_before(self.read(target, identity=plan.identity)):
                return False
        if (self.current_target() != target or self._selection(control) != plan.original_selection
                or self.current_target() != target):
            return False
        if is_live is not None and required > limit:
            raise EditCapacityExceeded
        if plan.append:
            if "\r" in plan.replacement and not self.user.GetWindowLongW(control, GWL_STYLE) & ES_MULTILINE:
                raise EditCapacityExceeded
            offset = plan.replacement_span[0]
            at_end = (offset, offset)
            moved_selection = plan.original_selection != at_end
            if moved_selection:
                if self._send(control, EM_SETSEL, offset, offset) is None:
                    return False
                moved = self.read(target, identity=plan.identity)
                if (moved is None or moved.selection != at_end
                        or fingerprint(moved.text) != plan.original_hash):
                    return False
            if (not is_live() or self.current_target() != target or self._selection(control) != at_end
                    or self.current_target() != target):
                if moved_selection and self.read(target, identity=plan.identity) == moved:
                    self._send(control, EM_SETSEL, *plan.original_selection)
                return False
        # A timeout can also mean the control already handled the message.
        # Only readback can confirm the result.
        self._send(control, EM_REPLACESEL, True, ctypes.addressof(text))
        return True

    def restore(self, target, plan, is_live):
        if not plan.matches_after(self.read(target, identity=plan.identity)) or not is_live():
            return False
        control = target[1]
        start, end = plan.replacement_span
        if self._send(control, EM_SETSEL, start, end) is None:
            return False
        selected = self.read(target, identity=plan.identity)
        if (selected is None or selected.identity != plan.identity or selected.selection != (start, end)
                or fingerprint(selected.text) != plan.result_hash or not is_live()):
            if (selected is not None and selected.identity == plan.identity
                    and selected.selection == (start, end) and fingerprint(selected.text) == plan.result_hash):
                self._send(control, EM_SETSEL, end, end)
            return False
        original_text = "" if plan.append else plan.original
        original = ctypes.create_unicode_buffer(original_text)
        if self._send(control, EM_REPLACESEL, True, ctypes.addressof(original)) is None:
            return False
        restored = self.read(target, identity=plan.identity)
        return plan.matches_restored(restored, start + len(utf16(original_text))//2)
