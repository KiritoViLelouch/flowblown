"""Read and verify one focused Windows UI Automation field."""

import ctypes
from contextlib import contextmanager
from collections.abc import Callable
from dataclasses import dataclass
from ctypes import wintypes
from time import monotonic, sleep

from undo_replacement import EditorState, utf16
from windows_edit import EditCapacityExceeded, MAX_READ_UNITS


UIA_VALUE = "uia_value"
UIA_RANGE = "uia_range"
UIA_RICH = "uia_rich"
UIA_BACKENDS = (UIA_VALUE, UIA_RANGE, UIA_RICH)
PASTE_BACKENDS = (UIA_RANGE, UIA_RICH)
UNDO_READBACK_SECONDS = 0.5
UNDO_READBACK_INTERVAL = 0.025
SELECTION_READBACK_SECONDS = .5
MAX_FIELD_NODES = 32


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


def _aria(node):
    return dict(item.split("=", 1) for item in (node.AriaProperties or "")[:512].split(";") if "=" in item)


def _chromium_rich(node):
    if getattr(node, "FrameworkId", None) != "Chrome":
        return False
    if node.ControlTypeName == "EditControl":
        return node.AriaRole == "textbox" and node.GetFirstChildControl() is not None
    if node.ControlTypeName != "GroupControl" or node.AriaRole != "group":
        return False
    props = _aria(node)
    return props.get("multiline") == "true" and not any(
        props.get(key) == "true" for key in ("readonly", "disabled", "hidden", "multiselectable", "hasactions"))


def _node_id(node, pid):
    return tuple(node.GetRuntimeId() or ()) if node is not None and node.ProcessId == pid else ()


def _field_family(node):
    return {"EditControl": "edit", "GroupControl": "group", "DocumentControl": "document"}.get(
        getattr(node, "ControlTypeName", None), "other")


def _in_composition(auto, node):
    kind = getattr(auto.PatternId, "TextEditPattern", None)
    composition = node.GetPattern(kind) if kind is not None else None
    return composition is not None and composition.GetActiveComposition() is not None


@dataclass(frozen=True)
class _FieldScope:
    pid: int
    root: tuple
    children: frozenset
    read_only: int

    def owns(self, span):
        owner = _node_id(span.GetEnclosingControl(), self.pid)
        return owner == self.root or owner in self.children

    def writable(self, span):
        return self.owns(span) and span.GetAttributeValue(self.read_only) is False


def _field_scope(auto, node, pid, key):
    """Follow only local text leaves and paragraph containers. Never read their names."""
    known = {key}

    def visit(parent, parent_key, depth):
        child = parent.GetFirstChildControl()
        while child is not None:
            identity = _node_id(child, pid)
            if (not identity or identity in known or len(known) >= MAX_FIELD_NODES
                    or _node_id(child.GetParentControl(), pid) != parent_key
                    or child.IsPassword is not False):
                return False
            known.add(identity)
            if child.ControlTypeName == "TextControl":
                if child.GetFirstChildControl() is not None:
                    return False
            elif (depth != 0 or not _chromium_paragraph(child) or not visit(child, identity, depth + 1)):
                return False
            child = child.GetNextSiblingControl()
        return True

    if visit(node, key, 0):
        return _FieldScope(pid, key, frozenset(known - {key}), auto.TextAttributeId.IsReadOnlyAttribute)
    return None


def _chromium_paragraph(node):
    if (node.ControlTypeName != "GroupControl" or node.FrameworkId != "Chrome" or node.AriaRole != "group"
            or node.IsKeyboardFocusable is not False or node.HasKeyboardFocus is not False):
        return False
    props = _aria(node)
    return props.get("multiline") == "false" and not any(
        props.get(key) == "true" for key in ("readonly", "disabled", "hidden", "multiselectable", "hasactions"))


def scoped_chromium_ranges(auto, node, pattern, selection, key):
    """Positive rich-field proof shared by the sampler and the read/write adapter."""
    if not _chromium_rich(node) or not pattern or not pattern.SupportedTextSelection or len(selection) != 1:
        return None
    scope = _field_scope(auto, node, node.ProcessId, key)
    if scope is None or _in_composition(auto, node):
        return None
    whole = pattern.DocumentRange
    if not whole or not scope.writable(whole) or not scope.writable(selection[0]):
        return None
    children = whole.GetChildren() or []
    if len(children) >= MAX_FIELD_NODES or any(_node_id(child, scope.pid) not in scope.children for child in children):
        return None
    return scope, whole


@dataclass(frozen=True)
class _RichField:
    target: tuple
    scope: _FieldScope
    pattern: object
    whole: object
    selected: object
    value: object

    @property
    def identity(self):
        return UIA_RICH, self.target[0], self.scope.pid, self.scope.root


@dataclass
class RangePlacement:
    check: Callable[[], bool]
    sent: bool = False


class UIAEdit:
    def __init__(self, automation, user, current_target, *, restore_rich=None):
        self.automation, self.user, self.current_target = automation, user, current_target
        self.restore_rich = restore_rich
        self.failure = ("unresolved", "scope_unverified")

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
        if (node is None or node.ControlTypeName not in ("EditControl", "GroupControl") or node.ProcessId != pid
                or node.HasKeyboardFocus is not True or node.IsPassword is not False
                or node.IsEnabled is not True or node.IsOffscreen is not False):
            return None
        return _node_id(node, pid) or None

    @staticmethod
    def _compare(left, end, right, other_end):
        # The installed wrapper does not unwrap the range argument for this method.
        return left.textRange.CompareEndpoints(end, right.textRange, other_end)

    def _span(self, whole, selected, value, owns):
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
                    or not owns(terminal)):
                return None
            extended = terminal.GetText(limit)
            if extended not in (document, value + "\n") or not extended.startswith(document):
                return None
            document = extended
        prefix, suffix = terminal.Clone(), terminal.Clone()
        if (not prefix.MoveEndpointByRange(end, selected, start, waitTime=0)
                or not suffix.MoveEndpointByRange(start, selected, end, waitTime=0)
                or self._compare(prefix, end, selected, start) != 0
                or self._compare(suffix, start, selected, end) != 0
                or not owns(prefix) or not owns(suffix)):
            return None
        before, chosen, after = (part.GetText(limit) for part in (prefix, selected, suffix))
        if before + chosen + after != document:
            return None
        length = len(utf16(value)) // 2
        first = len(utf16(before)) // 2
        last = first + len(utf16(chosen)) // 2
        return min(first, length), min(last, length)

    def _rich_field(self, target, node, key, value, pattern, ranges):
        if node.ControlTypeName == "EditControl" and value is None:
            return None
        scoped = scoped_chromium_ranges(self.automation, node, pattern, ranges, key)
        if scoped is None:
            return None
        scope, whole = scoped
        data = _RichField(target, scope, pattern, whole, ranges[0], value)
        return data if self._rich_current(data) else None

    def _rich_current(self, data):
        target, pid, key = data.target, data.scope.pid, data.scope.root
        if self._target_pid(target) != pid:
            return False
        node = self.automation.GetFocusedControl()
        return (self._node_key(node, pid) == key and _chromium_rich(node) and not _in_composition(self.automation, node)
                and (data.value is None or data.value.IsReadOnly is False)
                and self.current_target() == target)

    def _rich_state(self, data):
        if (not self._rich_current(data) or not data.scope.writable(data.whole)
                or not data.scope.writable(data.selected)):
            return None
        value = data.value
        text = value.Value if value is not None else data.whole.GetText(MAX_READ_UNITS + 2)
        if (not isinstance(text, str) or "\0" in text or len(utf16(text)) > MAX_READ_UNITS * 2
                or (value is None and text.endswith(("\n", "\r")))):
            return None
        selection = self._span(data.whole, data.selected, text, data.scope.owns)
        fresh = data.pattern.GetSelection() or []
        if (selection is None or len(fresh) != 1 or not data.scope.writable(fresh[0])
                or not data.selected.textRange.Compare(fresh[0].textRange) or not self._rich_current(data)):
            return None
        if value is None:
            whole = data.pattern.DocumentRange
            if (not whole or not data.scope.writable(whole) or not data.whole.textRange.Compare(whole.textRange)
                    or whole.GetText(MAX_READ_UNITS + 2) != text):
                return None
        elif value.Value != text:
            return None
        if self._rich_current(data):
            return EditorState(data.identity, text, selection)
        return None

    def _snapshot(self, target, *, identity=None, editor=None, allow_direct_text=False):
        pid = self._target_pid(target)
        if pid is None or (identity is not None and identity[1:3] != (target[0], pid)):
            return None
        auto = self.automation
        node = auto.GetFocusedControl()
        family = _field_family(node)
        self.failure = (family, "unsupported")
        key = self._node_key(node, pid)
        if not key or (identity is not None and identity[3] != key) or (editor and editor != key):
            if node is not None and node.IsPassword is not False:
                self.failure = (family, "protected")
            elif node is not None and (node.IsEnabled is not True or node.IsOffscreen is not False):
                self.failure = (family, "unavailable")
            return None
        if getattr(node, "FrameworkId", None) == "Chrome":
            self.failure = (family, "range_unverified")
        value = node.GetPattern(auto.PatternId.ValuePattern)
        pattern = node.GetPattern(auto.PatternId.TextPattern)
        if value is not None and value.IsReadOnly is not False:
            self.failure = (family, "protected")
            return None
        if _in_composition(auto, node):
            self.failure = (family, "composition")
            return None
        if _chromium_rich(node):
            self.failure = (family, "range_unverified")
            ranges = (pattern.GetSelection() or []) if pattern else []
            data = self._rich_field(target, node, key, value, pattern, ranges)
            if data is not None and (identity is None or data.identity == identity):
                state = self._rich_state(data)
                if state is not None:
                    return state, data
            return None
        if node.ControlTypeName != "EditControl":
            return None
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
        owns = lambda span: range_owned_by_edit(span, pid, key, allow_direct_text=allow_direct_text)
        selection = self._span(whole, ranges[0], text, owns)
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

    def capsule_selection(self, target, editor, *, caret=None, is_live=None):
        """Return (handled, snapshot); leave classic provider behavior to the caller."""
        with self.automation.UIAutomationInitializerInThread(debug=False):
            pid = self._target_pid(target)
            auto = self.automation
            node = auto.GetFocusedControl()
            self.failure = (_field_family(node), "range_unverified")
            if node is None or (node.ControlTypeName != "GroupControl" and not _chromium_rich(node)):
                return False, None
            key = self._node_key(node, pid)
            if not key or (editor is not None and key != editor):
                self.failure = (_field_family(node), "protected" if node.IsPassword is not False else "unavailable")
                return True, None
            value = node.GetPattern(auto.PatternId.ValuePattern)
            pattern = node.GetPattern(auto.PatternId.TextPattern)
            if pattern is None or (value is not None and value.IsReadOnly is not False):
                self.failure = (_field_family(node), "protected" if value is not None else "range_unverified")
                return True, None
            data = self._rich_field(target, node, key, value, pattern, pattern.GetSelection() or [])
            if data is None:
                return True, None
            start, end = auto.TextPatternRangeEndpoint.Start, auto.TextPatternRangeEndpoint.End
            distance = self._compare(data.selected, start, data.selected, end)
            if distance > 0:
                return True, None
            if distance < 0:
                state = self._rich_state(data)
                text = state.selected_text() if state else None
                return True, (text, state.stamp()) if text and caret is None else None
            boxes = data.selected.GetBoundingRectangles()
            stamp = (data.identity, tuple((r.left, r.top, r.right, r.bottom) for r in boxes))
            fresh = pattern.GetSelection() or []
            if (len(fresh) != 1 or not data.scope.writable(fresh[0])
                    or not data.selected.textRange.Compare(fresh[0].textRange) or not self._rich_current(data)):
                return True, None
            if caret is None:
                return True, ("", stamp)
            if stamp != caret or not is_live():
                return True, None
            state = self._rich_state(data)
            if state is None or not state.text.strip():
                return True, None
            whole = self._exact_document(data, state.text)
            if whole is None or not self._select_once(data, state, whole, is_live):
                return True, None
            deadline = monotonic() + SELECTION_READBACK_SECONDS
            while is_live():
                selected = self._snapshot(target, identity=state.identity)
                if selected is None or selected[0].text != state.text:
                    return True, None
                snapshot, _ = selected
                if snapshot.selection == (0, len(utf16(state.text)) // 2) and is_live():
                    return True, (snapshot.selected_text(), snapshot.stamp())
                if snapshot.selection != state.selection or monotonic() >= deadline:
                    break
                sleep(.01)
            return True, None

    def _exact_document(self, data, text):
        span = data.whole.Clone()
        if not data.scope.writable(span):
            return None
        document = span.GetText(MAX_READ_UNITS + 2)
        if document == text:
            return span
        # Do not position at a virtual terminal newline reported only by TextPattern.
        if (document == text + "\n" and data.value is not None
                and span.MoveEndpointByUnit(self.automation.TextPatternRangeEndpoint.End,
                                            self.automation.TextUnit.Character, -1, waitTime=0) == -1
                and data.scope.writable(span) and span.GetText(MAX_READ_UNITS + 2) == text):
            return span
        return None

    def _document_span(self, data, text, offsets):
        """Construct an exact UTF-16 slice from the nominal, owned document range."""
        span = self._exact_document(data, text)
        if span is None:
            return None
        source = utf16(text)
        first, last = offsets
        if not 0 <= first <= last <= len(source) // 2:
            return None
        try:
            prefix = source[:first * 2].decode("utf-16-le")
            suffix = source[last * 2:].decode("utf-16-le")
            chosen = source[first * 2:last * 2].decode("utf-16-le")
        except UnicodeError:
            return None
        start, end = self.automation.TextPatternRangeEndpoint.Start, self.automation.TextPatternRangeEndpoint.End
        character = self.automation.TextUnit.Character
        if prefix:
            span.MoveEndpointByUnit(start, character, len(prefix), waitTime=0)
        if suffix:
            span.MoveEndpointByUnit(end, character, -len(suffix), waitTime=0)
        if (data.scope.writable(span) and self._span(data.whole, span, text, data.scope.owns) == offsets
                and span.GetText(MAX_READ_UNITS + 2) == chosen):
            return span
        return None

    def _matches_placed_range(self, data, text, expected, placed):
        observed = data.selected
        if placed.textRange.Compare(observed.textRange):
            return True
        # Edge can publish a later equivalent endpoint at field and paragraph ends.
        encoded = utf16(text)
        first, last = expected
        terminal = last == len(encoded) // 2
        if (not terminal and (first == last or encoded[last * 2:last * 2 + 2] != utf16("\n"))
                or not data.scope.writable(placed) or not data.scope.writable(observed)):
            return False
        start, end = self.automation.TextPatternRangeEndpoint.Start, self.automation.TextPatternRangeEndpoint.End
        placed_owner, observed_owner = placed.GetEnclosingControl(), observed.GetEnclosingControl()
        owner_id = _node_id(placed_owner, data.scope.pid)
        if (self._compare(placed, end, observed, end) >= 0
                or self._compare(placed, start, observed, start) != (-1 if first == last else 0)
                or not owner_id or owner_id != _node_id(observed_owner, data.scope.pid)):
            return False
        if first == last and (self._compare(placed, start, placed, end) != 0
                              or self._compare(observed, start, observed, end) != 0):
            return False
        if terminal:
            nominal = self._exact_document(data, text)
            if nominal is None or self._compare(placed, end, nominal, end) != 0:
                return False
        elif not self._matches_paragraph_end(data, text, expected, placed, placed_owner, observed_owner):
            return False
        chosen = encoded[first * 2:last * 2].decode("utf-16-le")
        limit = MAX_READ_UNITS + 2
        return placed.GetText(limit) == chosen and observed.GetText(limit) == chosen

    def _matches_paragraph_end(self, data, text, expected, placed, placed_owner, observed_owner):
        scope, observed = data.scope, data.selected
        if placed_owner.ControlTypeName != "TextControl" or observed_owner.ControlTypeName != "TextControl":
            return False
        paragraph = placed_owner.GetParentControl()
        paragraph_id = _node_id(paragraph, scope.pid)
        if (paragraph_id not in scope.children or not _chromium_paragraph(paragraph)
                or _node_id(observed_owner.GetParentControl(), scope.pid) != paragraph_id
                or _node_id(paragraph.GetParentControl(), scope.pid) != scope.root):
            return False
        # Reconstruct both exact positions against the same whole-field text.
        if any(self._span(data.whole, span, text, scope.owns) != expected for span in (placed, observed)):
            return False
        first, last = expected
        start, end = self.automation.TextPatternRangeEndpoint.Start, self.automation.TextPatternRangeEndpoint.End
        gap = placed.Clone()
        if (not gap.MoveEndpointByRange(start, placed, end, waitTime=0)
                or not gap.MoveEndpointByRange(end, observed, end, waitTime=0)
                or self._compare(gap, start, placed, end) != 0 or self._compare(gap, end, observed, end) != 0
                or _node_id(gap.GetEnclosingControl(), scope.pid) != _node_id(placed_owner, scope.pid)
                or not scope.writable(gap) or gap.GetText(1) != ""
                or self._span(data.whole, gap, text, scope.owns) != (last, last)):
            return False
        # The next real character crosses the leaf boundary and consumes exactly the LF.
        beyond = placed.Clone()
        return (beyond.MoveEndpointByUnit(end, self.automation.TextUnit.Character, 1, waitTime=0) == 1
                and self._compare(observed, end, beyond, end) < 0
                and _node_id(beyond.GetEnclosingControl(), scope.pid) == scope.root
                and self._span(data.whole, beyond, text, scope.owns) == (first, last + 1))

    def _select_once(self, data, state, span, is_live):
        return (data.scope.writable(span) and is_live() and self._rich_state(data) == state
                and is_live() and self._rich_current(data) and span.Select(waitTime=0))

    @contextmanager
    def position_rich(self, target, plan, *, is_live, inverse=False):
        """Stage one scoped range for write, rolling back only our own unsent selection."""
        with self.automation.UIAutomationInitializerInThread(debug=False):
            snapshot = self._snapshot(target, identity=plan.identity)
            matches = plan.matches_after if inverse else plan.matches_before
            if not snapshot or not matches(snapshot[0]) or not is_live():
                yield None
                return
            state, data = snapshot
            start, end = self.automation.TextPatternRangeEndpoint.Start, self.automation.TextPatternRangeEndpoint.End
            span, expected = data.selected, state.selection
            if inverse:
                expected = plan.replacement_span
                span = self._document_span(data, state.text, expected)
            elif plan.append:
                expected = (plan.replacement_span[0],) * 2
                if expected != state.selection:
                    at_field_end = expected[1] == len(utf16(state.text)) // 2
                    span = self._exact_document(data, state.text) if at_field_end else data.selected.Clone()
                    if span is not None and not span.MoveEndpointByRange(start, span, end, waitTime=0):
                        span = None
            if (span is None or not data.scope.writable(span)
                    or self._span(data.whole, span, state.text, data.scope.owns) != expected):
                yield None
                return

            def observe_position():
                actual = self._snapshot(target, identity=plan.identity)
                if actual is None or actual[0].text != state.text or actual[1].scope != data.scope:
                    return None
                current, ranges = actual
                if current.selection == expected and self._matches_placed_range(ranges, state.text, expected, span):
                    return "positioned"
                if current.selection == state.selection and data.selected.textRange.Compare(ranges.selected.textRange):
                    return "prior"
                return None

            placement = RangePlacement(lambda: is_live() and observe_position() == "positioned" and is_live())
            ready = expected == state.selection
            attempted = False
            try:
                if not ready:
                    # Mark the attempted selection before the provider call. An exception can arrive
                    # after the selection changes, so its return is not enough to decide rollback.
                    attempted = True
                    if not self._select_once(data, state, span, is_live):
                        yield None
                        return
                    deadline = monotonic() + SELECTION_READBACK_SECONDS
                    while is_live():
                        observation = observe_position()
                        if observation == "positioned":
                            ready = True
                            break
                        remaining = deadline - monotonic()
                        if observation != "prior" or remaining <= 0:
                            break
                        sleep(min(.01, remaining))
                yield placement if ready and placement.check() else None
            finally:
                if attempted and not placement.sent and observe_position() == "positioned" and self._rich_current(data):
                    prior = data.selected
                    if self._compare(prior, end, data.whole, end) > 0:
                        prior = self._document_span(data, state.text, state.selection)
                    if (prior is not None and data.scope.writable(prior)
                            and observe_position() == "positioned" and self._rich_current(data)):
                        prior.Select(waitTime=0)

    def has_focus(self, target, identity):
        with self.automation.UIAutomationInitializerInThread(debug=False):
            _, frame, pid, key = identity
            if target[0] != frame or self._target_pid(target) != pid:
                return False
            node = self.automation.GetFocusedControl()
            if self._node_key(node, pid) != key:
                return False
            value = node.GetPattern(self.automation.PatternId.ValuePattern)
            if identity[0] == UIA_RICH:
                return (_chromium_rich(node) and not _in_composition(self.automation, node)
                        and (value is None or value.IsReadOnly is False) and self._target_pid(target) == pid)
            return value is not None and self._current(target, pid, key, value)

    def read_after(self, target, identity):
        current = self.current_target()
        # Chromium can move focus from the frame to a renderer child during a
        # write. The read still requires the same frame, process and UIA field.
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
            span = (plan.replacement_span[0],) * 2 if plan.append else plan.original_selection
            edited = self._replace_span(state.text, span, plan.replacement)
            if len(utf16(edited)) > MAX_READ_UNITS * 2:
                if plan.append:
                    raise EditCapacityExceeded
                return False
            if (not is_live() or (plan.at_selection_end and not plan.matches_before(self.read(target, identity=plan.identity)))
                    or not is_live() or not self._current(target, *plan.identity[2:], value)):
                return False
            # The operation can have taken effect even if the provider throws.
            # Its return value cannot establish either success or no change.
            try:
                value.SetValue(edited, waitTime=0)
            except Exception:
                return "uncertain"
            return True

    def restore(self, target, plan, is_live):
        if plan.identity[0] == UIA_RICH:
            return self.restore_rich is not None and self.restore_rich(self, target, plan, is_live)
        if plan.identity[0] != UIA_VALUE or not is_live():
            return False
        with self.automation.UIAutomationInitializerInThread(debug=False):
            data = self._snapshot(target, identity=plan.identity)
            if not data or not plan.matches_after(data[0]) or not is_live():
                return False
            state, value = data
            original = self._replace_span(state.text, plan.replacement_span, "" if plan.append else plan.original)
            if ((plan.at_selection_end and not plan.matches_after(self.read(target, identity=plan.identity)))
                    or not is_live() or not self._current(target, *plan.identity[2:], value)):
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
