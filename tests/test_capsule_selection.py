"""Focused editor capture through the production capsule and isolated Win32/UIA doubles."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from ui_fixture import UIFixture
from dot_trigger import Context
from ui.contract.py.transport import ContractError, FakeShell, notification, validate_view
from ui.web_runtime import WebRuntime
from undo_replacement import EditorState
from windows_edit import EM_SETSEL, WindowsEdit


class CapsuleFixture(TestCase):
    target = (501, 502)
    identity = (42, 8)
    draft = "Read the selected part."
    anchor = {"monitor": "DISPLAY1", "field_rect": [360, 250, 380, 270], "mode": "field"}

    def setUp(self):
        fixture = UIFixture(config={"scenario": "development", "language": "en"}, portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.log = Mock()
        self.core._capture_app = Mock()
        self.core._run_request = Mock()
        self.core._selection_target = Mock(return_value=self.target)
        self.core.continuation_selection = Mock(return_value=("", ("caret",), True))
        self.core.continuation_field = Mock(return_value=EditorState(("uia_value", 501, 8, self.identity), "", (0, 0)))
        self.core.select_current_field = Mock()
        self.core._restore_focus = Mock(side_effect=AssertionError("Unexpected focus transfer"))
        self.core.tap_ctrl = Mock(side_effect=AssertionError("Unexpected keyboard injection"))
        self.core.get_clipboard_text = Mock(side_effect=AssertionError("Unexpected clipboard access"))
        self.core.run_continuation = Mock(side_effect=AssertionError("Unexpected generation"))
        self.core.continuation_settings = Mock(return_value=SimpleNamespace(model="openai:fixture"))
        self.core.continuation_preferences = Mock(return_value=None)
        self.core.continuation_preferences_enabled = Mock(return_value=False)
        self.core.user32.GetDoubleClickTime.return_value = 500
        self.clock = 400.0
        self.shell = FakeShell()
        context = Context(self.target[0], self.clock, target=self.target, editor=self.identity)
        self.check = Mock(return_value=True)
        matches = Mock(side_effect=lambda sample: self.core._selection_target() == sample.target)
        self.dots = SimpleNamespace(expanded=False, hide_entries=Mock(), matches=matches,
                                    capsule_origin=Mock(return_value=(context, self.check)))
        self.runtime = WebRuntime(self.core, self.shell, submit=lambda fn: fn(), post=lambda fn: fn(),
                                  clock=lambda: self.clock, dots=self.dots)
        self.core._ui_sink = self.runtime.dispatch
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        self.runtime.show_entry(self.anchor, capsule=True)

    def intent(self, name, identifier=None):
        self.shell.emit("intent", surface_id=identifier or self.runtime.surface_ids["capsule"], name=name, args={})

    def select_all(self):
        selected = (self.draft, ("entire field",), True)

        def apply(target, editor, caret, *, is_live):
            self.assertEqual((target, editor, caret), (self.target, self.identity, ("", ("caret",), True)))
            self.assertTrue(is_live())
            self.core.continuation_selection.return_value = selected
            return selected

        self.core.select_current_field.side_effect = apply
        self.intent("select_current_field")

    def test_empty_capsule_manual_choice_never_selects_or_transfers_focus(self):
        self.intent("optimize")
        self.assertEqual(self.shell.model("capsule")["selection_prompt"], "choice")
        self.intent("dismiss")
        self.assertIsNone(self.shell.model("capsule"))
        self.core.select_current_field.assert_not_called()
        self.core._run_request.assert_not_called()
        self.core._restore_focus.assert_not_called()

    def test_explicit_selection_requires_a_fresh_confirmation_and_only_sends_once(self):
        self.intent("optimize")
        choice = self.runtime.surface_ids["capsule"]
        self.select_all()
        confirm = self.runtime.surface_ids["capsule"]
        self.assertNotEqual(choice, confirm)
        self.assertEqual(self.shell.model("capsule")["selection_chars"], len(self.draft))
        self.assertNotIn(self.draft, str(self.shell.model("capsule")))
        self.intent("select_current_field", choice)
        self.intent("optimize_selected_field", confirm)
        self.core._run_request.assert_not_called()
        self.clock += 1
        self.intent("optimize_selected_field", confirm)
        self.intent("optimize_selected_field", confirm)
        self.core.select_current_field.assert_called_once()
        self.core._run_request.assert_called_once()
        self.assertEqual(self.core._run_request.call_args.args[0], self.draft)

    def test_changed_focus_invalidates_choice_before_select_all(self):
        self.intent("optimize")
        self.core._selection_target.return_value = (909, 910)
        self.intent("select_current_field")
        self.assertIsNone(self.shell.model("capsule"))
        self.core.select_current_field.assert_not_called()
        self.core._run_request.assert_not_called()

    def test_same_text_at_different_selection_position_invalidates_confirmation(self):
        self.intent("optimize")
        self.select_all()
        self.core.continuation_selection.return_value = (self.draft, ("different range",), True)
        self.clock += 1
        self.intent("optimize_selected_field")
        self.assertIsNone(self.shell.model("capsule"))
        self.core._run_request.assert_not_called()

    def test_rich_editor_prefills_entire_field_and_is_copy_only(self):
        self.core.continuation_selection.return_value = (self.draft, ("range",), False)
        self.core.continuation_field.return_value = EditorState(
            ("uia_range", 501, 8, self.identity), self.draft, (0, len(self.draft)))
        self.intent("open_continuation")
        model = self.shell.model("review")["continuation"]
        self.assertEqual(model["prefix"], self.draft)
        self.assertTrue(model["from_editor"])
        self.assertFalse(model["can_append"])
        self.core.select_current_field.assert_not_called()
        self.core.run_continuation.assert_not_called()

    def test_continuation_prefills_the_entire_field_for_each_original_selection(self):
        whole = "First line\nContinue from here."
        for span in ((5, 5), (len(whole), len(whole)), (1, 5), (0, len(whole))):
            with self.subTest(span=span):
                chosen = whole[slice(*span)]
                self.core.continuation_selection.return_value = (chosen, ("range",), False)
                self.core.continuation_field.return_value = EditorState(
                    ("uia_value", 501, 8, self.identity), whole, span)
                self.intent("open_continuation")
                try:
                    model = self.shell.model("review")["continuation"]
                    self.assertEqual(model["prefix"], whole)
                    self.assertEqual(model["phase"], "input")
                    self.assertTrue(model["can_append"])
                    self.core.run_continuation.assert_not_called()
                    self.core.set_clipboard_text.assert_not_called()
                    self.core.select_current_field.assert_not_called()
                finally:
                    self.runtime._dismiss_continuation()
                    self.runtime.show_entry(self.anchor, capsule=True)

        self.core.continuation_selection.assert_not_called()

    def ready_continuation(self, original, edited, *, identity=(501, 502, 8)):
        field = EditorState(identity, original, (1, 4))
        self.core.continuation_field.return_value = field
        self.core.continuation_current = Mock(return_value=True)
        self.core.run_continuation = Mock(return_value=" Add a verification step.")
        self.core._apply_choice = Mock()
        self.core._is_visible_shell_window = Mock(return_value=True)
        self.runtime._restore_continuation_editor = Mock(return_value=True)
        self.runtime._activate_continuation = Mock()
        self.intent("open_continuation")
        self.runtime.continuation.window = 445
        self.core.user32.GetForegroundWindow.return_value = 445
        self.continuation_intent("send", prefix=edited)
        return field

    def continuation_intent(self, action, **args):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids["review"], name="continuation_action",
                        args={"action": action, "version": self.runtime.continuation.version, **args})

    def test_manual_suffix_can_be_confirmed_with_model_suffix_at_original_field_end(self):
        field = self.ready_continuation("Read line one.\r\nThen ", "Read line one.\nThen check the result.")
        expected = field.text + "check the result."
        self.assertEqual(self.core.run_continuation.call_args.args[0], expected)
        self.assertEqual(self.shell.model("review")["continuation"]["prefix"], expected)
        self.core._apply_choice.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.continuation_intent("append")
        self.assertEqual(self.core._apply_choice.call_args.args,
                         (field.text, expected + " Add a verification step.", self.target))
        self.assertEqual(self.core._apply_choice.call_args.kwargs["continuation"], field)

    def test_continuation_can_retry_a_refused_clipboard_without_generating_again(self):
        field = self.ready_continuation("Line one.\nLine two.", "Line one.\nLine two.",
                                       identity=("uia_rich", 501, 8, self.identity))
        previous = self.runtime.continuation.version
        self.core._apply_choice.side_effect = lambda *args, report_outcome, **kwargs: report_outcome(
            "copy_only", "Synthetic editor", reason="clipboard_busy")
        self.continuation_intent("append")
        model = self.shell.model("review")["continuation"]
        self.assertEqual((model["status"], model["writeback_reason"], model["can_append"], model["prefix"]),
                         ("clipboard_refused", "clipboard_busy", True, field.text))
        self.continuation_intent("append", version=previous)
        self.assertEqual(self.core._apply_choice.call_count, 1)
        self.core._apply_choice.side_effect = lambda *args, report_outcome, **kwargs: report_outcome(
            "unconfirmed", "Synthetic editor", reason="clipboard_changed")
        self.continuation_intent("append")
        model = self.shell.model("review")["continuation"]
        self.assertEqual((model["status"], model["writeback_reason"], model["can_append"]),
                         ("append_unconfirmed", "clipboard_changed", False))
        self.assertEqual(self.core._apply_choice.call_count, 2)
        self.core.run_continuation.assert_called_once()
        self.core.set_clipboard_text.assert_not_called()

    def test_scoped_rich_continuation_offers_append_and_waits_for_confirmation(self):
        draft = "Original first line.\nCurrent draft."
        field = self.ready_continuation(draft, draft, identity=("uia_rich", 501, 8, self.identity))
        model = self.shell.model("review")["continuation"]
        self.assertTrue(model["can_append"])
        self.assertEqual(model["prefix"], field.text)
        self.core._apply_choice.assert_not_called()
        self.core.select_current_field.assert_not_called()
        self.continuation_intent("append")
        self.core._apply_choice.assert_called_once()
        self.assertEqual(self.core._apply_choice.call_args.kwargs["continuation"], field)

    def test_rewritten_prefix_can_generate_and_copy_but_cannot_append(self):
        self.ready_continuation("Read line one.", "New wording.")
        self.assertFalse(self.shell.model("review")["continuation"]["can_append"])
        self.continuation_intent("append")
        self.core._apply_choice.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.core._selection_target.return_value = (701, 702)
        self.core._clipboard_holds = Mock(return_value=True)
        self.continuation_intent("copy_draft")
        self.core.set_clipboard_text.assert_called_once_with("New wording. Add a verification step.")

    def test_cancelled_continuation_discards_a_late_suffix(self):
        self.core.continuation_current = Mock(return_value=True)
        self.core._apply_choice = Mock()
        self.intent("open_continuation")
        state = self.runtime.continuation
        jobs = []
        self.runtime.submit = jobs.append
        self.core.run_continuation = Mock(return_value=" A late draft.")
        self.runtime._send_continuation(state, "Manual draft.")
        jobs.pop(0)()
        self.runtime._dismiss_continuation()
        jobs.pop(0)()
        self.assertTrue(self.core.run_continuation.call_args.args[-1]())
        self.assertIsNone(self.shell.model("review"))
        self.assertIsNone(self.runtime.continuation_request)
        self.core._apply_choice.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_normal_optimize_sends_only_the_verified_selected_text(self):
        self.core.continuation_selection.return_value = (self.draft, ("range",), False)
        self.intent("optimize")
        self.assertIsNone(self.shell.model("capsule"))
        self.core._run_request.assert_called_once()
        self.assertEqual(self.core._run_request.call_args.args[0], self.draft)
        self.core.select_current_field.assert_not_called()
        self.core.continuation_field.assert_not_called()

    def test_unreadable_field_does_not_open_manual_input(self):
        self.core.continuation_field.return_value = None
        self.intent("open_continuation")
        self.assertIsNone(self.shell.model("review"))
        self.core.run_continuation.assert_not_called()
        self.core.log.assert_any_call("continuation_selection outcome=unverified")

    def test_whitespace_field_preserves_original_whitespace(self):
        self.core.continuation_field.return_value = EditorState(("native",), "  ", (1, 1))
        self.intent("open_continuation")
        self.assertEqual(self.shell.model("review")["continuation"]["prefix"], "  ")
        self.core.run_continuation.assert_not_called()

    def test_verified_empty_field_opens_manual_input(self):
        self.intent("open_continuation")
        model = self.shell.model("review")["continuation"]
        self.assertFalse(model["from_editor"])
        self.assertEqual(model["prefix"], "")
        self.core.continuation_preferences.assert_not_called()
        self.core.log.assert_any_call("continuation_selection outcome=manual_input")

    def test_continuation_capture_exception_does_not_open_manual_input(self):
        self.core.continuation_field.side_effect = ValueError("Synthetic editor detail")
        self.intent("open_continuation")
        self.assertIsNone(self.shell.model("review"))
        self.core.log.assert_any_call(
            "model_failure stage=continuation_selection type=ValueError code=rewrite_error task=continuation")
        self.assertNotIn("Synthetic editor detail", str(self.core.log.call_args_list))


class NativeTextRange:
    def __init__(self, span):
        self.span = span

    @staticmethod
    def _require_native(other):
        if not isinstance(other, NativeTextRange):
            raise TypeError("This COM method requires a native range, not a wrapper")

    def Compare(self, other):
        self._require_native(other)
        return self.span == other.span

    def CompareEndpoints(self, first, other, second):
        self._require_native(other)
        a, b = self.span[first], other.span[second]
        return (a > b) - (a < b)


class TextRange:
    def __init__(self, span, text, rectangles=()):
        self.textRange, self.rectangles = NativeTextRange(span), rectangles
        self.GetText = Mock(return_value=text)

    def CompareEndpoints(self, first, other, second):
        # Reproduce the bundled wrapper's wrong COM argument type.
        return self.textRange.CompareEndpoints(first, other, second)

    def Compare(self, other):
        return self.textRange.Compare(other.textRange)

    def GetBoundingRectangles(self):
        return self.rectangles


class UiaCaptureTests(TestCase):
    target = (133, 144)
    editor = (77, 9)

    def setUp(self):
        fixture = UIFixture(config={"scenario": "development"}, portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.UIA_OK = True
        self.core._selection_target = Mock(return_value=self.target)
        self.core._native_edit = Mock(return_value=False)
        self.core.user32.GetWindowThreadProcessId.side_effect = self._pid
        self.value = SimpleNamespace(IsReadOnly=False, Value="A whole field")
        self.pattern = SimpleNamespace(SupportedTextSelection=True, GetSelection=Mock())
        self.node = SimpleNamespace(ProcessId=8, ControlTypeName="EditControl", IsPassword=False,
                                    IsEnabled=True, IsOffscreen=False, HasKeyboardFocus=True,
                                    GetRuntimeId=lambda: self.editor,
                                    GetPattern=lambda key: self.value if key == "value" else self.pattern)
        self.core.auto = SimpleNamespace(UIAutomationInitializerInThread=lambda **_: nullcontext(),
                                         GetFocusedControl=Mock(return_value=self.node),
                                         PatternId=SimpleNamespace(ValuePattern="value", TextPattern="text"),
                                         TextPatternRangeEndpoint=SimpleNamespace(Start=0, End=1))
        self.bounds = (SimpleNamespace(left=110, top=120, right=220, bottom=145),)

    @staticmethod
    def _pid(_window, pid):
        pid._obj.value = 8
        return 32

    def test_nonempty_range_with_transient_empty_text_is_read_once_more(self):
        selection = TextRange((3, 15), "selected text", self.bounds)
        selection.GetText.side_effect = ["", "selected text"]
        self.pattern.GetSelection.return_value = [selection]
        self.assertEqual(self.core.continuation_selection(self.target, editor=self.editor)[0], "selected text")
        self.assertEqual(selection.GetText.call_count, 2)

    def test_nonempty_empty_text_or_missing_bounds_never_returns_caret(self):
        for rectangles in (self.bounds, ()):
            with self.subTest(bounds=bool(rectangles)):
                selection = TextRange((3, 15), "", rectangles)
                self.pattern.GetSelection.return_value = [selection]
                self.assertIsNone(self.core.continuation_selection(self.target, editor=self.editor))

    def test_caret_can_be_proven_without_reading_text(self):
        caret = TextRange((5, 5), "never read")
        self.pattern.GetSelection.return_value = [caret]
        self.assertEqual(self.core.continuation_selection(self.target, editor=self.editor)[0], "")
        caret.GetText.assert_not_called()

    def test_document_and_wrong_editor_are_never_selected_as_a_field(self):
        caret = TextRange((5, 5), "")
        self.pattern.GetSelection.return_value = [caret]
        self.pattern.DocumentRange = Mock()
        snapshot = self.core.continuation_selection(self.target, editor=self.editor)
        self.node.ControlTypeName = "DocumentControl"
        self.assertIsNone(self.core.select_current_field(self.target, self.editor, snapshot, is_live=lambda: True))
        self.node.ControlTypeName = "EditControl"
        self.assertIsNone(self.core.select_current_field(self.target, (900,), snapshot, is_live=lambda: True))
        self.pattern.DocumentRange.Select.assert_not_called()

    def test_protected_control_is_never_read_even_if_range_claims_text(self):
        self.node.IsPassword = True
        self.assertIsNone(self.core.continuation_selection(self.target, editor=self.editor))
        self.pattern.GetSelection.assert_not_called()

    def test_ui_automation_selects_and_reads_the_scoped_edit_range(self):
        caret = TextRange((5, 5), "")
        field = TextRange((0, 13), "A whole field", self.bounds)
        field.GetEnclosingControl = Mock(return_value=self.node)
        self.pattern.DocumentRange = field
        self.pattern.GetSelection.return_value = [caret]

        def select(**_kwargs):
            self.pattern.GetSelection.return_value = [field]
            return True

        field.Select = Mock(side_effect=select)
        origin = self.core.continuation_selection(self.target, editor=self.editor)
        snapshot = self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True)
        self.assertEqual(snapshot[0], "A whole field")
        self.assertFalse(snapshot[2])
        field.Select.assert_called_once_with(waitTime=0)

    def pending_browser_selection(self, next_range, *, initial_text="A whole field", field_value=None, owner=None):
        self.value.Value = initial_text if field_value is None else field_value
        caret = TextRange((5, 5), "")
        field = TextRange((0, len(initial_text.encode("utf-16-le")) // 2), initial_text, self.bounds)
        field.GetEnclosingControl = Mock(return_value=owner or self.node)
        field.GetChildren = Mock(return_value=[])
        self.pattern.DocumentRange = field
        clock = SimpleNamespace(now=100.0, started=False)
        waits = []

        def sleep(duration):
            waits.append(duration)
            clock.now += duration

        patcher = patch.object(self.core, "time", SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep))
        patcher.start()
        self.addCleanup(patcher.stop)

        def select(**_kwargs):
            clock.started = True
            return True

        def selected():
            if not clock.started or clock.now < 100.015:
                return [caret]
            return [next_range()]

        field.Select = Mock(side_effect=select)
        self.pattern.GetSelection.side_effect = selected
        origin = self.core.continuation_selection(self.target, editor=self.editor)
        return field, origin, waits

    def test_virtual_end_after_async_caret_change_uses_native_ranges(self):
        selected = TextRange((0, 14), "A whole field", self.bounds)
        selected.GetEnclosingControl = Mock(return_value=self.node)
        field, origin, waits = self.pending_browser_selection(lambda: selected)
        before = selected.textRange
        with self.assertRaises(TypeError):
            selected.CompareEndpoints(0, selected, 1)
        self.assertFalse(before.Compare(field.textRange))
        snapshot = self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True)
        self.assertEqual(snapshot[0], "A whole field")
        self.assertEqual(len(waits), 2)
        field.Select.assert_called_once_with(waitTime=0)

    def test_textarea_selection_can_stop_before_a_virtual_newline(self):
        value = "A whole field😀\n"
        selected = TextRange((0, len(value.encode("utf-16-le")) // 2), value, self.bounds)
        selected.GetEnclosingControl = Mock(return_value=self.node)
        field, origin, _waits = self.pending_browser_selection(
            lambda: selected, initial_text=value + "\n", field_value=value)

        self.assertLess(selected.textRange.CompareEndpoints(1, field.textRange, 1), 0)
        snapshot = self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True)
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot[0], value)
        self.assertEqual(self.core.continuation_selection(self.target, editor=self.editor), snapshot)
        field.Select.assert_called_once_with(waitTime=0)

    def test_editable_textbox_with_a_direct_text_owner_selects_once(self):
        owner = SimpleNamespace(ControlTypeName="TextControl", ProcessId=8, GetRuntimeId=lambda: (77, 10),
                                GetParentControl=lambda: self.node)
        selected = TextRange((0, 13), "A whole field", self.bounds)
        selected.GetEnclosingControl = Mock(return_value=owner)
        field, origin, _waits = self.pending_browser_selection(lambda: selected, owner=owner)

        snapshot = self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True)
        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot[0], "A whole field")
        self.assertEqual(self.core.continuation_selection(self.target, editor=self.editor), snapshot)
        field.Select.assert_called_once_with(waitTime=0)

    def test_text_owner_with_a_different_or_non_editor_parent_cannot_select(self):
        for parent in (SimpleNamespace(ControlTypeName="EditControl", ProcessId=8, GetRuntimeId=lambda: (77, 11)),
                       SimpleNamespace(ControlTypeName="TextControl", ProcessId=8, GetRuntimeId=lambda: self.editor)):
            with self.subTest(parent=parent.ControlTypeName):
                owner = SimpleNamespace(ControlTypeName="TextControl", ProcessId=8, GetRuntimeId=lambda: (77, 10),
                                        GetParentControl=lambda: parent)
                field, origin, _waits = self.pending_browser_selection(lambda: None, owner=owner)

                self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True))
                field.Select.assert_not_called()

    def test_document_range_with_extra_content_cannot_select_the_field(self):
        field, origin, _waits = self.pending_browser_selection(
            lambda: None, initial_text="A whole field\nOther text", field_value="A whole field")

        self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True))
        field.Select.assert_not_called()

    def test_first_nonempty_partial_selection_cannot_be_retried(self):
        partial = TextRange((2, 11), "whole", self.bounds)
        partial.GetEnclosingControl = Mock(return_value=self.node)
        full = TextRange((0, 14), "A whole field", self.bounds)
        variants = iter((partial, full))
        field, origin, _waits = self.pending_browser_selection(lambda: next(variants))
        self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True))
        self.assertIs(next(variants), full)
        partial.GetText.assert_not_called()
        field.Select.assert_called_once()

    def test_focus_loss_while_waiting_stops_without_reading_another_selection(self):
        selected = TextRange((0, 14), "A whole field", self.bounds)
        field, origin, waits = self.pending_browser_selection(lambda: selected)

        def is_live():
            return not waits

        self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=is_live))
        self.assertEqual(len(waits), 1)
        selected.GetText.assert_not_called()
        field.Select.assert_called_once()

    def test_unpublished_caret_times_out_without_selecting_twice(self):
        caret = TextRange((5, 5), "")
        field, origin, waits = self.pending_browser_selection(lambda: caret)
        self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True))
        self.assertGreaterEqual(sum(waits), .099)
        self.assertLessEqual(sum(waits), .101)
        field.Select.assert_called_once()

    def test_content_changed_at_virtual_end_cannot_be_confirmed(self):
        selected = TextRange((0, 14), "A whole field", self.bounds)
        selected.GetEnclosingControl = Mock(return_value=self.node)
        field, origin, _waits = self.pending_browser_selection(lambda: selected)
        field.GetText.side_effect = ["A whole field", "A changed field"]
        self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True))
        selected.GetText.assert_not_called()

    def test_full_field_text_limit_rejects_the_utf16_truncation_sentinel(self):
        field, origin, _waits = self.pending_browser_selection(lambda: None, initial_text="😀😀")
        with patch.object(self.core, "MAX_CHARS", 3):
            self.assertIsNone(self.core.select_current_field(self.target, self.editor, origin, is_live=lambda: True))
        field.Select.assert_not_called()


class NativeCaptureTests(TestCase):
    def test_select_all_uses_only_the_original_edit_and_checks_readback(self):
        target, identity = (501, 502), ("native",)
        edit = object.__new__(WindowsEdit)
        caret = EditorState(identity, "", (3, 3))
        before = EditorState(identity, "abc😀", (3, 3))
        full = EditorState(identity, "abc😀", (0, 5))
        edit.read = Mock(side_effect=[caret, before, before, full])
        edit.current_target = Mock(return_value=target)
        edit._identity = Mock(return_value=identity)
        edit._selection = Mock(return_value=caret.selection)
        edit._send = Mock(return_value=0)
        self.assertEqual(edit.select_all(target, caret.stamp(), is_live=lambda: True), full)
        edit._send.assert_called_once_with(target[1], EM_SETSEL, 0, 5)
        edit.read.side_effect = [caret]
        edit._send.reset_mock()
        self.assertIsNone(edit.select_all(target, caret.stamp(), is_live=lambda: False))
        edit._send.assert_not_called()


class CapsuleContractTests(TestCase):
    def test_only_confirmation_exposes_a_count_and_no_intent_carries_text(self):
        base = {"busy": False, "settings": False}
        validate_view("capsule", dict(base, selection_prompt="choice"))
        validate_view("capsule", dict(base, selection_prompt="confirm", selection_chars=7, selection_delay_ms=600))
        for invalid in (dict(base, selection_prompt="confirm"),
                        dict(base, selection_prompt="choice", selection_chars=7),
                        dict(base, selection_prompt="choice", text="draft")):
            with self.assertRaises(ContractError):
                validate_view("capsule", invalid)
        for name in ("select_current_field", "optimize_selected_field"):
            with self.assertRaises(ContractError):
                notification("intent", {"surface_id": "capsule-4", "name": name, "args": {"text": "draft"}},
                             "from_shell")
