"""Writeback tests use strict UIA ranges, synthetic text and no system I/O."""
from contextlib import nullcontext
import ctypes
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from ui_fixture import UIFixture
from enhancement import Session, Settings
from ui.contract.py.transport import FakeShell
from ui.web_runtime import WebRuntime
from undo_replacement import EditorState, Replacement, UndoState, utf16
from windows_edit import EditCapacityExceeded, EM_GETLIMITTEXT, EM_REPLACESEL, EM_SETSEL, ES_MULTILINE, WindowsEdit
from windows_paste import CF_UNICODETEXT, WindowsPaste


FRAME, CHILD, OTHER = 501, 502, 503
DRAFT = "中😀 text"
VALUE = f"{DRAFT}\nKeep {DRAFT}\nTail 😀"
CHOSEN = "新😀 line\nSecond"
EXPECTED = f"{DRAFT}\nKeep {CHOSEN}\nTail 😀"


def units(text):
    return len(utf16(text)) // 2


class NativeRange:
    def __init__(self, wrapper):
        self.wrapper = wrapper

    def Compare(self, other):
        return self.wrapper.span == other.wrapper.span

    def CompareEndpoints(self, endpoint, other, other_endpoint):
        left, right = self.wrapper.span[endpoint], other.wrapper.span[other_endpoint]
        return (left > right) - (left < right)


class TextRange:
    def __init__(self, field, start, end):
        self.field, self.span = field, (start, end)
        self.textRange = NativeRange(self)

    def CompareEndpoints(self, endpoint, other, other_endpoint):
        raise TypeError("The native COM argument is required")

    def GetEnclosingControl(self):
        return self.field.range_owner or self.field

    def GetChildren(self):
        return self.field.children

    def GetBoundingRectangles(self):
        return [SimpleNamespace(left=10, top=10, right=90, bottom=28)]

    def GetText(self, limit):
        data = utf16(self.field.document)
        start, end = self.span
        return data[start*2:min(end, start+limit)*2].decode("utf-16-le")

    def Clone(self):
        return TextRange(self.field, *self.span)

    def MoveEndpointByRange(self, endpoint, other, other_endpoint, *, waitTime):
        self.field.case.assertEqual(waitTime, 0)
        points = list(self.span)
        points[endpoint] = other.span[other_endpoint]
        if points[0] > points[1]:
            points[1-endpoint] = points[endpoint]
        self.span = tuple(points)
        return True


class Field:
    ControlTypeName = "EditControl"
    ProcessId = 32
    IsPassword = False
    IsEnabled = True
    IsOffscreen = False
    IsReadOnly = False
    SupportedTextSelection = 1
    range_owner = None
    child = None
    children = ()
    virtual = ""
    ClassName = ""
    AriaRole = "textbox"

    def __init__(self, case, runtime):
        self.case, self.runtime = case, runtime
        self.Value = VALUE
        start = units(f"{DRAFT}\nKeep ")
        self.selection = (start, start+units(DRAFT))
        self.writes = []

    @property
    def document(self):
        return self.Value + self.virtual

    @property
    def HasKeyboardFocus(self):
        return self.case.focused is self

    def GetRuntimeId(self):
        return (9, self.runtime)

    def GetFirstChildControl(self):
        return self.child

    def GetPattern(self, key):
        return self if key in ("value", "text") else None

    @property
    def DocumentRange(self):
        return TextRange(self, 0, units(self.document))

    def GetSelection(self):
        return [TextRange(self, *self.selection)]

    def SetValue(self, text, *, waitTime):
        self.case.assertEqual(waitTime, 0)
        self.writes.append(text)
        self.Value = text
        self.selection = (units(text), units(text))
        self.case.target = (FRAME, CHILD)
        return True


class WritebackTests(TestCase):
    def setUp(self):
        fixture = UIFixture(config={"scenario": "writing"}, portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.target = (FRAME, FRAME)
        self.a, self.b = Field(self, 1), Field(self, 2)
        self.focused = self.a
        self.core.UIA_OK = True
        self.core._native_edit = Mock(return_value=False)
        self.core._selection_target = lambda: self.target
        self.core._readback_pause = Mock()
        self.core._readback_now = iter((0.0, 0.0, 1.1, 1.1, 1.1)).__next__
        self.core._ui_post = Mock()
        self.core.tap_ctrl = Mock(side_effect=AssertionError("Unexpected global input"))
        self.core.log = Mock()
        self.core.user32.GetWindowThreadProcessId.side_effect = self.pid
        self.core.user32.IsChild.side_effect = lambda frame, child: frame == FRAME and child in (CHILD, OTHER)
        self.core.auto = SimpleNamespace(UIAutomationInitializerInThread=lambda **_: nullcontext(),
                                         GetFocusedControl=lambda: self.focused,
                                         PatternId=SimpleNamespace(ValuePattern="value", TextPattern="text"),
                                         TextPatternRangeEndpoint=SimpleNamespace(Start=0, End=1))

    @staticmethod
    def pid(hwnd, destination):
        if destination is not None:
            destination._obj.value = 32 if hwnd in (FRAME, CHILD) else 33
        return 10

    def bound(self):
        return self.core._bind_selection(self.target, None)

    def apply(self, guard):
        report = Mock()
        self.core._apply_choice(DRAFT, CHOSEN, guard.target, validate_editor=guard, report_outcome=report)
        report.assert_called_once()
        return report.call_args.args

    def test_exact_uia_selection_captures_and_writes_without_clipboard(self):
        fallback = Mock(side_effect=AssertionError("Unexpected clipboard fallback"))
        text, guard = self.core._capture_selection(self.target, before_fallback=fallback)
        self.assertEqual(text, DRAFT)
        self.assertEqual(self.apply(guard)[0], "verified")
        fallback.assert_not_called()
        self.core.get_clipboard_text.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.core.log.assert_any_call("writeback stage=capture editor=uia_value code=bound")
        self.core.log.assert_any_call("writeback stage=prepare editor=uia_value code=bound")
        self.core.log.assert_any_call("writeback stage=clipboard editor=uia_value code=unused")
        self.core.log.assert_any_call("writeback stage=write editor=uia_value code=sent")
        self.core.log.assert_any_call("writeback stage=undo editor=uia_value code=prepared")
        self.core.log.assert_any_call("writeback stage=readback editor=uia_value code=verified")

    def test_native_replacement_capacity_is_distinct(self):
        state = EditorState((FRAME, CHILD), VALUE, self.a.selection)
        plan = Replacement.prepare(state, DRAFT, CHOSEN)
        native = Mock(**{"apply.side_effect": EditCapacityExceeded})
        report = Mock()
        with (patch.object(self.core, "_native_edit", return_value=True),
              patch.object(self.core, "_prepare_undo", return_value=plan),
              patch.object(self.core, "_replacement_editor", return_value=native)):
            self.core._apply_choice(DRAFT, CHOSEN, self.target, report_outcome=report)
        self.assertEqual((report.call_args.args[0], report.call_args.kwargs),
                         ("copy_only", {"copied": False, "reason": "capacity"}))
        self.core.set_clipboard_text.assert_not_called()

    def test_failures_distinguish_changed_focus_selection_content_and_unsupported_scope(self):
        guard = self.bound()
        for change, expected in (
                ("focus", "editor_changed"), ("selection", "selection_changed"),
                ("content", "content_changed"), ("rich", "scope_unverified")):
            with self.subTest(change=change):
                self.focused = self.b if change == "focus" else self.a
                selection, text = self.a.selection, self.a.Value
                self.a.selection = (0, units(DRAFT)) if change == "selection" else selection
                self.a.Value += "." if change == "content" else ""
                self.a.range_owner = self.b if change == "rich" else None
                report = Mock()
                binding = self.bound() if change == "rich" else guard
                self.core._apply_choice(DRAFT, CHOSEN, binding.target, validate_editor=binding,
                                        report_outcome=report)
                self.assertEqual(report.call_args.args[0], "copy_only")
                self.assertEqual(report.call_args.kwargs["reason"], expected)
                self.assertEqual(self.a.writes + self.b.writes, [])
                self.core.set_clipboard_text.assert_not_called()
                self.a.selection, self.a.Value = selection, text
                self.a.range_owner = None

    def test_readback_reports_unchanged_or_mismatched_full_text(self):
        for value, expected_kind, expected_reason in (
                (VALUE, "not_replaced", "unchanged"), ("shortened", "unconfirmed", "readback_mismatch")):
            with self.subTest(reason=expected_reason):
                guard = self.bound()
                original_selection = self.a.selection
                self.core._readback_now = iter((0.0, 0.0, 1.1, 1.1, 1.1)).__next__

                def write(_text, *, waitTime):
                    self.a.Value = value
                    self.a.selection = original_selection if value == VALUE else (9, 9)
                    return True

                self.a.SetValue = write
                report = Mock()
                self.core._apply_choice(DRAFT, CHOSEN, guard.target, validate_editor=guard,
                                        report_outcome=report)
                self.assertEqual(report.call_args.args[0], expected_kind)
                self.assertEqual(report.call_args.kwargs["reason"], expected_reason)
                self.a.selection, self.a.Value = original_selection, VALUE

    def test_precise_duplicate_occurrence_with_frame_to_child_readback_and_undo(self):
        guard = self.bound()
        result = self.apply(guard)
        self.assertEqual(result[0], "verified")
        self.assertEqual((self.a.Value, self.b.Value), (EXPECTED, VALUE))
        self.assertEqual(self.a.writes, [EXPECTED])
        self.assertEqual(self.apply(guard)[0], "copy_only")
        self.core.undo_optimization(result[2])
        self.assertEqual(self.a.writes, [EXPECTED, VALUE])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.core.undo_optimization(result[2])
        self.assertEqual(len(self.a.writes), 2)
        self.core.set_clipboard_text.assert_not_called()

    def test_continuation_appends_once_after_a_partial_selection_and_undoes(self):
        continuation = self.core._writeback_state(self.target)
        report = Mock()
        self.core._apply_choice(continuation.text, VALUE + "\n" + CHOSEN, self.target,
                                continuation=continuation, validate_editor=lambda: True, report_outcome=report)

        report.assert_called_once()
        self.assertEqual(report.call_args.args[0], "verified")
        self.assertEqual(self.a.writes, [VALUE + "\n" + CHOSEN])
        self.assertEqual(self.b.Value, VALUE)
        self.core.undo_optimization(report.call_args.args[2])
        self.assertEqual(self.a.writes, [VALUE + "\n" + CHOSEN, VALUE])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.core.set_clipboard_text.assert_not_called()

    def test_continuation_reads_only_the_exact_writable_field_and_ignores_virtual_endpoints(self):
        self.a.virtual = "\n"
        end = units(VALUE)
        for span, expected in (((3, 3), (3, 3)), ((end + 1, end + 1), (end, end)), ((0, end + 1), (0, end))):
            with self.subTest(span=span):
                self.a.selection = span
                field = self.core.continuation_field(self.target, editor=self.a.GetRuntimeId())
                self.assertEqual((field.text, field.selection), (VALUE, expected))
        self.focused = self.b
        self.assertIsNone(self.core.continuation_field(self.target, editor=self.a.GetRuntimeId()))
        for prop, denied in (("IsPassword", True), ("IsReadOnly", True), ("ControlTypeName", "DocumentControl")):
            with self.subTest(prop=prop), patch.object(self.b, prop, denied):
                self.assertIsNone(self.core.continuation_field(self.target, editor=self.b.GetRuntimeId()))
        self.assertEqual(self.a.writes + self.b.writes, [])
        self.core.set_clipboard_text.assert_not_called()

    def test_continuation_can_read_direct_text_child_but_cannot_write_through_it(self):
        child = SimpleNamespace(ControlTypeName="TextControl", ProcessId=self.a.ProcessId,
                                GetParentControl=lambda: self.a)
        self.a.child = self.a.range_owner = child
        field = self.core.continuation_field(self.target, editor=self.a.GetRuntimeId())
        self.assertEqual(field.text, VALUE)
        report = Mock()
        self.core._apply_choice(field.text, field.text + CHOSEN, self.target, continuation=field, report_outcome=report)
        self.assertEqual(report.call_args.args[0], "copy_only")
        self.assertEqual(self.a.writes, [])

    def test_continuation_rejects_changed_editor_selection_content_or_cancel(self):
        field = self.core.continuation_field(self.target, editor=self.a.GetRuntimeId())
        for destination, conditions, live in (
                (self.b, {}, True), (self.a, {"selection": (0, 0)}, True),
                (self.a, {"Value": VALUE + "."}, True), (self.a, {}, False)):
            with self.subTest(conditions=conditions, live=live):
                self.focused = destination
                selection, value = self.a.selection, self.a.Value
                for key, changed in conditions.items():
                    setattr(self.a, key, changed)
                report = Mock()
                self.core._apply_choice(field.text, field.text + CHOSEN, self.target, continuation=field,
                                        validate_editor=lambda: live, report_outcome=report)
                self.assertEqual(report.call_args.args[0], "copy_only")
                self.assertEqual(self.a.writes + self.b.writes, [])
                self.a.selection, self.a.Value = selection, value
        self.core.set_clipboard_text.assert_not_called()

    def test_continuation_product_capacity_refuses_write_and_clipboard(self):
        field = self.core.continuation_field(self.target, editor=self.a.GetRuntimeId())
        report = Mock()
        with patch.object(self.core, "MAX_CHARS", len(VALUE) + len(CHOSEN) - 1):
            self.core._apply_choice(field.text, field.text + CHOSEN, self.target, continuation=field,
                                    validate_editor=lambda: True, report_outcome=report)
        self.assertEqual(report.call_args.args[0], "append_blocked")
        self.assertEqual(self.a.writes, [])
        self.core.set_clipboard_text.assert_not_called()

    def test_same_hwnd_same_text_different_controls_and_edits_never_write(self):
        guard = self.bound()
        self.focused = self.b
        self.assertEqual(self.apply(guard)[0], "copy_only")
        self.focused = self.a
        self.a.Value += " Changed after capture."
        self.assertEqual(self.apply(guard)[0], "copy_only")
        self.assertEqual(self.a.writes + self.b.writes, [])
        self.core.set_clipboard_text.assert_not_called()

    def test_plain_range_must_own_selection_and_have_no_descendants(self):
        for change in ({"range_owner": self.b}, {"child": object()}, {"IsPassword": True}, {"IsReadOnly": True}):
            with self.subTest(change=tuple(change)):
                saved = {key: getattr(self.a, key) for key in change}
                try:
                    vars(self.a).update(change)
                    self.assertEqual(self.apply(self.bound())[0], "copy_only")
                    self.assertEqual(self.a.writes, [])
                    self.core.set_clipboard_text.assert_not_called()
                finally:
                    vars(self.a).update(saved)

    def test_undo_refuses_changed_field_or_focus_after_one_verified_write(self):
        result = self.apply(self.bound())
        self.assertEqual(result[0], "verified")
        self.focused = self.b
        self.core.undo_optimization(result[2])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_refused")
        self.focused = self.a
        self.core.undo_optimization(result[2])
        self.assertEqual(self.a.writes, [EXPECTED])
        self.assertEqual(self.b.writes, [])

    def test_deferred_undo_reads_again_while_the_exact_prior_state_is_still_visible(self):
        result = self.apply(self.bound())
        self.assertEqual(result[0], "verified")
        editor = self.core._uia_replacement_editor()
        read_after = editor.read_after
        observed = []

        def set_value(text, *, waitTime):
            self.assertEqual(waitTime, 0)
            self.a.writes.append(text)

        def read(target, identity):
            if observed:
                self.a.Value = VALUE
                self.a.selection = (units(VALUE),) * 2
            observed.append(self.a.Value)
            return read_after(target, identity)

        self.a.SetValue = set_value
        editor.read_after = read
        with patch.object(self.core, "_uia_replacement_editor", return_value=editor):
            self.core.undo_optimization(result[2])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual(self.a.writes, [EXPECTED, VALUE])
        self.assertEqual(observed, [EXPECTED, VALUE])

    def test_write_never_retries_and_other_process_cannot_verify(self):
        original = self.a.SetValue

        def set_value(value, *, waitTime):
            original(value, waitTime=waitTime)
            self.target = (FRAME, OTHER)
            raise RuntimeError("synthetic-private-text")

        self.a.SetValue = set_value
        result = self.apply(self.bound())
        self.assertEqual(result[0], "unconfirmed")
        self.assertEqual(self.a.writes, [EXPECTED])
        self.assertNotIn("synthetic-private-text", str(self.core.log.call_args_list))
        self.core.set_clipboard_text.assert_not_called()

    def test_repeated_rounds_support_virtual_caret_and_preserve_context(self):
        set_value = self.a.SetValue

        def at_virtual_end(text, *, waitTime):
            set_value(text, waitTime=waitTime)
            self.a.selection = (units(text) + 1,) * 2

        self.a.SetValue = at_virtual_end
        first = self.apply(self.bound())
        self.assertEqual(first[0], "verified")
        self.core.undo_optimization(first[2])
        self.assertEqual(self.a.Value, VALUE)
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.a.virtual = "\n"
        self.a.selection = (0, units(DRAFT))
        second = self.apply(self.bound())
        self.assertEqual(second[0], "verified")
        self.assertEqual(self.a.Value, f"{CHOSEN}\nKeep {DRAFT}\nTail 😀")
        self.assertEqual(self.b.writes, [])

    def test_scope_and_unconfirmed_readback_are_distinct(self):
        guard = self.bound()
        self.a.Value += " synthetic edit"
        self.assertEqual(self.apply(guard)[0], "copy_only")
        self.a.Value = VALUE

        def truncates(text, *, waitTime):
            self.a.writes.append(text)
            self.a.Value = "unexpected"
            self.a.selection = (10, 10)

        self.a.SetValue = truncates
        self.assertEqual(self.apply(self.bound())[0], "unconfirmed")
        self.assertEqual(self.a.writes, [EXPECTED])

    def test_failed_handoff_shows_current_candidate_and_requires_copy_click(self):
        self.core._ui_sink = Mock()
        shell = FakeShell()
        jobs = []
        runtime = WebRuntime(self.core, shell, submit=jobs.append, post=lambda fn: fn(),
                             restore_editor=lambda _: False)
        self.core._ui_post = runtime.dispatch
        shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        session = self.core.new_enhancement_session(DRAFT)
        pending = session.start_initial(session.candidate_ids[0])
        session.finish(pending.ids, CHOSEN)
        runtime._open_picker(DRAFT, None, object(), self.target, session, None, self.bound())
        picker = runtime.picker
        self.assertIs(shell.model("result")["target"]["limits_unknown"], True)
        card = shell.model("result")["candidates"][0]
        runtime._replace(picker, runtime._current_candidates(picker), 0)
        self.assertIsNone(shell.model("result"))
        jobs.pop(0)()
        recovered = shell.model("result")
        toast = shell.model("toast")
        self.assertEqual((recovered["candidates"][0]["candidate_token"], recovered["can_replace"]),
                         (card["candidate_token"], False))
        self.assertEqual((toast["kind"], toast["copied"]), ("copyonly", False))
        self.assertEqual(toast["reason"], "window_unavailable")
        self.assertEqual(self.a.writes, [])
        self.core.set_clipboard_text.assert_not_called()
        self.core.get_clipboard_text.return_value = CHOSEN
        shell.emit("intent", surface_id=runtime.surface_ids["toast"], name="copy", args={})
        self.core.set_clipboard_text.assert_called_once_with(CHOSEN)

    def test_candidate_gesture_checks_selected_revision_and_writes_once_with_undo(self):
        self.core._ui_sink = Mock()
        shell = FakeShell()
        jobs = []
        runtime = WebRuntime(self.core, shell, submit=jobs.append, post=lambda fn: fn())
        self.core._ui_post = runtime.dispatch
        shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        settings = Settings("opencode:gpt-6-luna", "writing", "quick", "")
        session = Session(DRAFT, [settings, settings])
        for key, text in zip(session.candidate_ids, ("Other synthetic candidate", CHOSEN), strict=True):
            pending = session.start_initial(key)
            session.finish(pending.ids, text)
        runtime._open_picker(DRAFT, None, object(), self.target, session, None, self.bound())
        address = runtime.surface_ids["result"]
        card = shell.model("result")["candidates"][1]
        args = dict(index=1, candidate_token=card["candidate_token"], generation_token=card["generation_token"],
                    require_selected=True)

        def gesture(**changes):
            shell.emit("intent", surface_id=address, name="replace", args={**args, **changes})

        gesture()  # The second row has not been selected yet.
        shell.emit("intent", surface_id=address, name="select_candidate", args={"index": 1})
        gesture(candidate_token="stale-candidate")
        gesture(generation_token="stale-generation")
        self.assertEqual(jobs, [])
        self.assertEqual(self.a.writes + self.b.writes, [])
        self.core.set_clipboard_text.assert_not_called()

        gesture()
        gesture()  # The successful request retired this logical surface.
        (write,) = jobs
        jobs.clear()
        write()
        self.assertEqual((self.a.writes, self.b.writes), ([EXPECTED], []))
        self.assertEqual(shell.model("toast")["kind"], "verified")
        shell.emit("intent", surface_id=runtime.surface_ids["toast"], name="undo", args={})
        (undo,) = jobs
        undo()
        self.assertEqual((self.a.Value, self.b.Value), (VALUE, VALUE))
        self.core.set_clipboard_text.assert_not_called()

    def test_committed_candidate_is_only_reported_copied_while_owned(self):
        child = SimpleNamespace(ControlTypeName="TextControl")
        self.a.child, self.a.children = child, [child]
        external = {CF_UNICODETEXT: utf16("other") + b"\0\0"}
        staged_bytes = {CF_UNICODETEXT: utf16(CHOSEN) + b"\0\0"}
        for external_change in (False, True):
            with self.subTest(external_change=external_change):
                clipboard = FakeClipboard()
                transaction = WindowsPaste(clipboard.user, clipboard.kernel)
                self.core._paste_transaction = transaction.stage
                self.core._readback_now = iter((0.0, 0.0, 1.1, 1.1, 1.1)).__next__
                self.core.tap_ctrl = Mock(side_effect=(lambda _: clipboard.publish(external, 44)) if external_change else None)
                report = Mock()
                guard = self.bound()
                self.core._apply_choice(DRAFT, CHOSEN, self.target, validate_editor=guard, report_outcome=report)
                self.assertEqual(report.call_args.args[0], "not_replaced")
                self.assertEqual(report.call_args.kwargs, {"copied": not external_change,
                                                          "reason": "clipboard_changed" if external_change else "unchanged"})
                self.assertEqual(clipboard.contents(), external if external_change else staged_bytes)
                self.core.tap_ctrl.assert_called_once_with(self.core.VK_V)
                self.core.set_clipboard_text.assert_not_called()


class FakeClipboard:
    binary = 15

    def __init__(self):
        self.sequence, self.owner, self.window = 10, 33, 77
        self.open = False
        self.dirty = False
        self.buffer = {}
        self.formats = {}
        self.original = {CF_UNICODETEXT: b"o\x00l\x00d\x00\0\0", self.binary: b"fixture-binary\0"}
        self.publish(self.original, self.owner)
        self.user = SimpleNamespace(
            CreateWindowExW=Mock(return_value=self.window), DestroyWindow=Mock(return_value=True),
            OpenClipboard=Mock(side_effect=self.open_clipboard), CloseClipboard=Mock(side_effect=self.close),
            EmptyClipboard=Mock(side_effect=self.empty), EnumClipboardFormats=Mock(side_effect=self.enumerate),
            GetClipboardFormatNameW=Mock(return_value=False), GetClipboardOwner=Mock(side_effect=lambda: self.owner),
            GetClipboardSequenceNumber=Mock(side_effect=lambda: self.sequence),
            GetClipboardData=Mock(side_effect=lambda fmt: self.formats.get(fmt)),
            SetClipboardData=Mock(side_effect=self.set_data),
        )
        self.kernel = SimpleNamespace(
            GlobalAlloc=Mock(side_effect=lambda flags, size: self.allocate(size)),
            GlobalFree=Mock(side_effect=lambda handle: self.buffer.pop(handle, None)),
            GlobalLock=Mock(side_effect=lambda handle: ctypes.addressof(self.buffer[handle])),
            GlobalUnlock=Mock(), GlobalSize=Mock(side_effect=lambda handle: ctypes.sizeof(self.buffer[handle])),
        )

    def allocate(self, size):
        block = ctypes.create_string_buffer(size)
        pointer = ctypes.addressof(block)
        self.buffer[pointer] = block
        return pointer

    def publish(self, formats, owner):
        assert not self.open
        self.formats = {code: self.allocate(len(data)) for code, data in formats.items()}
        for code, data in formats.items():
            ctypes.memmove(self.formats[code], data, len(data))
        self.owner = owner
        self.sequence += 1

    def contents(self):
        return {code: bytes(self.buffer[handle]) for code, handle in self.formats.items()}

    def open_clipboard(self, _hwnd):
        assert not self.open
        self.open = True
        return True

    def close(self):
        assert self.open
        self.open = False
        if self.dirty:
            self.sequence += 1  # deferred conversion at CloseClipboard
            self.dirty = False
        return True

    def empty(self):
        assert self.open
        self.owner = self.window
        self.formats = {}
        self.sequence += 1
        self.dirty = True
        return True

    def enumerate(self, previous):
        keys = sorted(self.formats)
        return next((code for code in keys if code > previous), 0)

    def set_data(self, fmt, handle):
        assert self.open
        self.formats[fmt] = handle
        self.sequence += 1
        return handle


class NativeContinuationTests(TestCase):
    target = (FRAME, CHILD)
    original = "Line one 😀\r\nLine two"
    suffix = "\r\nContinue here 😀"

    def setUp(self):
        self.text, self.selection = self.original, (4, 8)
        self.identity = (FRAME, CHILD, 32)
        self.capacity, self.style = 100, ES_MULTILINE
        self.edits = []
        self.edit = object.__new__(WindowsEdit)
        self.edit.user = SimpleNamespace(GetWindowLongW=lambda *_args: self.style)
        self.edit.current_target = lambda: self.target
        self.edit._identity = lambda target: self.identity if target == self.target else None
        self.edit._text = lambda _control, _rich: self.text
        self.edit._selection = lambda _control: self.selection
        self.edit._send = self.send

    def send(self, hwnd, message, start=0, end=0):
        self.assertEqual(hwnd, CHILD)
        if message == EM_GETLIMITTEXT:
            return self.capacity
        if message == EM_SETSEL:
            self.selection = (start, end)
            return 0
        self.assertEqual(message, EM_REPLACESEL)
        addition = ctypes.wstring_at(end)
        first, last = self.selection
        data = utf16(self.text)
        self.text = (data[:first*2] + utf16(addition) + data[last*2:]).decode("utf-16-le")
        self.selection = (first + units(addition),) * 2
        self.edits.append((first, last, addition))
        return 0

    def plan(self):
        return Replacement.prepare_append(self.edit.read(self.target), self.suffix)

    def test_native_append_and_undo_preserve_crlf_surrogates_and_original_selection_text(self):
        offset = units(self.text)
        plan = self.plan()
        self.assertTrue(self.edit.apply(self.target, plan, is_live=lambda: True))
        self.assertEqual(self.edits, [(offset, offset, self.suffix)])
        self.assertEqual(self.text, self.original + self.suffix)
        undo = UndoState()
        token = undo.confirm(self.target, plan, self.edit.read(self.target))
        self.assertIsNotNone(token)
        self.assertEqual(undo.undo(token, lambda _plan: self.edit), "undo_restored")
        self.assertEqual(self.edits[-1], (offset, offset + units(self.suffix), ""))
        self.assertEqual(self.text, self.original)

    def test_native_capacity_and_single_line_refusal_keep_text_and_selection(self):
        for capacity, style in ((units(self.original + self.suffix) - 1, ES_MULTILINE), (100, 0)):
            with self.subTest(capacity=capacity, style=style):
                self.capacity, self.style = capacity, style
                with self.assertRaises(EditCapacityExceeded):
                    self.edit.apply(self.target, self.plan(), is_live=lambda: True)
                self.assertEqual((self.text, self.selection, self.edits), (self.original, (4, 8), []))

    def test_native_cancel_after_moving_the_caret_restores_original_selection(self):
        plan = self.plan()
        self.assertFalse(self.edit.apply(self.target, plan, is_live=lambda: self.selection == (4, 8)))
        self.assertEqual((self.text, self.selection, self.edits), (self.original, (4, 8), []))


class ClipboardOwnershipTests(TestCase):
    def setUp(self):
        self.clipboard = FakeClipboard()
        self.transaction = WindowsPaste(self.clipboard.user, self.clipboard.kernel)

    def test_close_sequence_is_adopted_and_uncommitted_bytes_are_restored(self):
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.assertTrue(stage.owned())
            self.assertEqual(self.clipboard.contents(), {CF_UNICODETEXT: utf16(CHOSEN) + b"\0\0"})
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)

    def test_busy_clipboard_does_not_overwrite_original_bytes(self):
        def contention():
            self.clipboard.user.OpenClipboard.side_effect = None
            self.clipboard.user.OpenClipboard.return_value = False
            return True

        with self.transaction.stage(CHOSEN, contention) as stage:
            self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_busy")
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)
        self.clipboard.user.EmptyClipboard.assert_not_called()

    def test_outside_change_before_publication_is_never_overwritten(self):
        external = {CF_UNICODETEXT: utf16("other") + b"\0\0"}

        def changed():
            self.clipboard.publish(external, 44)
            return True

        with self.transaction.stage(CHOSEN, changed) as stage:
            self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_changed")
        self.assertEqual(self.clipboard.contents(), external)
        self.clipboard.user.EmptyClipboard.assert_not_called()

    def test_outside_owner_change_after_staging_is_never_rolled_back(self):
        external = {CF_UNICODETEXT: utf16("other") + b"\0\0"}
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.clipboard.publish(external, 44)
            self.assertFalse(stage.owned())
        self.assertEqual(self.clipboard.contents(), external)
        self.clipboard.user.EmptyClipboard.assert_called_once()

    def test_owner_and_sequence_without_matching_bytes_do_not_authorize_rollback(self):
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            handle = self.clipboard.formats[CF_UNICODETEXT]
            ctypes.memmove(handle, b"\x41\x00", 2)
            self.assertFalse(stage.owned())
        self.clipboard.user.EmptyClipboard.assert_called_once()
