"""Exercise native edit dispatch and Win32 spans without touching the desktop."""

import ctypes
from ctypes import wintypes
from unittest import TestCase
from unittest.mock import Mock

from ui_fixture import UIFixture
from undo_replacement import utf16
from windows_edit import (EM_GETLIMITTEXT, EM_GETPASSWORDCHAR, EM_GETSEL, EM_REPLACESEL, EM_SETSEL,
                          ES_MULTILINE, ES_PASSWORD, ES_READONLY, GWL_STYLE, WM_GETTEXT,
                          WM_GETTEXTLENGTH, WindowsEdit)


def units(value):
    return len(utf16(value)) // 2


class NativeField:
    def __init__(self, core, name="RICHEDIT50W", *, standalone=False, external_readback=True):
        self.name = name
        self.rich = name.casefold().startswith("richedit")
        self.hwnd = 502
        self.frame = self.hwnd if standalone else 501
        self.target = self.active = (self.frame, self.hwnd)
        self.logical = "保留 😀\r选中 😀\r末尾" if self.rich else "保留 😀\r\n选中 😀\r\n末尾"
        self.selection = (3, 3)
        self.style = ES_MULTILINE
        self.capacity = 1200
        self.password_char = 0
        self.external_readback = external_readback
        self.messages = []
        self.edits = []
        core._selection_target = lambda: self.active
        core.user32.GetWindowLongW.side_effect = lambda _hwnd, index: self.style if index == GWL_STYLE else 23
        core.user32.GetClassNameW.side_effect = self.class_name
        core.user32.GetWindowThreadProcessId.side_effect = self.window_pid
        core.user32.IsChild.side_effect = lambda frame, control: self.frame == frame != control == self.hwnd
        core.user32.IsWindowEnabled.return_value = True
        core.user32.IsWindowUnicode.return_value = True
        core.user32.IsWindowVisible.return_value = True
        core.kernel32.OpenProcess.return_value = 41
        core.kernel32.GetProcessTimes.return_value = True
        self.core = core
        self.editor = WindowsEdit(core.user32, core.kernel32, core._selection_target)
        self.editor._send = self.send
        core._replacement_editor = Mock(return_value=self.editor)
        core._uia_replacement_editor = Mock(return_value=None)
        core._copy_current_selection = Mock(return_value=None)
        core.tap_ctrl = Mock()
        core.log = Mock()

    def class_name(self, hwnd, buffer, _length):
        if hwnd != self.hwnd:
            return 0
        buffer.value = self.name
        return len(self.name)

    def window_pid(self, hwnd, result):
        if hwnd not in self.target:
            return 0
        if result is not None:
            ctypes.cast(result, ctypes.POINTER(wintypes.DWORD)).contents.value = 8
        return 9

    @property
    def text(self):
        return self.logical.replace("\r", "\r\n") if self.rich else self.logical

    def send(self, hwnd, message, wparam=0, lparam=0):
        if hwnd != self.hwnd:
            raise AssertionError("Unexpected target")
        self.messages.append(message)
        if message == EM_GETPASSWORDCHAR:
            return self.password_char
        if message == EM_GETSEL:
            wintypes.DWORD.from_address(wparam).value, wintypes.DWORD.from_address(lparam).value = self.selection
            first, last = self.selection
            return first | (last << 16)
        if message == WM_GETTEXTLENGTH:
            return units(self.logical)
        if message == WM_GETTEXT:
            native = self.text if self.external_readback else self.logical
            data = utf16(native)[:(wparam - 1) * 2]
            ctypes.memmove(lparam, data + b"\0\0", len(data) + 2)
            return len(data) // 2
        if message == EM_GETLIMITTEXT:
            return self.capacity
        if message == EM_SETSEL:
            self.selection = wparam, lparam
            return 0
        if message == EM_REPLACESEL:
            if not wparam:
                raise AssertionError("The edit must enter the control's undo history")
            added = ctypes.wstring_at(lparam)
            if self.rich:
                added = added.replace("\r\n", "\r")
            first, last = self.selection
            previous = utf16(self.logical)
            self.logical = (previous[:first*2] + utf16(added) + previous[last*2:]).decode("utf-16-le")
            self.selection = (first + units(added),) * 2
            self.edits.append((first, last, added))
            return 0
        raise AssertionError(f"Unexpected message {message}")


class NativeEditorPaths(TestCase):
    def setUp(self):
        fixture = UIFixture()
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core._readback_pause = lambda _: None

    def no_global_input(self):
        self.core.tap_ctrl.assert_not_called()
        self.core._copy_current_selection.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.core._uia_replacement_editor.assert_not_called()

    def test_richedit_select_requires_explicit_choice_and_unchanged_full_text(self):
        field = NativeField(self.core)
        field.selection = (8, 8)
        caret = self.core.continuation_selection(field.target)
        self.assertIsNotNone(caret)
        self.assertEqual(caret[0], "")
        self.assertNotIn(WM_GETTEXT, field.messages)
        self.assertNotIn(EM_SETSEL, field.messages)
        self.assertIsNone(self.core.select_current_field(field.target, (), caret, is_live=lambda: False))
        self.assertNotIn(WM_GETTEXT, field.messages)
        self.assertNotIn(EM_SETSEL, field.messages)

        def mutate_after_read(hwnd, msg, *params):
            result = field.send(hwnd, msg, *params)
            if msg == WM_GETTEXT and field.messages.count(WM_GETTEXT) == 1:
                field.logical += "。"
            return result

        field.editor._send = mutate_after_read
        self.assertIsNone(self.core.select_current_field(field.target, (), caret, is_live=lambda: True))
        self.assertNotIn(EM_SETSEL, field.messages)
        caret = self.core.continuation_selection(field.target)
        selected = self.core.select_current_field(field.target, (), caret, is_live=lambda: True)
        self.assertEqual(selected[0], "保留 😀\r\n选中 😀\r\n末尾。")
        self.assertEqual(field.selection, (0, 15))
        self.assertEqual(field.messages.count(EM_SETSEL), 1)
        self.assertEqual(field.edits, [])
        self.no_global_input()

    def test_richedit_replaces_only_the_selected_occurrence_and_undoes(self):
        for external in (False, True):
            with self.subTest(external_readback=external):
                field = NativeField(self.core, external_readback=external)
                field.selection = (6, 11)
                draft, guard = self.core._capture_selection(field.target)
                self.assertEqual(draft, "选中 😀")
                report = Mock()
                self.assertTrue(self.core._apply_choice(draft, "新 😀\n继续", field.target, validate_editor=guard,
                                                       report_outcome=report))
                self.assertEqual(field.text, "保留 😀\r\n新 😀\r\n继续\r\n末尾")
                self.assertEqual(field.edits, [(6, 11, "新 😀\r继续")])
                verified, _, token = report.call_args.args
                self.assertEqual(verified, "verified")
                self.assertIsNotNone(token)
                self.assertFalse(self.core._apply_choice(draft, "新 😀\n继续", field.target, validate_editor=guard,
                                                        report_outcome=Mock()))
                self.core.undo_optimization(token)
                self.assertEqual(field.text, "保留 😀\r\n选中 😀\r\n末尾")
                self.assertEqual(field.edits, [(6, 11, "新 😀\r继续"), (6, 13, "选中 😀")])
                self.no_global_input()

    def test_richedit_continuation_keeps_selection_text_and_appends_once_at_end(self):
        field = NativeField(self.core, "RichEditD2DPT")
        field.selection = (6, 11)
        state = self.core.continuation_field(field.target)
        self.assertIsNotNone(state)
        self.assertEqual(state.text, "保留 😀\r\n选中 😀\r\n末尾")
        self.assertEqual(state.selected_text(), "选中 😀")
        chosen = state.text + "\n追加 😀"
        report = Mock()
        self.assertTrue(self.core._apply_choice(state.text, chosen, field.target, continuation=state,
                                               report_outcome=report))
        self.assertEqual(field.edits, [(14, 14, "\r追加 😀")])
        self.assertEqual(field.text, "保留 😀\r\n选中 😀\r\n末尾\r\n追加 😀")
        self.assertFalse(self.core._apply_choice(state.text, chosen, field.target, continuation=state,
                                                report_outcome=Mock()))
        self.core.undo_optimization(report.call_args.args[2])
        self.assertEqual(field.text, "保留 😀\r\n选中 😀\r\n末尾")
        self.no_global_input()

    def test_standalone_unicode_edit_uses_the_verified_foreground_control(self):
        field = NativeField(self.core, "Edit", standalone=True)
        field.selection = (7, 12)
        self.assertEqual(self.core._capture_selection(field.target)[0], "选中 😀")
        field.active = (field.frame, 503)
        self.assertIsNone(self.core.continuation_field(field.target))
        self.assertEqual(field.edits, [])
        self.no_global_input()

    def test_voice_inserts_at_selection_end_and_undo_removes_only_the_suffix(self):
        for name, span, physical_end in (("RichEditD2DPT", (6, 11), 11), ("Edit", (7, 12), 12)):
            with self.subTest(editor=name):
                field = NativeField(self.core, name)
                field.selection = span
                original, guard = self.core._capture_selection(field.target)
                report = Mock()
                self.assertTrue(self.core._apply_choice(original, " 附加😀\n第二行", field.target,
                    selection_guard=guard, selection_append=True, report_outcome=report))
                self.assertEqual(field.text, "保留 😀\r\n选中 😀 附加😀\r\n第二行\r\n末尾")
                self.assertEqual(field.edits[0][:2], (physical_end, physical_end))
                self.assertEqual(report.call_args.args[0], "verified")
                self.core.undo_optimization(report.call_args.args[2])
                self.assertEqual(field.text, "保留 😀\r\n选中 😀\r\n末尾")
                self.assertEqual(field.edits[1][2], "")
                self.no_global_input()

    def test_voice_capacity_refuses_before_moving_native_selection(self):
        field = NativeField(self.core, "RichEditD2DPT")
        field.selection = (6, 11)
        field.capacity = units(field.logical)
        original, guard = self.core._capture_selection(field.target)
        report = Mock()
        self.assertFalse(self.core._apply_choice(original, " extra", field.target, selection_guard=guard,
                         selection_append=True, report_outcome=report))
        self.assertNotIn(EM_SETSEL, field.messages)
        self.assertEqual(field.edits, [])
        self.assertEqual(report.call_args.args[0], "append_blocked")
        self.assertEqual(report.call_args.kwargs["reason"], "capacity")
        self.no_global_input()

    def test_read_only_password_and_masked_richedit_never_read_text(self):
        for style, mask in ((ES_READONLY, 0), (ES_PASSWORD, 0), (ES_MULTILINE, ord("*"))):
            with self.subTest(style=style, mask=mask):
                field = NativeField(self.core)
                field.style, field.password_char = style, mask
                self.assertIsNone(self.core.continuation_selection(field.target))
                self.assertIsNone(self.core.continuation_field(field.target))
                self.assertNotIn(WM_GETTEXT, field.messages)
                self.assertNotIn(EM_SETSEL, field.messages)
                self.assertEqual(field.edits, [])
                self.no_global_input()

    def test_document_does_not_enter_the_native_adapter(self):
        for name in ("Document", "_WwG", "RichEditUnknown"):
            with self.subTest(name=name):
                field = NativeField(self.core, name)
                self.assertFalse(self.core._native_edit(field.target))
                self.assertIsNone(self.core.continuation_field(field.target))
                self.assertEqual(field.messages, [])

    def test_richedit_selected_trailing_break_is_external_crlf(self):
        field = NativeField(self.core)
        field.logical += "\r"
        field.selection = (12, 15)
        draft, guard = self.core._capture_selection(field.target)
        self.assertEqual(draft, "末尾\r\n")
        result = Mock()
        self.assertTrue(self.core._apply_choice(draft, "收尾\n", field.target, validate_editor=guard,
                                               report_outcome=result))
        self.assertEqual(field.text, "保留 😀\r\n选中 😀\r\n收尾\r\n")
        self.assertEqual(field.edits, [(12, 15, "收尾\r")])
        self.core.undo_optimization(result.call_args.args[2])
        self.assertEqual(field.text, "保留 😀\r\n选中 😀\r\n末尾\r\n")
        self.no_global_input()

    def test_richedit_invalid_surrogate_boundaries_and_objects_cannot_bind(self):
        for text, selection in (("😀 x", (1, 1)), ("A\ufffcB", (0, 3))):
            with self.subTest(selection=selection):
                field = NativeField(self.core)
                field.logical, field.selection = text, selection
                self.assertIsNone(self.core.continuation_field(field.target))
                self.assertIsNone(self.core._capture_selection(field.target)[0])
                self.assertEqual(field.edits, [])
                self.no_global_input()

    def test_same_frame_focus_selection_and_content_changes_refuse_native_write(self):
        for change in ("focus", "selection", "content"):
            with self.subTest(change=change):
                field = NativeField(self.core)
                field.selection = (6, 11)
                draft, guard = self.core._capture_selection(field.target)
                if change == "focus":
                    field.active = (field.frame, 503)
                if change == "selection":
                    field.selection = (6, 6)
                if change == "content":
                    field.logical += "\r另一段"
                report = Mock()
                self.assertFalse(self.core._apply_choice(draft, "新的合成结果", field.target, validate_editor=guard,
                                                        report_outcome=report))
                self.assertEqual(report.call_args.args[0], "copy_only")
                self.assertEqual(field.edits, [])
                self.no_global_input()

    def test_richedit_ambiguous_send_uses_readback_without_retrying(self):
        field = NativeField(self.core)
        field.selection = (6, 11)
        draft, guard = self.core._capture_selection(field.target)

        def delivered_before_timeout(hwnd, msg, *params):
            result = field.send(hwnd, msg, *params)
            return None if msg == EM_REPLACESEL else result

        field.editor._send = delivered_before_timeout
        report = Mock()
        self.assertTrue(self.core._apply_choice(draft, "改写", field.target, validate_editor=guard,
                                               report_outcome=report))
        self.assertEqual(report.call_args.args[0], "verified")
        self.assertEqual(field.edits, [(6, 11, "改写")])
        field.capacity = 11
        self.core.undo_optimization(report.call_args.args[2])
        self.assertEqual(field.messages.count(EM_REPLACESEL), 1)
        self.assertNotIn(EM_SETSEL, field.messages)
        self.assertEqual(field.text, "保留 😀\r\n改写\r\n末尾")
        self.no_global_input()
