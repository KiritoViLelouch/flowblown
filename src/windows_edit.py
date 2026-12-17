"""Read and change a verified span of a focused Unicode Win32 text control."""

import ctypes
from ctypes import wintypes

from undo_replacement import EditorState, fingerprint, utf16


WM_GETTEXT, WM_GETTEXTLENGTH = 0x0D, 0x0E
EM_GETSEL, EM_SETSEL, EM_REPLACESEL, EM_GETPASSWORDCHAR = 0xB0, 0xB1, 0xC2, 0xD2
EM_GETLIMITTEXT = 0xD5
GWL_STYLE, GWL_ID = -16, -12
ES_MULTILINE, ES_PASSWORD, ES_READONLY = 0x04, 0x20, 0x800
WS_CHILD = 0x40000000
MAX_READ_UNITS = 65535
RICH_EDIT_CLASSES = frozenset(("richedit50w", "richeditd2dpt"))
NATIVE_EDIT_CLASSES = RICH_EDIT_CLASSES | {"edit"}


class EditCapacityExceeded(ValueError):
    """The verified edit's text limit would truncate the replacement."""


def native_edit_class(user, control):
    name = ctypes.create_unicode_buffer(64)
    if user.GetClassNameW(control, name, len(name)):
        result = name.value.casefold()
        if result in NATIVE_EDIT_CLASSES:
            return result
    return None


def edit_line_endings(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")


def _units(text):
    return len(utf16(text)) // 2


def _prefixes(text, selection):
    """Reject offsets outside the text or inside a UTF-16 surrogate pair."""
    first, last = selection
    data = utf16(text)
    if not 0 <= first <= last <= len(data) // 2:
        return None
    try:
        return tuple(data[:offset*2].decode("utf-16-le") for offset in selection)
    except UnicodeDecodeError:
        return None


def _message_text(text, rich):
    return text.replace("\r\n", "\r") if rich else text


def _external_span(text, selection, rich):
    logical = _message_text(text, rich)
    prefixes = _prefixes(logical, selection)
    if prefixes is None:
        return None
    if rich:
        return tuple(offset + prefix.count("\r") for offset, prefix in zip(selection, prefixes))
    return selection


def _native_span(text, selection, rich):
    if not rich:
        return selection
    prefixes = _prefixes(text, selection)
    if prefixes is None or any(prefix.endswith("\r") and text[len(prefix):].startswith("\n")
                               for prefix in prefixes):
        return None
    return tuple(offset - prefix.count("\r\n") for offset, prefix in zip(selection, prefixes))


class WindowsEdit:
    def __init__(self, user, kernel, current_target):
        self.user, self.kernel, self.current_target = user, kernel, current_target
        pointer = ctypes.POINTER
        self._bind(user.IsWindowUnicode, (wintypes.HWND,), wintypes.BOOL)
        self._bind(user.IsWindowEnabled, (wintypes.HWND,), wintypes.BOOL)
        self._bind(user.IsWindowVisible, (wintypes.HWND,), wintypes.BOOL)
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
        name = native_edit_class(user, control)
        style = user.GetWindowLongW(control, GWL_STYLE)
        if (not name or not user.IsWindowUnicode(control) or not user.IsWindowEnabled(control)
                or not user.IsWindowVisible(control) or style & (ES_PASSWORD | ES_READONLY)
                or (style & WS_CHILD if frame == control else not user.IsChild(frame, control))):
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
        return (frame, control, control_pid.value, birth, thread, user.GetWindowLongW(control, GWL_ID), name)

    def _selection(self, control):
        start, end = wintypes.DWORD(), wintypes.DWORD()
        if self._send(control, EM_GETSEL, ctypes.addressof(start), ctypes.addressof(end)) is None:
            return None
        return start.value, end.value

    def _text(self, control, rich):
        length = self._send(control, WM_GETTEXTLENGTH)
        if length is None or length > MAX_READ_UNITS:
            return None
        # RichEdit selection offsets count a paragraph break as one CR. Its
        # window text can expose that same break as CRLF.
        maximum = min(length * 2, MAX_READ_UNITS) if rich else length
        buffer = ctypes.create_unicode_buffer(maximum + 2)
        size = self._send(control, WM_GETTEXT, len(buffer), ctypes.addressof(buffer))
        value = buffer.value
        if size is None or size > maximum or size != _units(value):
            return None
        if not rich:
            return value if size == length else None
        if "\ufffc" in value:  # Do not select or replace embedded objects.
            return None
        external = edit_line_endings(value)
        logical = _message_text(external, True)
        if _units(external) <= MAX_READ_UNITS and length in (size, _units(external), _units(logical)):
            return external

    def read(self, target, *, selection_only=False, identity=None):
        actual = self._identity(target)
        if actual is None or (identity is not None and actual != identity):
            return None
        identity = actual
        rich = identity[-1] in RICH_EDIT_CLASSES
        control = target[1]
        selection = self._selection(control)
        if selection is None:
            return None
        if selection_only and selection[0] == selection[1]:
            # The first capsule click needs only proof of a caret, not field text.
            if (selection[0] <= MAX_READ_UNITS and self._selection(control) == selection
                    and self._identity(target) == identity and self.current_target() == target):
                return EditorState(identity, "", selection)
            return None
        text = self._text(control, rich)
        if (text is None or self._selection(control) != selection
                or self._text(control, rich) != text or self._identity(target) != identity
                or self.current_target() != target):
            return None
        external = _external_span(text, selection, rich)
        return EditorState(identity, text, external) if external is not None else None

    def select_all(self, target, caret_stamp, *, is_live):
        """Select the verified contents after the user chooses the whole field."""
        caret = self.read(target, selection_only=True)
        if (caret is None or caret.stamp() != caret_stamp
                or caret.selection[0] != caret.selection[1] or not is_live()):
            return None
        before = self.read(target, identity=caret.identity)
        if before is None or not before.text:
            return None
        control = target[1]
        rich = before.identity[-1] in RICH_EDIT_CLASSES
        length = _units(_message_text(before.text, rich))
        if (_native_span(before.text, before.selection, rich) != caret.selection
                or not is_live() or self.read(target, identity=before.identity) != before or not is_live()
                or self.current_target() != target or self._selection(control) != caret.selection
                or self.current_target() != target):
            return None
        if self._send(control, EM_SETSEL, 0, length) is None:
            return None
        after = self.read(target, identity=before.identity)
        if (after is None or after.selection != (0, _units(before.text)) or after.text != before.text):
            return None
        return after

    def apply(self, target, plan, *, is_live):
        """Replace the verified span on this control only. Never retry an ambiguous send."""
        before = self.read(target, identity=plan.identity)
        if not is_live() or not plan.matches_before(before):
            return False
        control = target[1]
        rich = plan.identity[-1] in RICH_EDIT_CLASSES
        selected = _native_span(before.text, plan.original_selection, rich)
        replacement = _message_text(plan.replacement, rich)
        limit = self._send(control, EM_GETLIMITTEXT)
        if (selected is None or limit is None or not is_live()
                or not plan.matches_before(self.read(target, identity=plan.identity))
                or self.current_target() != target or self._selection(control) != selected
                or self.current_target() != target):
            return False
        original_end = _units(_message_text(before.text, rich))
        removed = 0 if plan.append else selected[1] - selected[0]
        removed_external = 0 if plan.append else plan.original_selection[1] - plan.original_selection[0]
        result_length = _units(before.text) + _units(plan.replacement) - removed_external
        if original_end + _units(replacement) - removed > limit or result_length > MAX_READ_UNITS:
            raise EditCapacityExceeded
        if any(mark in plan.replacement for mark in ("\r", "\n")) and not (
                self.user.GetWindowLongW(control, GWL_STYLE) & ES_MULTILINE):
            raise EditCapacityExceeded
        text = ctypes.create_unicode_buffer(replacement)
        if plan.append:
            offset = selected[1] if plan.at_selection_end else original_end
            at_end = (offset, offset)
            external_end = (plan.replacement_span[0],) * 2
            moved_selection = selected != at_end
            if moved_selection:
                if self._send(control, EM_SETSEL, *at_end) is None:
                    return False
                moved = self.read(target, identity=plan.identity)
                if (moved is None or moved.selection != external_end
                        or fingerprint(moved.text) != plan.original_hash):
                    return False
            if (not is_live() or self.current_target() != target or self._selection(control) != at_end
                    or self.current_target() != target):
                if moved_selection and self.read(target, identity=plan.identity) == moved:
                    self._send(control, EM_SETSEL, *selected)
                return False
        elif (not is_live() or self.current_target() != target or self._selection(control) != selected
              or self.current_target() != target):
            return False
        # A timeout can also mean the control already handled the message.
        # Only readback can confirm the result.
        self._send(control, EM_REPLACESEL, True, ctypes.addressof(text))
        return True

    def restore(self, target, plan, is_live):
        before = self.read(target, identity=plan.identity)
        if not plan.matches_after(before) or not is_live():
            return False
        control = target[1]
        start, end = plan.replacement_span
        rich = plan.identity[-1] in RICH_EDIT_CLASSES
        span = _native_span(before.text, (start, end), rich)
        former = _native_span(before.text, before.selection, rich)
        if span is None or former is None:
            return False
        original_text = "" if plan.append else plan.original
        message_text = _message_text(original_text, rich)
        restored_length = _units(_message_text(before.text, rich)) - (span[1] - span[0]) + _units(message_text)
        limit = self._send(control, EM_GETLIMITTEXT)
        if (limit is None or restored_length > limit or not is_live()
                or not plan.matches_after(self.read(target, identity=plan.identity))
                or self.current_target() != target or self._selection(control) != former
                or self.current_target() != target):
            return False
        if self._send(control, EM_SETSEL, *span) is None:
            return False
        selected = self.read(target, identity=plan.identity)
        if (selected is None or selected.identity != plan.identity or selected.selection != (start, end)
                or fingerprint(selected.text) != plan.result_hash or not is_live()):
            if (selected is not None and selected.identity == plan.identity
                    and selected.selection == (start, end) and fingerprint(selected.text) == plan.result_hash):
                self._send(control, EM_SETSEL, *former)
            return False
        original = ctypes.create_unicode_buffer(message_text)
        if self.current_target() != target or self._selection(control) != span or self.current_target() != target:
            return False
        self._send(control, EM_REPLACESEL, True, ctypes.addressof(original))
        restored = self.read(target, identity=plan.identity)
        return plan.matches_restored(restored, start + _units(original_text))
