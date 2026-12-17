"""Writeback tests use strict UIA ranges, synthetic text and no system I/O."""
from contextlib import contextmanager, nullcontext
import ctypes
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from ui_fixture import UIFixture
from enhancement import Session, Settings
from ui.contract.py.transport import FakeShell
from ui.web_runtime import WebRuntime
from dot_trigger import NativeContext
from undo_replacement import EditorState, Replacement, UndoState, utf16
from windows_edit import EditCapacityExceeded, EM_GETLIMITTEXT, EM_REPLACESEL, EM_SETSEL, ES_MULTILINE, WindowsEdit
from windows_paste import CF_UNICODETEXT, ClipboardStageError, WindowsPaste


FRAME, CHILD, OTHER = 501, 502, 503
DRAFT = "中😀 text"
VALUE = f"{DRAFT}\nKeep {DRAFT}\nTail 😀"
CHOSEN = "新😀 line\nSecond"
EXPECTED = f"{DRAFT}\nKeep {CHOSEN}\nTail 😀"
CHROMIUM_FORMATS = {
    0xC101: "HTML Format",
    0xC102: "Chromium Web Custom MIME Data Format",
    0xC103: "Chromium internal source RFH token",
    0xC104: "Chromium internal source URL",
}
CHROMIUM_BYTES = {
    0xC101: b"synthetic html\0",
    0xC102: b"\xff\x00\x80\x01\x00",
    0xC103: b"\x00\x99\x00\x13",
    0xC104: b"\x80\x00\xfe\x00",
}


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
        if self.span == (0, units(self.field.document)) and self.field.whole_owner is not None:
            return self.field.whole_owner
        return self.field.range_owner or self.field

    def GetChildren(self):
        return self.field.children

    def GetAttributeValue(self, _attribute):
        return self.field.IsReadOnly

    def GetBoundingRectangles(self):
        return [SimpleNamespace(left=10, top=10, right=90, bottom=28)]

    def GetText(self, limit):
        data = utf16(self.field.document)
        start, end = self.span
        return data[start*2:min(end, start+limit)*2].decode("utf-16-le")

    def Clone(self):
        return type(self)(self.field, *self.span)

    def MoveEndpointByRange(self, endpoint, other, other_endpoint, *, waitTime):
        self.field.case.assertEqual(waitTime, 0)
        points = list(self.span)
        points[endpoint] = other.span[other_endpoint]
        if points[0] > points[1]:
            points[1-endpoint] = points[endpoint]
        self.span = tuple(points)
        return True

    def MoveEndpointByUnit(self, endpoint, unit, count, *, waitTime):
        self.field.case.assertEqual((unit, waitTime), (0, 0))
        boundaries = [units(self.field.document[:index]) for index in range(len(self.field.document) + 1)]
        initial = boundaries.index(self.span[endpoint])
        current = min(max(initial + count, 0), len(boundaries) - 1)
        return current - initial if self.MoveEndpointByRange(
            endpoint, TextRange(self.field, boundaries[current], boundaries[current]), endpoint, waitTime=0) else 0

    def Select(self, *, waitTime):
        self.field.case.assertEqual(waitTime, 0)
        self.field.selections.append(self.span)
        self.field.selection = self.span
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
    whole_owner = None
    child = None
    children = ()
    virtual = ""
    ClassName = ""
    AriaRole = "textbox"
    FrameworkId = ""
    AriaProperties = ""
    range_type = TextRange

    def __init__(self, case, runtime):
        self.case, self.runtime = case, runtime
        self.Value = VALUE
        start = units(f"{DRAFT}\nKeep ")
        self.selection = (start, start+units(DRAFT))
        self.writes = []
        self.selections = []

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
        return self if key == "text" or (key == "value" and self.ControlTypeName == "EditControl") else None

    @property
    def DocumentRange(self):
        return self.range_type(self, 0, units(self.document))

    def GetSelection(self):
        return [TextRange(self, *self.selection)]

    def SetValue(self, text, *, waitTime):
        self.case.assertEqual(waitTime, 0)
        self.writes.append(text)
        self.Value = text
        self.selection = (units(text), units(text))
        self.case.target = (FRAME, CHILD)
        return True


class EdgePublishedRange(TextRange):
    def MoveEndpointByUnit(self, endpoint, unit, count, *, waitTime):
        if self.span[endpoint] > units(self.field.document):
            # A move from Chromium's virtual caret can keep its virtual end.
            points = list(self.span)
            points[endpoint] = units(self.field.document)
            self.span = tuple(points)
        return super().MoveEndpointByUnit(endpoint, unit, count, waitTime=waitTime)


class EdgeParagraphRange(TextRange):
    """A fractional endpoint represents Edge's second position before the same LF."""
    def GetText(self, limit):
        return TextRange(self.field, *map(int, self.span)).GetText(limit)

    def GetEnclosingControl(self):
        start, end = map(int, self.span)
        offset = 0
        for line, leaf in zip(self.field.Value.split("\n"), self.field.paragraph_leaves, strict=True):
            limit = offset + units(line)
            if offset <= start <= end <= limit:
                if self.span[1] != end and self.field.alias_owner is not None:
                    return self.field.alias_owner
                return leaf
            offset = limit + 1
        return self.field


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
        self.core.user32.GetAsyncKeyState.return_value = 0
        self.core.user32.GetWindowThreadProcessId.side_effect = self.pid
        self.core.user32.IsChild.side_effect = lambda frame, child: frame == FRAME and child in (CHILD, OTHER)
        self.core.auto = SimpleNamespace(UIAutomationInitializerInThread=lambda **_: nullcontext(),
                                         GetFocusedControl=lambda: self.focused,
                                         PatternId=SimpleNamespace(ValuePattern="value", TextPattern="text"),
                                         TextAttributeId=SimpleNamespace(IsReadOnlyAttribute=1),
                                         TextUnit=SimpleNamespace(Character=0),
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

    def rich_field(self, family):
        field = self.a
        field.FrameworkId = "Chrome"
        field.AriaProperties = "expanded=false;multiline=true;multiselectable=false;required=false;hasactions=false"
        if family == "group":
            field.ControlTypeName, field.AriaRole = "GroupControl", "group"
        child = SimpleNamespace(ControlTypeName="TextControl", ProcessId=field.ProcessId, IsPassword=False,
                                GetRuntimeId=lambda: (9, 10), GetParentControl=lambda: field,
                                GetFirstChildControl=lambda: None, GetNextSiblingControl=lambda: None)
        field.child = field.range_owner = child
        return field

    def paragraph_field(self, family, count=2):
        field = self.rich_field(family)
        leaves = [SimpleNamespace(**vars(field.child)) for _ in range(count)]

        def paragraph(identity, leaf):
            parent = SimpleNamespace(ControlTypeName="GroupControl", ProcessId=field.ProcessId, IsPassword=False,
                                     FrameworkId="Chrome", AriaRole="group", AriaProperties="multiline=false",
                                     IsKeyboardFocusable=False, HasKeyboardFocus=False,
                                     GetRuntimeId=lambda: (9, identity), GetParentControl=lambda: field,
                                     GetFirstChildControl=lambda: leaf, GetNextSiblingControl=lambda: None)
            leaf.GetParentControl = lambda: parent
            return parent

        for index, leaf in enumerate(leaves):
            leaf.GetRuntimeId = lambda index=index: (9, 20 + index)
        groups = tuple(paragraph(11 + index, leaf) for index, leaf in enumerate(leaves))
        for current, following in zip(groups, groups[1:]):
            current.GetNextSiblingControl = lambda following=following: following
        field.child, field.children, field.range_owner, field.whole_owner = groups[0], groups, leaves[1], field
        field.paragraph_leaves = leaves
        return field, groups[1]

    def edge_middle_paragraph(self, *, trailing=""):
        field, _ = self.paragraph_field("textbox", 3)
        self.focused = field
        self.core._readback_now = iter((0.0, 0.0, 1.1, 1.1, 1.1)).__next__
        choice = "Fresh 😀 sample"
        field.Value = original = f"{choice}\n{DRAFT}{trailing}\n{choice}"
        start = units(choice + "\n")
        field.selection = (start, start + units(DRAFT))
        field.range_type = EdgeParagraphRange
        field.alias_owner = None

        def selected():
            start, end = field.selection
            return [EdgeParagraphRange(field, start, end + .5 if start < end else end)]

        field.GetSelection = selected
        clipboard, writes = self.install_rich_paste()
        report = Mock()
        self.core._apply_choice(DRAFT, choice, self.target, validate_editor=self.bound(), report_outcome=report)
        self.assertEqual(report.call_args.args[0], "verified")
        return field, original, choice, report.call_args.args[2], clipboard, writes

    def install_rich_paste(self):
        clipboard = FakeClipboard()

        @contextmanager
        def stage(text, check):
            transaction = WindowsPaste(clipboard.user, clipboard.kernel)
            with transaction.stage(text, check) as staged:
                if staged is None and transaction.failure:
                    raise ClipboardStageError(transaction.failure)
                yield staged

        self.core._paste_transaction = stage
        writes = []

        def paste(key):
            self.assertEqual(key, self.core.VK_V)
            field = self.focused
            payload = clipboard.contents()[CF_UNICODETEXT][:-2].decode("utf-16-le")
            start, end = field.selection
            before = utf16(field.Value)
            field.Value = (before[:start * 2] + utf16(payload) + before[end * 2:]).decode("utf-16-le")
            field.selection = (start + units(payload),) * 2
            writes.append(payload)

        self.core.tap_ctrl = Mock(side_effect=paste)
        return clipboard, writes

    def emulate_edge_selection(self, field, *, alias=True, publication_lag=0.0):
        clock = SimpleNamespace(now=0.0, pending=None)
        self.enterContext(patch("windows_uia_edit.monotonic", side_effect=lambda: clock.now))

        def sleep(interval):
            clock.now += interval

        self.enterContext(patch("windows_uia_edit.sleep", side_effect=sleep))

        def selected():
            if clock.pending and clock.pending[0] <= clock.now:
                _, field.selection = clock.pending
                clock.pending = None
            start, end = field.selection
            if alias and end == units(field.document):
                start += start == end
                end += 1
            return [EdgePublishedRange(field, start, end)]

        field.GetSelection = selected
        original_select = TextRange.Select

        def select(span, *, waitTime):
            if span.span[1] > units(field.document):
                # Edge can accept Select but leave the DOM caret unchanged.
                field.selections.append(span.span)
                return True
            if publication_lag:
                field.selections.append(span.span)
                clock.pending = clock.now + publication_lag, span.span
                return True
            return original_select(span, waitTime=waitTime)

        self.enterContext(patch.object(TextRange, "Select", select))

    def test_chromium_textbox_captures_pastes_only_the_verified_occurrence_and_undoes(self):
        field = self.rich_field("textbox")
        clipboard, writes = self.install_rich_paste()
        text, guard = self.core._capture_selection(self.target, before_fallback=lambda: self.fail("clipboard fallback"))
        self.assertEqual(text, DRAFT)
        result = self.apply(guard)
        self.assertEqual((result[0], field.Value, self.b.Value, writes), ("verified", EXPECTED, VALUE, [CHOSEN]))
        self.assertEqual(self.apply(guard)[0], "copy_only")
        self.core.undo_optimization(result[2])
        self.assertEqual((field.Value, self.b.Value, writes), (VALUE, VALUE, [CHOSEN, DRAFT]))
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual(field.writes, [])  # SetValue can discard markup and skip input handlers.
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_bare_chromium_editable_requires_an_explicit_whole_field_selection(self):
        field = self.rich_field("group")
        field.selection = (4, 4)
        editor = field.GetRuntimeId()
        with patch.object(TextRange, "GetText", side_effect=AssertionError("caret prompt must be text-free")):
            caret = self.core.continuation_selection(self.target, editor=editor)
        self.assertIsNotNone(caret)
        self.assertEqual((caret[0], field.selections), ("", []))
        self.assertIsNone(self.core.select_current_field(self.target, editor, caret, is_live=lambda: False))
        self.assertEqual(field.selections, [])
        snapshot = self.core.select_current_field(self.target, editor, caret, is_live=lambda: True)
        self.assertEqual(snapshot[0], VALUE)
        self.assertEqual(field.selections, [(0, units(VALUE))])
        self.assertEqual(self.core.continuation_selection(self.target, editor=editor), snapshot)

    def test_voice_inserts_just_after_the_original_selection_in_a_plain_field(self):
        expected = f"{DRAFT}\nKeep {DRAFT} plus 😀\nTail 😀"
        guard = self.bound()
        report = Mock()
        self.core._apply_choice(DRAFT, " plus 😀", self.target, selection_guard=guard,
                                selection_append=True, report_outcome=report)
        self.assertEqual((self.a.writes, self.b.writes), ([expected], []))
        self.assertEqual(report.call_args.args[0], "verified")
        self.core.undo_optimization(report.call_args.args[2])
        self.assertEqual(self.a.writes, [expected, VALUE])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.core.set_clipboard_text.assert_not_called()
        self.core.record_history.assert_not_called()

    def test_voice_pastes_and_undoes_only_the_suffix_in_a_rich_field(self):
        field = self.rich_field("group")
        clipboard, paste = self.install_rich_paste()
        suffix = " plus 😀"
        end = field.selection[1]
        guard = self.bound()
        report = Mock()

        def delete(key, _scan, flags, _extra):
            self.assertEqual(key, self.core.VK_DELETE)
            if flags:
                return
            start, stop = field.selection
            self.assertEqual((start, stop), (end, end + units(suffix)))
            source = utf16(field.Value)
            field.Value = (source[:start * 2] + source[stop * 2:]).decode("utf-16-le")
            field.selection = (start, start)

        self.core.user32.keybd_event.side_effect = delete
        self.core._apply_choice(DRAFT, suffix, self.target, selection_guard=guard,
                                selection_append=True, report_outcome=report)
        self.assertEqual((field.Value, self.b.Value, paste), (f"{DRAFT}\nKeep {DRAFT}{suffix}\nTail 😀", VALUE, [suffix]))
        self.assertEqual(report.call_args.args[0], "verified")
        self.assertEqual(clipboard.contents(), clipboard.original)
        self.core.undo_optimization(report.call_args.args[2])
        self.assertEqual((field.Value, self.b.Value, field.writes), (VALUE, VALUE, []))
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_voice_rich_refusal_does_not_export_the_transcript(self):
        field = self.rich_field("textbox")
        clipboard, _ = self.install_rich_paste()
        self.core.tap_ctrl = Mock()
        report = Mock()
        self.core._apply_choice(DRAFT, " transcript", self.target, selection_guard=self.bound(),
                                selection_append=True, report_outcome=report)
        self.assertEqual((field.Value, self.b.Value), (VALUE, VALUE))
        self.assertEqual(report.call_args.args[0], "not_replaced")
        self.assertFalse(report.call_args.kwargs["copied"])
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_voice_rich_inconclusive_delivery_never_retries_or_offers_undo(self):
        field = self.rich_field("textbox")
        clipboard, _ = self.install_rich_paste()
        suffix = " transcript"

        def queued(_key):
            self.focused = self.b
            raise RuntimeError("synthetic input interruption")

        self.core.tap_ctrl = Mock(side_effect=queued)
        report = Mock()
        self.core._apply_choice(DRAFT, suffix, self.target, selection_guard=self.bound(),
                                selection_append=True, report_outcome=report)
        self.core.tap_ctrl.assert_called_once_with(self.core.VK_V)
        self.assertEqual((field.Value, self.b.Value), (VALUE, VALUE))
        self.assertEqual(report.call_args.args[0], "unconfirmed")
        self.assertEqual(len(report.call_args.args), 2)
        self.assertEqual(report.call_args.kwargs["reason"], "clipboard_staged")
        self.assertEqual(clipboard.contents()[CF_UNICODETEXT], utf16(suffix) + b"\0\0")

    def test_chromium_rich_continuation_reads_full_context_and_pastes_only_confirmed_suffix(self):
        field = self.rich_field("textbox")
        _clipboard, writes = self.install_rich_paste()
        report = Mock()
        source = self.core.continuation_field(self.target, editor=field.GetRuntimeId())
        self.assertEqual((source.text, source.selected_text()), (VALUE, DRAFT))
        self.assertEqual(field.selections, [])
        self.core._apply_choice(VALUE, VALUE + " Continue.", self.target, continuation=source,
                                report_outcome=report)
        self.assertEqual((report.call_args.args[0], field.Value, self.b.Value, writes),
                         ("verified", VALUE + " Continue.", VALUE, [" Continue."]))
        self.assertEqual(field.selections, [(units(VALUE), units(VALUE))])

    def test_edge_append_accepts_only_the_proven_virtual_terminal_caret(self):
        field = self.rich_field("group")
        self.emulate_edge_selection(field)
        clipboard, writes = self.install_rich_paste()
        source = self.core.continuation_field(self.target, editor=field.GetRuntimeId())
        report = Mock()
        self.core._apply_choice(VALUE, VALUE + " End.", self.target, continuation=source, report_outcome=report)
        self.assertEqual((report.call_args.args[0], field.Value, self.b.Value, writes),
                         ("verified", VALUE + " End.", VALUE, [" End."]))
        self.assertEqual(field.selections, [(units(VALUE), units(VALUE))])
        self.assertEqual(clipboard.contents(), clipboard.original)

        token = report.call_args.args[2]

        def delete(key, _scan, flags, _extra):
            self.assertEqual(key, self.core.VK_DELETE)
            if flags == 0:
                offset = units(VALUE)
                self.assertEqual(field.selection, (offset, units(VALUE + " End.")))
                field.Value, field.selection = VALUE, (offset, offset)

        self.core.user32.keybd_event.side_effect = delete
        self.core.undo_optimization(token)
        self.assertEqual((field.Value, self.b.Value, writes), (VALUE, VALUE, [" End."]))
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual(self.core.user32.keybd_event.call_count, 2)

    def test_edge_undo_builds_the_exact_terminal_occurrence_from_document_range(self):
        field = self.rich_field("textbox")
        field.Value = text = f"{CHOSEN} | 😀 | {DRAFT}"
        field.selection = units(text.removesuffix(DRAFT)), units(text)
        self.emulate_edge_selection(field)
        clipboard, writes = self.install_rich_paste()
        result = self.apply(self.bound())
        self.assertEqual(result[0], "verified")
        self.core.undo_optimization(result[2])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual((field.Value, self.b.Value, writes), (text, VALUE, [CHOSEN, DRAFT]))
        self.assertEqual(field.selections, [(units(text.removesuffix(DRAFT)), units(text.removesuffix(DRAFT) + CHOSEN))])
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_rich_edge_paste_and_undo_preserve_all_registered_clipboard_bytes(self):
        field = self.rich_field("textbox")
        clipboard, writes = self.install_rich_paste()
        clipboard.names.update(CHROMIUM_FORMATS)
        original = {**clipboard.original, **CHROMIUM_BYTES}
        clipboard.publish(original, clipboard.owner)
        result = self.apply(self.bound())
        self.assertEqual((result[0], field.Value, self.b.Value, writes), ("verified", EXPECTED, VALUE, [CHOSEN]))
        self.assertEqual(clipboard.contents(), original)
        self.core.undo_optimization(result[2])
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual((field.Value, self.b.Value, writes), (VALUE, VALUE, [CHOSEN, DRAFT]))
        self.assertEqual(clipboard.contents(), original)

    def test_edge_undo_waits_for_lagged_but_exact_selection_and_sends_once(self):
        field = self.rich_field("textbox")
        self.emulate_edge_selection(field, alias=False, publication_lag=.18)
        _clipboard, writes = self.install_rich_paste()
        result = self.apply(self.bound())
        self.assertEqual(result[0], "verified")
        self.core.undo_optimization(result[2])
        self.assertEqual((field.Value, writes), (VALUE, [CHOSEN, DRAFT]))
        self.assertEqual(len(field.selections), 1)

    def test_edge_paragraph_undo_restores_only_the_aliased_middle_range(self):
        field, original, choice, token, clipboard, writes = self.edge_middle_paragraph()
        self.core.undo_optimization(token)
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_restored")
        self.assertEqual((field.Value, self.b.Value, writes), (original, VALUE, [choice, DRAFT]))
        self.assertEqual(len(field.selections), 1)
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_edge_paragraph_unsent_undo_restores_the_previous_caret(self):
        field, _original, choice, token, clipboard, writes = self.edge_middle_paragraph()
        current, caret = field.Value, field.selection
        staged = Mock()

        @contextmanager
        def cancelled(_text, check):
            self.assertTrue(check())
            staged()
            yield None

        self.core._paste_transaction = cancelled
        self.core.undo_optimization(token)
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_refused")
        self.assertEqual((field.Value, field.selection, writes), (current, caret, [choice]))
        staged.assert_called_once()
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_edge_paragraph_undo_refuses_unverified_aliases_and_stale_selection(self):
        for change in ("nonboundary", "same_leaf_lf", "nonempty_gap", "different_leaf", "different_start",
                       "read_only", "focus", "text", "selection"):
            with self.subTest(change=change):
                field, _original, choice, token, clipboard, writes = self.edge_middle_paragraph(
                    trailing=" remains" if change == "nonboundary" else "")
                current = field.Value
                last = field.selection[1]
                expected = last - units(choice), last
                select = EdgeParagraphRange.Select
                owner = EdgeParagraphRange.GetEnclosingControl
                read = EdgeParagraphRange.GetText
                attribute = EdgeParagraphRange.GetAttributeValue
                prior_moves = len(field.selections)

                def move(span, *, waitTime):
                    selected = select(span, waitTime=waitTime)
                    if change == "focus":
                        self.focused = self.b
                    elif change == "text":
                        field.Value = "A " + field.Value
                    elif change == "selection":
                        field.selection = (0, 0)
                    return selected

                def enclosing(span):
                    if change == "same_leaf_lf" and span.span == (expected[0], last + 1):
                        return field.paragraph_leaves[1]
                    return owner(span)

                def materialized(span, limit):
                    if change == "nonempty_gap" and span.span == (last, last + .5):
                        return "\u200b"
                    return read(span, limit)

                def range_attribute(span, key):
                    return True if change == "read_only" and span.span[1] % 1 else attribute(span, key)

                if change == "different_leaf":
                    field.alias_owner = field.paragraph_leaves[0]
                if change == "different_start":
                    def shifted_start():
                        start, end = field.selection
                        if start < end:
                            start, end = start + .5, end + .5
                        return [EdgeParagraphRange(field, start, end)]

                    field.GetSelection = shifted_start
                with (patch.object(EdgeParagraphRange, "Select", move),
                      patch.object(EdgeParagraphRange, "GetEnclosingControl", enclosing),
                      patch.object(EdgeParagraphRange, "GetText", materialized),
                      patch.object(EdgeParagraphRange, "GetAttributeValue", range_attribute)):
                    self.core.undo_optimization(token)
                self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_refused")
                self.assertEqual((field.Value, self.b.Value, writes),
                                 ("A " + current if change == "text" else current, VALUE, [choice]))
                self.assertEqual(len(field.selections), prior_moves + 1)
                self.assertEqual(clipboard.contents(), clipboard.original)

    def test_edge_paragraph_undo_respects_stale_clipboard_ownership(self):
        field, _original, choice, token, clipboard, writes = self.edge_middle_paragraph()
        current, caret = field.Value, field.selection
        stage = self.core._paste_transaction
        external = {CF_UNICODETEXT: utf16("external clipboard") + b"\0\0"}

        @contextmanager
        def competing(text, check):
            with stage(text, check) as staged:
                self.assertIsNotNone(staged)
                clipboard.publish(external, 44)
                yield staged

        self.core._paste_transaction = competing
        self.core.undo_optimization(token)
        self.assertEqual(self.core._ui_post.call_args.args[0][-1], "undo_refused")
        self.assertEqual((field.Value, field.selection, writes), (current, caret, [choice]))
        self.assertEqual(clipboard.contents(), external)

    def test_edge_uncertain_terminal_shape_or_focus_change_never_pastes(self):
        field = self.rich_field("group")
        self.emulate_edge_selection(field)
        clipboard, writes = self.install_rich_paste()
        get_selection = field.GetSelection
        caret = (units(VALUE),) * 2
        original_selection = field.selection
        for variant in ("shape", "focus"):
            with self.subTest(variant=variant):
                self.focused, field.selection = field, original_selection

                def published():
                    if field.selection == caret:
                        if variant == "focus":
                            self.focused = self.b
                        else:
                            return [EdgePublishedRange(field, caret[0], caret[1] + 1)]
                    return get_selection()

                field.GetSelection = published
                report = Mock()
                source = self.core.continuation_field(self.target, editor=field.GetRuntimeId())
                self.core._apply_choice(VALUE, VALUE + " End.", self.target, continuation=source, report_outcome=report)
                self.assertEqual(report.call_args.args[0], "copy_only")
                self.assertEqual((field.Value, self.b.Value, field.selection, writes), (VALUE, VALUE, caret, []))
                self.assertEqual(clipboard.contents(), clipboard.original)
        self.assertEqual(field.selections, [caret, caret])

    def test_scoped_paragraphs_allow_local_context_and_reject_interactive_children(self):
        field, paragraph = self.paragraph_field("group")
        field.BoundingRectangle = SimpleNamespace(left=20, top=20, right=260, bottom=260)
        probe = NativeContext.__new__(NativeContext)
        probe.core = self.core
        with patch.object(TextRange, "GetText", side_effect=AssertionError("entry probe must be text-free")):
            self.assertTrue(probe._inspect_editor(field, {field.ProcessId})[0])
        captured = self.core.continuation_field(self.target, editor=field.GetRuntimeId())
        self.assertEqual((captured.text, captured.selected_text()), (VALUE, DRAFT))
        paragraph.IsKeyboardFocusable = True
        self.assertFalse(probe._inspect_editor(field, {field.ProcessId})[0])
        with patch.object(TextRange, "GetText", side_effect=AssertionError("unverified field text")):
            self.assertIsNone(self.core.continuation_field(self.target, editor=field.GetRuntimeId()))

    def test_rich_append_undo_deletes_only_the_proven_inserted_suffix(self):
        field = self.rich_field("group")
        clipboard, writes = self.install_rich_paste()
        report = Mock()
        source = self.core.continuation_field(self.target, editor=field.GetRuntimeId())
        suffix = " End."
        self.core._apply_choice(VALUE, VALUE + suffix, self.target, continuation=source, report_outcome=report)
        token = report.call_args.args[2]

        def delete(key, _scan, flags, _extra):
            self.assertEqual(key, self.core.VK_DELETE)
            if flags == 0:
                start, end = field.selection
                self.assertEqual((start, end), (units(VALUE), units(VALUE + suffix)))
                field.Value = field.Value.removesuffix(suffix)
                field.selection = (start, start)

        self.core.user32.keybd_event.side_effect = delete
        self.core.undo_optimization(token)
        self.core.undo_optimization(token)
        self.assertEqual(self.core.user32.keybd_event.call_count, 2)
        self.assertEqual((field.Value, self.b.Value, writes), (VALUE, VALUE, [suffix]))
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_rich_clipboard_refusal_restores_only_the_unsent_caret_move(self):
        field = self.rich_field("textbox")
        clipboard, writes = self.install_rich_paste()
        source = self.core.continuation_field(self.target, editor=field.GetRuntimeId())

        @contextmanager
        def busy(_text, check):
            self.assertTrue(check())
            self.assertEqual(field.selection, (units(VALUE),) * 2)
            raise ClipboardStageError("clipboard_busy")
            yield

        report = Mock()
        self.core._paste_transaction = busy
        self.core._apply_choice(VALUE, VALUE + " End.", self.target, continuation=source, report_outcome=report)
        self.assertEqual(report.call_args.args[0], "copy_only")
        self.assertEqual((field.Value, field.selection, writes), (VALUE, source.selection, []))
        self.assertEqual(clipboard.contents(), clipboard.original)

    def test_rich_staged_paste_refuses_focus_selection_or_clipboard_change(self):
        field = self.rich_field("textbox")
        original_selection = field.selection
        external = {CF_UNICODETEXT: utf16("synthetic external text") + b"\0\0"}
        for change in ("focus", "selection", "clipboard"):
            with self.subTest(change=change):
                self.focused, field.selection = field, original_selection
                clipboard, writes = self.install_rich_paste()
                stage = self.core._paste_transaction
                guard = self.bound()

                @contextmanager
                def raced(text, check):
                    with stage(text, check) as staged:
                        if change == "focus":
                            self.focused = self.b
                        elif change == "selection":
                            field.selection = (0, units(DRAFT))
                        else:
                            clipboard.publish(external, 44)
                        yield staged

                self.core._paste_transaction = raced
                self.assertEqual(self.apply(guard)[0], "copy_only")
                self.assertEqual((field.Value, self.b.Value, writes), (VALUE, VALUE, []))
                self.assertEqual(clipboard.contents(), external if change == "clipboard" else clipboard.original)

    def test_rich_delivery_exception_is_uncertain_and_never_retries(self):
        field = self.rich_field("textbox")
        self.install_rich_paste()
        self.core.tap_ctrl = Mock(side_effect=RuntimeError("private fixture text"))
        result = self.apply(self.bound())
        self.assertEqual(result[0], "unconfirmed")
        self.assertEqual((field.Value, self.b.Value), (VALUE, VALUE))
        self.core.tap_ctrl.assert_called_once_with(self.core.VK_V)
        self.assertNotIn("private fixture text", str(self.core.log.call_args_list))

    def test_composing_rich_capture_never_falls_back_to_clipboard(self):
        field = self.rich_field("textbox")
        pattern_for = field.GetPattern
        self.core.auto.PatternId.TextEditPattern = "composition"
        field.GetPattern = lambda key: (SimpleNamespace(GetActiveComposition=lambda: object())
                                        if key == "composition" else pattern_for(key))
        with patch.object(TextRange, "GetText", side_effect=AssertionError("composing field text")):
            captured, guard = self.core._capture_selection(
                self.target, before_fallback=lambda: self.fail("clipboard fallback"))
        self.assertIsNone(captured)
        self.assertIsNone(guard.original)
        self.core.tap_ctrl.assert_not_called()
        self.core.log.assert_any_call("writeback stage=capture family=edit code=composition")

    def test_unsafe_rich_fields_fail_without_text_read(self):
        field = self.rich_field("group")
        for props in ({"IsReadOnly": True}, {"IsPassword": True}, {"IsEnabled": False},
                      {"AriaProperties": ""}, {"FrameworkId": "Win32"}, {"range_owner": self.b},
                      {"ControlTypeName": "DocumentControl"}):
            with self.subTest(props=props):
                old = {key: getattr(field, key) for key in props}
                vars(field).update(props)
                try:
                    with patch.object(TextRange, "GetText", side_effect=AssertionError("unverified field text")):
                        self.assertIsNone(self.core.continuation_field(self.target, editor=field.GetRuntimeId()))
                finally:
                    vars(field).update(old)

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

    def test_clipboard_refusal_keeps_exact_result_for_explicit_revalidated_replace(self):
        field = self.rich_field("textbox")
        clipboard, writes = self.install_rich_paste()
        unsupported = {**clipboard.original, 0xC345: b"fixture"}
        clipboard.publish(unsupported, clipboard.owner)
        self.core._ui_sink = Mock()
        jobs = []
        shell = FakeShell()
        runtime = WebRuntime(self.core, shell, submit=jobs.append, post=lambda fn: fn())
        self.core._ui_post = runtime.dispatch
        shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        session = self.core.new_enhancement_session(DRAFT)
        pending = session.start_initial(session.candidate_ids[0])
        session.finish(pending.ids, CHOSEN)
        runtime._open_picker(DRAFT, None, object(), self.target, session, None, self.bound())
        card = shell.model("result")["candidates"][0]
        args = dict(index=0, candidate_token=card["candidate_token"], generation_token=card["generation_token"])

        def replace(**edited):
            shell.emit("intent", surface_id=runtime.surface_ids["result"], name="replace", args={**args, **edited})

        replace()
        jobs.pop(0)()
        recovered = shell.model("result")
        self.assertEqual(recovered["target"].get("writeback_reason"), "clipboard_unsupported")
        self.assertTrue(recovered["can_replace"])
        self.assertEqual(recovered["candidates"][0]["candidate_token"], card["candidate_token"])
        self.assertEqual((field.Value, self.b.Value, writes, clipboard.contents()), (VALUE, VALUE, [], unsupported))
        self.core.set_clipboard_text.assert_not_called()

        clipboard.publish(clipboard.original, clipboard.owner)
        replace(candidate_token="stale-candidate")
        replace(generation_token="stale-generation")
        replace(require_selected=True)
        self.assertEqual(jobs, [])
        address = runtime.surface_ids["result"]
        replace()
        shell.emit("intent", surface_id=address, name="replace", args=args)
        self.assertEqual(len(jobs), 1)
        jobs.pop()()
        self.assertEqual((field.Value, self.b.Value, writes, clipboard.contents()),
                         (EXPECTED, VALUE, [CHOSEN], clipboard.original))
        self.assertEqual(shell.model("toast")["kind"], "verified")

    def test_clipboard_retry_rechecks_same_text_in_a_different_field(self):
        field = self.rich_field("textbox")
        clipboard, writes = self.install_rich_paste()
        clipboard.publish({**clipboard.original, 0xC345: b"fixture"}, clipboard.owner)
        self.core._ui_sink = Mock()
        jobs = []
        shell = FakeShell()
        runtime = WebRuntime(self.core, shell, submit=jobs.append, post=lambda fn: fn())
        self.core._ui_post = runtime.dispatch
        shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        session = self.core.new_enhancement_session(DRAFT)
        pending = session.start_initial(session.candidate_ids[0])
        session.finish(pending.ids, CHOSEN)
        runtime._open_picker(DRAFT, None, object(), self.target, session, None, self.bound())
        card = shell.model("result")["candidates"][0]
        args = dict(index=0, candidate_token=card["candidate_token"], generation_token=card["generation_token"])

        def replace():
            shell.emit("intent", surface_id=runtime.surface_ids["result"], name="replace", args=args)
            jobs.pop()()

        replace()
        self.assertTrue(shell.model("result")["can_replace"])
        clipboard.publish(clipboard.original, clipboard.owner)
        self.focused = self.b
        replace()
        self.assertFalse(shell.model("result")["can_replace"])
        self.assertEqual(shell.model("toast")["reason"], "editor_changed")
        self.assertEqual((field.Value, self.b.Value, writes, clipboard.contents()), (VALUE, VALUE, [], clipboard.original))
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
        self.names = {}
        self.original = {CF_UNICODETEXT: b"o\x00l\x00d\x00\0\0", self.binary: b"fixture-binary\0"}
        self.publish(self.original, self.owner)
        self.user = SimpleNamespace(
            CreateWindowExW=Mock(return_value=self.window), DestroyWindow=Mock(return_value=True),
            OpenClipboard=Mock(side_effect=self.open_clipboard), CloseClipboard=Mock(side_effect=self.close),
            EmptyClipboard=Mock(side_effect=self.empty), EnumClipboardFormats=Mock(side_effect=self.enumerate),
            GetClipboardFormatNameW=Mock(side_effect=self.format_name), GetClipboardOwner=Mock(side_effect=lambda: self.owner),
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

    def format_name(self, fmt, buffer, length):
        name = self.names.get(fmt)
        if name and len(name) < length:
            buffer.value = name
            return len(name)
        return 0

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

    def test_first_post_close_verification_tolerates_one_transient_clipboard_reader(self):
        transient = Mock(side_effect=[False, True, True])
        open_clipboard = self.clipboard.user.OpenClipboard.side_effect

        def open_with_reader(hwnd):
            if self.clipboard.owner == self.clipboard.window and not transient():
                return False
            return open_clipboard(hwnd)

        self.clipboard.user.OpenClipboard.side_effect = open_with_reader
        with patch("windows_paste.time.sleep") as pause:
            with self.transaction.stage(CHOSEN, lambda: True) as stage:
                self.assertIs(stage, self.transaction)
                self.assertEqual(transient.call_count, 2)
                self.assertEqual(self.clipboard.contents(), {CF_UNICODETEXT: utf16(CHOSEN) + b"\0\0"})
            pause.assert_called_once_with(.05)
        self.assertEqual(transient.call_count, 3)
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)

    def test_first_post_close_verification_abandons_publication_if_a_writer_wins_the_wait(self):
        external = {CF_UNICODETEXT: utf16("other") + b"\0\0"}
        open_clipboard = self.clipboard.user.OpenClipboard.side_effect

        def open_with_reader(hwnd):
            return self.clipboard.owner != self.clipboard.window and open_clipboard(hwnd)

        def publish_during_wait(_seconds):
            self.assertEqual(self.clipboard.owner, self.clipboard.window)
            self.clipboard.publish(external, 44)

        self.clipboard.user.OpenClipboard.side_effect = open_with_reader
        with patch("windows_paste.time.sleep", side_effect=publish_during_wait) as pause:
            with self.transaction.stage(CHOSEN, lambda: True) as stage:
                self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_changed")
        pause.assert_called_once_with(.05)
        self.clipboard.user.EmptyClipboard.assert_called_once_with()
        self.assertEqual(self.clipboard.user.OpenClipboard.call_count, 3)
        self.assertEqual(self.clipboard.contents(), external)

    def test_first_post_close_verification_reports_busy_after_limited_attempts(self):
        transient = Mock(side_effect=[False] * 8 + [True])
        open_clipboard = self.clipboard.user.OpenClipboard.side_effect
        self.transaction.log = Mock()

        def open_with_reader(hwnd):
            if self.clipboard.owner == self.clipboard.window and not transient():
                return False
            return open_clipboard(hwnd)

        self.clipboard.user.OpenClipboard.side_effect = open_with_reader
        with patch("windows_paste.time.sleep") as pause:
            with self.transaction.stage(CHOSEN, lambda: True) as stage:
                self.assertIsNone(stage)
            self.assertEqual(pause.call_count, 7)
        self.assertEqual(self.transaction.failure, "clipboard_busy")
        self.transaction.log.assert_called_once_with("writeback stage=clipboard code=clipboard_busy phase=published_open")
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)

    def test_delivery_ownership_check_refuses_a_reader_without_waiting(self):
        with patch("windows_paste.time.sleep") as pause:
            with self.transaction.stage(CHOSEN, lambda: True) as stage:
                self.assertIs(stage, self.transaction)
                with patch.object(self.clipboard.user, "OpenClipboard", return_value=False) as busy:
                    self.assertFalse(stage.owned())
                    self.assertEqual(self.transaction.failure, "clipboard_busy")
                    busy.assert_called_once_with(self.clipboard.window)
        pause.assert_not_called()
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)

    def test_snapshot_lock_exhaustion_refuses_before_opening_for_publication(self):
        self.clipboard.user.OpenClipboard.side_effect = None
        self.clipboard.user.OpenClipboard.return_value = False
        self.transaction.log = Mock()
        check = Mock()
        with patch("windows_paste.time.sleep") as pause:
            with self.assertRaisesRegex(ClipboardStageError, "clipboard_busy"):
                with self.transaction.stage(CHOSEN, check):
                    self.fail("clipboard stage was entered")
            self.assertEqual(pause.call_count, 7)
        check.assert_not_called()
        self.clipboard.user.EmptyClipboard.assert_not_called()
        self.transaction.log.assert_called_once_with("writeback stage=clipboard code=clipboard_busy phase=snapshot_open")
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)

    def test_busy_clipboard_does_not_overwrite_original_bytes(self):
        self.transaction.log = Mock()

        def contention():
            self.clipboard.user.OpenClipboard.side_effect = None
            self.clipboard.user.OpenClipboard.return_value = False
            return True

        with patch("windows_paste.time.sleep") as pause:
            with self.transaction.stage(CHOSEN, contention) as stage:
                self.assertIsNone(stage)
        pause.assert_not_called()
        self.assertEqual(self.transaction.failure, "clipboard_busy")
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)
        self.clipboard.user.EmptyClipboard.assert_not_called()
        self.transaction.log.assert_called_once_with("writeback stage=clipboard code=clipboard_busy phase=publish_open")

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

    def test_clipboard_rejects_named_matches_outside_registered_range(self):
        self.clipboard.names[0x0201] = CHROMIUM_FORMATS[0xC101]
        original = {**self.clipboard.original, 0x0201: b"synthetic data"}
        self.clipboard.publish(original, self.clipboard.owner)
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_unsupported")
        self.assertEqual(self.clipboard.contents(), original)
        self.clipboard.user.EmptyClipboard.assert_not_called()

    def test_clipboard_rejects_unproven_backup_allocation_size(self):
        original = self.clipboard.original
        self.clipboard.kernel.GlobalAlloc.side_effect = lambda _flags, size: self.clipboard.allocate(size + 1)
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_unsupported")
        self.assertEqual(self.clipboard.contents(), original)
        self.clipboard.user.EmptyClipboard.assert_not_called()

    def test_clipboard_rejects_unavailable_zero_large_or_unlocked_registered_handles(self):
        fmt = 0xC102
        for mode in ("missing", "zero", "large", "unlocked"):
            with self.subTest(mode=mode):
                clipboard = FakeClipboard()
                clipboard.names.update(CHROMIUM_FORMATS)
                original = {**clipboard.original, fmt: CHROMIUM_BYTES[fmt]}
                clipboard.publish(original, clipboard.owner)
                memory = clipboard.formats[fmt]
                data = clipboard.user.GetClipboardData.side_effect
                size = clipboard.kernel.GlobalSize.side_effect
                lock = clipboard.kernel.GlobalLock.side_effect
                if mode == "missing":
                    clipboard.user.GetClipboardData.side_effect = lambda key: None if key == fmt else data(key)
                elif mode == "unlocked":
                    clipboard.kernel.GlobalLock.side_effect = lambda handle: None if handle == memory else lock(handle)
                else:
                    bad_size = 0 if mode == "zero" else 16 * 1024 * 1024 + 1
                    clipboard.kernel.GlobalSize.side_effect = lambda handle: bad_size if handle == memory else size(handle)
                transaction = WindowsPaste(clipboard.user, clipboard.kernel)
                with transaction.stage(CHOSEN, lambda: True) as stage:
                    self.assertIsNone(stage)
                self.assertEqual(transaction.failure, "clipboard_unsupported")
                self.assertEqual(clipboard.contents(), original)
                clipboard.user.EmptyClipboard.assert_not_called()

    def test_clipboard_enumeration_error_is_distinct_from_end_of_formats(self):
        def broken_enum(_last):
            ctypes.set_last_error(5)
            return 0

        self.clipboard.user.EnumClipboardFormats.side_effect = broken_enum
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_unsupported")
        self.clipboard.user.EmptyClipboard.assert_not_called()
        self.assertEqual(self.clipboard.contents(), self.clipboard.original)

    def test_clipboard_rejects_data_rendered_during_snapshot(self):
        fmt = 0xC102
        self.clipboard.names.update(CHROMIUM_FORMATS)
        original = {**self.clipboard.original, fmt: CHROMIUM_BYTES[fmt]}
        self.clipboard.publish(original, self.clipboard.owner)
        read = self.clipboard.user.GetClipboardData.side_effect

        def delayed_render(key):
            if key == fmt:
                self.clipboard.sequence += 1
            return read(key)

        self.clipboard.user.GetClipboardData.side_effect = delayed_render
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.assertIsNone(stage)
        self.assertEqual(self.transaction.failure, "clipboard_changed")
        self.assertEqual(self.clipboard.contents(), original)
        self.clipboard.user.EmptyClipboard.assert_not_called()

    def test_new_sequence_without_owner_change_does_not_authorize_rollback(self):
        with self.transaction.stage(CHOSEN, lambda: True) as stage:
            self.clipboard.sequence += 1
            self.assertFalse(stage.owned())
        self.assertEqual(self.transaction.failure, "clipboard_changed")
        self.clipboard.user.EmptyClipboard.assert_called_once()
