"""Read and replace a selection scoped to one focused Windows UI Automation Edit."""

import ctypes
from ctypes import wintypes
from time import monotonic, sleep

from undo_replacement import EditorState, utf16
from windows_edit import EditCapacityExceeded, MAX_READ_UNITS


UIA_VALUE = "uia_value"
UIA_RANGE = "uia_range"
UNDO_READBACK_SECONDS = 0.5
UNDO_READBACK_INTERVAL = 0.025


def range_owned_by_edit(span, pid, key, *, allow_direct_text=False):
    owner = span.GetEnclosingControl()
    if owner is None or owner.ProcessId != pid:
        return False
    if allow_direct_text and owner.ControlTypeName == "TextControl":
        owner = owner.GetParentControl()
    return (owner is not None and owner.ControlTypeName == "EditControl"
            and owner.ProcessId == pid and tuple(owner.GetRuntimeId() or ()) == key)


def matches_value_document(document, value):
    return document in (value, value + "\n")


class UIAEdit:
    def __init__(self, automation, user, current_target):
        self.automation, self.user, self.current_target = automation, user, current_target

    def _pid(self, hwnd):
        pid = wintypes.DWORD()
        return pid.value if self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) else 0

    def _target_pid(self, target):
        if not target or self.current_target() != target:
            return None
        frame, control = target
        pid = self._pid(frame)
        if pid and (frame == control or (self.user.IsChild(frame, control) and self._pid(control) == pid)):
            return pid
        return None

    def _node_key(self, node, pid):
        if (node is None or node.ControlTypeName != "EditControl" or node.ProcessId != pid
                or node.HasKeyboardFocus is not True or node.IsPassword is not False
                or node.IsEnabled is not True or node.IsOffscreen is not False):
            return None
        return tuple(node.GetRuntimeId() or ()) or None

    @staticmethod
    def _compare(left, end, right, other_end):
        # The installed wrapper does not unwrap the range argument for this method.
        return left.textRange.CompareEndpoints(end, right.textRange, other_end)

    def _span(self, whole, selected, value, pid, key, *, allow_direct_text):
        start = self.automation.TextPatternRangeEndpoint.Start
        end = self.automation.TextPatternRangeEndpoint.End
        if (self._compare(whole, start, selected, start) > 0
                or self._compare(selected, start, selected, end) > 0):
            return None
        limit = MAX_READ_UNITS + 2
        document = whole.GetText(limit)
        if not matches_value_document(document, value):
            return None
        terminal = whole
        if self._compare(selected, end, whole, end) > 0:
            # Chromium may return a caret or whole-field selection one virtual
            # endpoint past DocumentRange. Prove the extension has no content
            # except the independently verified optional terminal newline.
            terminal = whole.Clone()
            if (not terminal.MoveEndpointByRange(end, selected, end, waitTime=0)
                    or self._compare(terminal, end, selected, end) != 0
                    or not range_owned_by_edit(terminal, pid, key, allow_direct_text=allow_direct_text)):
                return None
            extended = terminal.GetText(limit)
            if extended not in (document, value + "\n") or not extended.startswith(document):
                return None
            document = extended
        prefix, suffix = terminal.Clone(), terminal.Clone()
        if (not prefix.MoveEndpointByRange(end, selected, start, waitTime=0)
                or not suffix.MoveEndpointByRange(start, selected, end, waitTime=0)
                or self._compare(prefix, end, selected, start) != 0
                or self._compare(suffix, start, selected, end) != 0):
            return None
        before, chosen, after = (part.GetText(limit) for part in (prefix, selected, suffix))
        if before + chosen + after != document:
            return None
        length = len(utf16(value)) // 2
        first = len(utf16(before)) // 2
        last = first + len(utf16(chosen)) // 2
        return min(first, length), min(last, length)

    def _snapshot(self, target, *, identity=None, editor=None, allow_direct_text=False):
        pid = self._target_pid(target)
        if pid is None or (identity is not None and identity[1:3] != (target[0], pid)):
            return None
        auto = self.automation
        node = auto.GetFocusedControl()
        key = self._node_key(node, pid)
        if not key or (identity is not None and identity[3] != key) or (editor and editor != key):
            return None
        value = node.GetPattern(auto.PatternId.ValuePattern)
        pattern = node.GetPattern(auto.PatternId.TextPattern)
        if value is None or value.IsReadOnly is not False or not pattern or not pattern.SupportedTextSelection:
            return None
        whole = pattern.DocumentRange
        ranges = pattern.GetSelection() or []
        if len(ranges) != 1:
            return None
        directly_owned = range_owned_by_edit(whole, pid, key) and range_owned_by_edit(ranges[0], pid, key)
        if not directly_owned and (not allow_direct_text or not all(
                range_owned_by_edit(span, pid, key, allow_direct_text=True) for span in (whole, ranges[0]))):
            return None
        child = node.GetFirstChildControl()
        children = whole.GetChildren()
        if directly_owned and child is None and not children:
            mode = UIA_VALUE
        elif (all(item.ControlTypeName == "TextControl" for item in children)
                and (child is None or child.ControlTypeName == "TextControl")
                and (allow_direct_text or (child is not None and children))):
            mode = UIA_RANGE
        else:
            return None
        found = (mode, target[0], pid, key)
        if identity is not None and identity != found:
            return None
        if not self._current(target, pid, key, value):
            return None
        text = value.Value
        if not isinstance(text, str) or "\0" in text or len(utf16(text)) > MAX_READ_UNITS * 2:
            return None
        allow_direct_text = allow_direct_text and mode == UIA_RANGE
        selection = self._span(whole, ranges[0], text, pid, key, allow_direct_text=allow_direct_text)
        fresh = pattern.GetSelection() or []
        if (selection is None or len(fresh) != 1
                or not range_owned_by_edit(fresh[0], pid, key, allow_direct_text=allow_direct_text)
                or not ranges[0].textRange.Compare(fresh[0].textRange) or value.Value != text
                or not self._current(target, pid, key, value)):
            return None
        return EditorState(found, text, selection), value

    def _current(self, target, pid, key, value):
        return (self._target_pid(target) == pid and self._node_key(self.automation.GetFocusedControl(), pid) == key
                and value.IsReadOnly is False and self.current_target() == target)

    def read(self, target, *, identity=None):
        with self.automation.UIAutomationInitializerInThread(debug=False):
            data = self._snapshot(target, identity=identity)
            return data[0] if data else None

    def read_continuation(self, target, editor):
        with self.automation.UIAutomationInitializerInThread(debug=False):
            data = self._snapshot(target, editor=editor, allow_direct_text=True)
            return data[0] if data else None

    def has_focus(self, target, identity):
        with self.automation.UIAutomationInitializerInThread(debug=False):
            _, frame, pid, key = identity
            if target[0] != frame or self._target_pid(target) != pid:
                return False
            node = self.automation.GetFocusedControl()
            if self._node_key(node, pid) != key:
                return False
            value = node.GetPattern(self.automation.PatternId.ValuePattern)
            return value is not None and self._current(target, pid, key, value)

    def read_after(self, target, identity):
        current = self.current_target()
        # Chromium can move focus from the frame to a renderer child during
        # SetValue. Only read that child if the same frame and process remain.
        if (not current or current[0] != target[0]
                or (current != target and (current[1] == current[0]
                                            or not self.user.IsChild(current[0], current[1])))):
            return None, None
        return current, self.read(current, identity=identity)

    @staticmethod
    def _replace_span(text, span, replacement):
        start, end = span
        data = utf16(text)
        return (data[:start*2] + utf16(replacement) + data[end*2:]).decode("utf-16-le")

    def apply(self, target, plan, *, is_live):
        if plan.identity[0] != UIA_VALUE or not is_live():
            return False
        with self.automation.UIAutomationInitializerInThread(debug=False):
            data = self._snapshot(target, identity=plan.identity)
            if not data or not plan.matches_before(data[0]):
                return False
            state, value = data
            edited = (state.text + plan.replacement if plan.append
                      else self._replace_span(state.text, plan.original_selection, plan.replacement))
            if len(utf16(edited)) > MAX_READ_UNITS * 2:
                if plan.append:
                    raise EditCapacityExceeded
                return False
            if not is_live() or not self._current(target, *plan.identity[2:], value):
                return False
            # The operation can have taken effect even if the provider throws.
            # Its return value cannot establish either success or no change.
            try:
                value.SetValue(edited, waitTime=0)
            except Exception:
                return "uncertain"
            return True

    def restore(self, target, plan, is_live):
        if plan.identity[0] != UIA_VALUE or not is_live():
            return False
        with self.automation.UIAutomationInitializerInThread(debug=False):
            data = self._snapshot(target, identity=plan.identity)
            if not data or not plan.matches_after(data[0]) or not is_live():
                return False
            state, value = data
            original = self._replace_span(state.text, plan.replacement_span, "" if plan.append else plan.original)
            if not self._current(target, *plan.identity[2:], value):
                return False
            try:
                value.SetValue(original, waitTime=0)
            except Exception:
                pass  # Only the independent readback can establish the result.
        end = len(utf16(original)) // 2
        deadline = monotonic() + UNDO_READBACK_SECONDS
        while is_live():
            _, restored = self.read_after(target, plan.identity)
            if plan.matches_restored(restored, end):
                return True
            # A browser can publish the old state briefly after SetValue.
            # Any other state, including a lost binding, stops observation.
            remaining = deadline - monotonic()
            if remaining <= 0 or not plan.matches_after(restored):
                return False
            sleep(min(remaining, UNDO_READBACK_INTERVAL))
        return False
