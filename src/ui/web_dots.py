"""Text-free editor sampling and non-activating WebView2 entries. All geometry sent in physical px."""

from contextlib import nullcontext
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import sys
import threading
import time

from PySide6.QtCore import QPoint, QRect, QObject, QTimer
from PySide6.QtGui import QCursor, QGuiApplication

from dot_trigger import NativeContext, trigger_mode
from .qt.windows import clamp, from_native, native_bounds, screen_for_native, to_native


SIZE = 22
FRESH = .55
DWELL = .38
# A WebView2 DOM mutation can precede its UIA state change by multiple frames.
# Require agreement across two normal probe intervals, even for an explicit action.
CONFIRM_FOR = .25
POLL_INTERVAL = .13
REARM = .55
TYPING_QUIET = 1.5


def logical_box(box, screen):
    if not box:
        return QRect()
    return QRect(from_native(box[:2], screen), from_native(box[2:], screen)).normalized()


def dock_rect(area):
    if area.width() < SIZE or area.height() < SIZE:
        return QRect()
    size = QRect(0, 0, SIZE, SIZE).size()
    desired = QPoint(area.right() - 25, area.top() + round(area.height() * .65) - SIZE//2)
    return QRect(clamp(desired, size, area), size)


def inline_rect(area, field, anchor):
    if field.isEmpty() or not area.intersects(field):
        return QRect(), ""
    if not anchor.isEmpty() and field.adjusted(-2,-2,2,2).contains(anchor):
        points = ((anchor.right()+10, anchor.bottom()+10), (anchor.left()-SIZE-10, anchor.bottom()+10),
                  (anchor.right()+10, anchor.top()-SIZE-10), (anchor.left()-SIZE-10, anchor.top()-SIZE-10))
        for x, y in points:
            result = QRect(x,y,SIZE,SIZE)
            if area.contains(result) and not result.intersects(field):
                return result, "caret"
    y = (anchor.center().y() if field.contains(anchor) else field.bottom()) - SIZE//2
    points = ((field.right()+10,y), (field.left()-SIZE-10,y),
              (field.right()-SIZE,field.bottom()+10), (field.right()-SIZE,field.top()-SIZE-10))
    for x,y in points:
        result = QRect(x,y,SIZE,SIZE)
        if area.contains(result) and not result.intersects(field):
            return result, "field"
    return QRect(), ""


@dataclass
class _EditorCheck:
    """One action, one editor. A single negative observation ends the request."""

    target: tuple
    editor: tuple = ()
    first: float | None = None
    accepted: bool | None = None

    def next_delay(self, now):
        # A slow provider can finish the second sample just past the confirmation
        # deadline, although that sample *began* too early to count. Request a new
        # observation promptly. Only observe() can authorize it, never this timer.
        if self.first is None or self.accepted is not None or not 0 <= now - self.first <= FRESH:
            return POLL_INTERVAL
        return max(.02, min(POLL_INTERVAL, self.first + CONFIRM_FOR - now))

    def observe(self, sample):
        if self.accepted is False:
            return
        if (not sample or not sample.safe or sample.ime or not sample.editor or not sample.window
                or sample.target != self.target or sample.foreground != self.target[0]
                or (self.editor and self.editor != sample.editor)):
            self.accepted = False
        elif self.first is None:
            self.editor = sample.editor
            self.first = sample.stamp
        elif sample.stamp - self.first >= CONFIRM_FOR:
            self.accepted = True


class Probe:
    """A single bounded mailbox. Slow or late COM providers never queue GUI callbacks."""

    def __init__(self, core):
        self.core = core
        self.native = NativeContext(core)
        self.latest = None
        self.manual = threading.Event()
        self.stop_event = threading.Event()
        self._published = threading.Condition()
        self._pending = None
        self.thread = threading.Thread(target=self.run, name="dot-context", daemon=True)

    def recheck(self, initial):
        """Selection worker only. An in-flight or pre-click probe cannot authorize the action."""
        with self._published:
            if self._pending or self.stop_event.is_set():
                return False
            check = self._pending = _EditorCheck(initial.target, initial.editor)
            deadline = time.monotonic() + FRESH
            self._published.notify_all()
            try:
                self._published.wait_for(
                    lambda: check.accepted is not None or self.stop_event.is_set(), FRESH)
                return check.accepted is True and not self.stop_event.is_set() and time.monotonic() <= deadline
            finally:
                self._pending = None

    def stop(self):
        with self._published:
            self.stop_event.set()
            self._published.notify_all()
        if self.thread.is_alive():
            self.thread.join(timeout=.18)

    def run(self):
        core = self.core
        try:
            initializer = core.auto.UIAutomationInitializerInThread(debug=False) if core.UIA_OK else nullcontext()
        except Exception:
            core.log("dot_context_uia_initialization_failed")
            return
        with initializer:
            while not self.stop_event.is_set():
                with self._published:
                    pending = self._pending
                mode = trigger_mode(core._cfg)
                sample = None
                if (pending or self.manual.is_set() or mode not in ("legacy", "shortcut")
                        or (mode == "legacy" and core.CHIP_ENABLED)):
                    try:
                        sample = self.native.sample()
                    except Exception:
                        sample = None
                with self._published:
                    self.latest = sample
                    delay = POLL_INTERVAL
                    if pending and pending is self._pending:
                        pending.observe(sample)
                        delay = pending.next_delay(time.monotonic())
                        self._published.notify_all()
                    self._published.wait_for(lambda: (self._pending and self._pending is not pending)
                                             or self.stop_event.is_set(), delay)


class WebDotController(QObject):
    """The sampler has a one-element mailbox. The UI thread alone changes shell state."""

    def __init__(self, core, runtime, *, clock=time.monotonic):
        super().__init__()
        self.core, self.runtime, self.clock = core, runtime, clock
        self.context = self.expanded = self.probe = self.placement = None
        self.placement_mode = self.side = None
        self.moved = {}
        self.reserved = False
        self.request = None
        self.last_status = "waiting"
        self.hover_since = None
        self.reserved_until = self.suppress_until = self.stable_since = 0.0
        self.pulse = QTimer(self)
        self.pulse.setInterval(50)
        self.pulse.timeout.connect(self.tick)

    def start(self):
        if sys.platform != "win32" or self.probe:
            return
        try:
            self.probe = Probe(self.core)
            self.probe.thread.start()
            self.pulse.start()
        except (AttributeError, OSError):
            self.probe = None
            self.last_status = "unavailable"
            self.core.log("dot_context_unavailable")

    def stop(self):
        self.pulse.stop()
        if self.probe:
            self.probe.stop()
        self.close()
        self.hide_entries()

    def hide_entries(self):
        self.dismiss_guide()
        self.placement = None
        self.placement_mode = self.side = None
        self._hover(False)
        web = self.runtime()
        if web:
            web._hide("tab", "obstructed")

    def close(self):
        if self.expanded is not None:
            self.expanded = None
            self.hide_entries()
            self.core._chip["dot_expanded"] = False
            self.suppress_until = self.clock() + REARM
            web = self.runtime()
            if web:
                web._hide("capsule")

    @staticmethod
    def same_field(previous, sample):
        # Caret/selection geometry does not identify an editor. Field geometry, the
        # focused child, window, editor identity and fresh positive safety do.
        return bool(previous and sample and previous.safe and sample.safe and not sample.ime
                    and previous.foreground == sample.foreground and previous.target == sample.target
                    and previous.editor == sample.editor and previous.field == sample.field
                    and previous.window == sample.window and previous.maximized_client == sample.maximized_client)

    def collapse(self):
        web = self.runtime()
        latest = self.probe.latest if self.probe else self.context
        if (not self.placement or not web or not web.ready or web.closed or web.entry_blocked()
                or self.placement_mode != trigger_mode(self.core._cfg)
                or self.placement_mode in ("shortcut", "legacy")
                or not self.current(latest) or not self.same_field(self.expanded, latest)):
            self.close()
            return
        anchor = self.anchor(*self.placement)
        if not anchor:
            self.close()
            return
        self.expanded = None
        self.core._chip["dot_expanded"] = False
        web.show_entry(anchor, side=self.side)

    def request_open(self, target):
        """A user request can bypass dwell, but never field or focus validation."""
        web = self.runtime()
        if not web or web.pending_confirm or web.picker or web.gate:
            return
        if self.expanded:
            self.collapse()
            return
        if self.request:
            self.request = None
            return
        if not target or not self.probe or self.core._selection_target() != target:
            web.notice(self.core.tr("web_no_dot"), "warn")
            return
        # The desktop observer matches the exact (HWND, child) at index zero
        # before it counts any post-request samples as manual rejections.
        self.request = target, self.clock(), _EditorCheck(target)
        self.probe.manual.set()

    def tick(self):
        if self.probe:
            sample = self.probe.latest
            self.refresh(sample)
            web = self.runtime()
            if (web and web.ready and not web.closed and trigger_mode(self.core._cfg) == "legacy"
                    and not self.request and not self.expanded):
                # The same fail-closed probe drives both display modes. Never
                # derive a box from an unrelated pointer, parent or clipboard.
                valid = (self.context is not None and self.context is sample and sample.field
                         and not self.reserved and self.current(sample) and not web.entry_blocked())
                web._chip_track((sample.field, sample.foreground) if valid else None)
            if (not self.request and not self.expanded and not self.reserved and
                    not (web and web.picker) and getattr(self.probe, "manual", None)):
                self.probe.manual.clear()
            if self.placement and not self.expanded:
                self._hover(self.placement[1].contains(QCursor.pos()))
            if (self.expanded or self.core._chip.get("dot_guide")) and self.core.user32.GetAsyncKeyState(27) & 0x8000:
                self.dismiss_guide()
                if self.expanded:
                    self.collapse()

    def _hover(self, inside):
        web = self.runtime()
        if not inside or not web:
            if self.hover_since is not None and web and web.models.get("notice", {}).get("shortcut"):
                web._dismiss("notice")
            self.hover_since = None
            return
        now = self.clock()
        if self.hover_since is None:
            self.hover_since = now
        if (now - self.hover_since >= .4 and "notice" not in web.surface_ids
                and "tab" in web.surface_ids and web.ready and not web.closed):
            web.notice_until = float("inf")
            web._show("notice", {"text": self.core.tr("optimize"), "level": "info",
                                 "shortcut": self.core.optimize_shortcut().split("+")}, web.anchors["tab"])

    def current(self, sample):
        return bool(sample and sample.safe and sample.target and sample.editor and sample.window and not sample.ime
                    and 0 <= self.clock() - sample.stamp <= FRESH
                    and self.core.user32.GetForegroundWindow() == sample.foreground
                    and self.core._selection_target() == sample.target)

    @staticmethod
    def screen(box):
        return screen_for_native(((box[0]+box[2])//2, (box[1]+box[3])//2))

    def refresh(self, sample):
        web = self.runtime()
        now = self.clock()
        old = self.context
        mode = trigger_mode(self.core._cfg)
        automatic = mode not in ("legacy", "shortcut")
        explicit = False
        if self.request:
            target, requested, check = self.request
            if self.core._selection_target() != target:
                self.request = None
            elif now - requested > 1.5:
                self.request = None
                if (web and not web.entry_blocked() and self.last_status not in {"ime", "full_screen"}
                        and (not sample or not sample.ime)):
                    web.notice(self.core.tr("web_no_dot"), "warn")
            elif (sample and sample.stamp >= requested) or (not sample and check.first is not None):
                check.observe(sample if self.current(sample) else None)
                if check.accepted is False:
                    self.request = None
                    if web and not web.entry_blocked() and (not sample or not sample.ime):
                        web.notice(self.core.tr("web_no_dot"), "warn")
                else:
                    explicit = check.accepted is True
        valid = (mode == "legacy" or automatic or explicit or self.expanded is not None) and self.current(sample)
        # While a manual request is being confirmed, retain only an already visible
        # entry for the very same independently validated editor.
        if self.request and not explicit and not (self.placement and self.same_field(old, sample)):
            valid = False
        if not automatic and not self.request:
            self.last_status = "manual"
        elif sample and sample.ime:
            self.last_status = "ime"
        elif sample and not valid and not self.core._is_own_hwnd(sample.foreground):
            self.last_status = "blocked"
        if valid:
            full = native_bounds(self.screen(sample.window))
            x1, y1, x2, y2 = sample.maximized_client or sample.window
            valid = not (x1 <= full.left()+2 and y1 <= full.top()+2 and
                         x2 >= full.right()-2 and y2 >= full.bottom()-2)
            if not valid:
                self.request = None
                self.last_status = "full_screen"
        self.context = sample if valid else None
        # Legacy hover geometry can outlive the focused DOM element. Retire that
        # capsule on denial, even when the pointer stays inside the old rectangle.
        if (web and web.edge_target and
                (mode != "legacy" or not valid or not old or old.editor != sample.editor
                 or web.edge_target != sample.target or web.entry_blocked())):
            web._hide("capsule", "obstructed")
        if self.reserved and now > self.reserved_until and not self.core._chip["busy"]:
            self.reserved = False
        if not valid or not web or not web.ready or web.closed or self.reserved or web.entry_blocked():
            self.stable_since = now
            self.hide_entries()
            self.close()
            return
        if (self.placement and self.placement_mode == mode and self.same_field(old, sample)
                and self.placement[0] in QGuiApplication.screens()
                and self.placement[0].availableGeometry().contains(self.placement[1])):
            if self.expanded and self.expanded.signature != sample.signature:
                self.collapse()
            elif explicit:
                self.request = None
                self.open()
            return
        if self.placement:
            self.hide_entries()
            self.close()
        if not old or old.signature != sample.signature:
            self.stable_since = now
            # Before the very first display, allow typing to settle. Once shown the
            # entry remains fixed in a verified field, including transient caret loss.
            if old and old.target == sample.target and old.editor == sample.editor and old.anchor != sample.anchor:
                self.suppress_until = now + TYPING_QUIET
            self.hide_entries()
            self.close()
        if self.expanded or (not explicit and (not automatic or now < self.suppress_until
                                               or now - self.stable_since < DWELL)):
            return
        pinned = self.moved.get(self._location_key(sample)) if automatic else None
        if (pinned and pinned[0] in QGuiApplication.screens()
                and pinned[0].availableGeometry().contains(pinned[1])):
            screen, box, side = pinned
            anchor = self.anchor(screen, box, False)
            if anchor:
                self.placement = (screen, box, False)
                self.placement_mode, self.side, self.last_status = mode, side, "inline"
                if explicit:
                    self.request = None
                    self.open()
                else:
                    web.show_entry(anchor, side=side)
                return
        screen = self.screen(sample.anchor or sample.field or sample.window)
        area = screen.availableGeometry()
        box = QRect()
        if mode in ("inline", "hybrid") or explicit and mode != "docked":
            box, _ = inline_rect(area, logical_box(sample.field, screen), logical_box(sample.anchor, screen))
        docked = box.isEmpty()
        if docked and (mode in ("hybrid", "docked") or explicit):
            box = dock_rect(area)
        if box.isEmpty():
            self.last_status = "no_room"
            self.hide_entries()
            return
        anchor = self.anchor(screen, box, docked)
        if anchor and (explicit or web.anchors.get("tab") != anchor):
            self.placement = (screen, box, docked)
            self.placement_mode = mode
            left, right = box.left() - area.left(), area.right() - box.right()
            before_field = not docked and box.right() < logical_box(sample.field, screen).left()
            self.side = "left" if (right < 200 and left > right or before_field and left >= 200) else "right"
            self.last_status = "docked" if docked else "inline"
            if explicit:
                self.request = None
                self.open()
            else:
                web.show_entry(anchor, side=self.side)
        elif not anchor:
            self.last_status = "unavailable"

    def anchor(self, screen, box, docked):
        point = to_native(box.topLeft(), screen)
        monitor = self.runtime().monitor_at(point)
        if monitor is not None:
            return {"monitor": monitor, "mode": "docked" if docked else "margin",
                    "field_rect": [*point, *to_native(box.bottomRight(), screen)]}
        return None

    def over_edge_capsule(self, x, y):
        """True on this shell's visible capsule; False outside; None unmeasurable."""
        chip = self.core._chip
        if not chip.get("visible"):
            return False
        rect = chip.get("pill_rect")
        if not rect:
            return None
        try:
            x, y = int(x), int(y)
            l, t, r, b = (int(v) for v in rect)
        except Exception:
            return None
        if r <= l or b <= t:
            return None
        pad_x = max(48, int((r - l) * 0.45))
        pad_y = max(28, int((b - t) * 0.9))
        if not (l - pad_x <= x <= r + pad_x and t - pad_y <= y <= b + pad_y):
            return False
        user = self.core.user32
        user.WindowFromPoint.argtypes = [wintypes.POINT]
        user.WindowFromPoint.restype = wintypes.HWND
        try:
            hwnd = user.WindowFromPoint(wintypes.POINT(x, y))
        except Exception:
            return None
        if not hwnd:
            return False
        if not self.core._is_visible_shell_window(hwnd, self.core._web_shell_pid):
            return False
        box = wintypes.RECT()
        try:
            ok = user.GetWindowRect(hwnd, ctypes.byref(box))
        except Exception:
            return None
        if not ok:
            return None
        w = int(box.right - box.left)
        h = int(box.bottom - box.top)
        if w <= 0 or h <= 0:
            return False
        pw, ph = r - l, b - t
        if w > max(640, int(pw * 1.6)) or h > max(120, int(ph * 1.9)):
            return False
        if w < min(120, int(pw * 0.5)) or h < min(16, int(ph * 0.4)):
            return False
        anchor = chip.get("anchor_point")
        if anchor:
            ay = int(anchor[1])
            if b <= ay:
                gap = ay - box.bottom
            elif t >= ay:
                gap = box.top - ay
            else:
                gap = None
            if gap is not None:
                slack = max(16, int(h * 0.7))
                if gap < -slack or gap > slack:
                    return False
        near_x = max(pad_x, int(w * 0.45))
        near_y = max(pad_y, int(h * 0.9))
        if (box.right < l - near_x or box.left > r + near_x
                or box.bottom < t - near_y or box.top > b + near_y):
            return False
        return True

    def show_edge_capsule(self, rect):
        """Compatibility trigger, sharing the web capsule and the old hover corridor."""
        web = self.runtime()
        core = self.core
        target = core._selection_target()
        if (not web or web.entry_blocked() or not target or target[0] != core._chip.get("hwnd")
                or not self.matches(self.context) or target != self.context.target):
            return None
        if core._chip["visible"] and "capsule" in web.surface_ids:
            core._chip["rect"] = rect
            return target
        # A non-hover capsule belongs to the field even when the mouse is on
        # a different monitor or still over the settings window.
        pointer = core._cursor_pos() if core.CHIP_HOVER_ONLY else None
        pointer = pointer or (rect[2]-1, rect[1])
        screen = screen_for_native(pointer)
        if screen is None:
            return None
        point = from_native(pointer, screen)
        area = screen.availableGeometry()
        size = QRect(0, 0, 260, 40).size()
        origin = point - QPoint(size.width()//2, size.height()+8)
        if origin.y() < area.top():
            origin.setY(point.y()+8)
        box = QRect(clamp(origin, size, area), size)
        anchor = self.anchor(screen, box, False)
        if not anchor:
            return None
        web.show_entry(anchor, capsule=True)
        core._chip.update(visible=True, rect=rect, pill_rect=tuple(anchor["field_rect"]),
                          anchor_point=pointer, hiding=False)
        return target

    @staticmethod
    def _location_key(sample):
        # Ephemeral, bounded and geometry-only. Nothing is written to a profile.
        return sample.target, sample.editor, sample.field, sample.window

    def _can_adjust(self):
        web = self.runtime()
        latest = self.probe.latest if self.probe else self.context
        return bool(web and web.ready and not web.closed and self.placement and not self.expanded
                    and "tab" in web.surface_ids and not web.entry_blocked()
                    and self.placement_mode == trigger_mode(self.core._cfg)
                    and self.current(latest) and self.same_field(self.context, latest))

    def move(self, point):
        if not self._can_adjust():
            self.hide_entries()
            return
        screen = screen_for_native(point)
        if not screen:
            self.hide_entries()
            return
        area = screen.availableGeometry()
        safe = area.adjusted(8, 13, -8, -13)
        if safe.width() < SIZE or safe.height() < SIZE:
            self.hide_entries()
            return
        size = QRect(0, 0, SIZE, SIZE).size()
        box = QRect(clamp(from_native(point, screen), size, safe), size)
        anchor = self.anchor(screen, box, False)
        if not anchor:
            self.hide_entries()
            return
        self._hover(False)
        self.dismiss_guide()
        self.side = "left" if area.right() - box.right() < 210 and box.left() - area.left() > 210 else "right"
        self.placement = screen, box, False
        key = self._location_key(self.context)
        self.moved.pop(key, None)
        self.moved[key] = (screen, box, self.side)
        if len(self.moved) > 8:
            self.moved.pop(next(iter(self.moved)))
        self.runtime().show_entry(anchor, side=self.side)

    def dismiss_guide(self):
        web = self.runtime()
        if web and web.models.get("notice", {}).get("guide"):
            web._dismiss("notice")
        self.core._chip["dot_guide"] = False

    def shortcut_sheet(self):
        if not self._can_adjust():
            self.hide_entries()
            return
        web = self.runtime()
        if web.models.get("notice", {}).get("guide"):
            self.dismiss_guide()
            return
        self._hover(False)
        if "notice" in web.surface_ids:
            # Never displace a pending undo or destructive confirmation.
            if web.models["notice"].get("action"):
                return
            web._dismiss("notice")
        self.core._chip["dot_guide"] = True
        web.show_shortcut_guide()

    def open(self):
        sample = self.context
        web = self.runtime()
        latest = self.probe.latest if self.probe else sample
        if (not self.placement or self.expanded or not self.current(sample) or web.entry_blocked()
                or not self.current(latest) or not self.same_field(sample, latest)):
            self.hide_entries()
            return
        self.context = sample = latest
        screen, box, docked = self.placement
        if screen not in QGuiApplication.screens():
            self.hide_entries()
            return
        anchor = self.anchor(screen, box, docked)
        if anchor:
            self.request = None
            self.expanded = sample
            self.core._chip["dot_expanded"] = True
            self._hover(False)
            self.dismiss_guide()
            web.show_entry(anchor, capsule=True, side=self.side)

    def outside_mouse_down(self, point):
        if not self.expanded and not self.core._chip.get("dot_guide"):
            return
        # The mouse hook posts the down before WebView2 reports a click. Do not close
        # on our own HWND, even when the shell has clamped its bounds at the screen edge.
        user = self.core.user32
        user.WindowFromPoint.argtypes = [wintypes.POINT]
        user.WindowFromPoint.restype = wintypes.HWND
        hwnd = user.WindowFromPoint(wintypes.POINT(*point))
        if not self.core._is_own_hwnd(hwnd):
            self.dismiss_guide()
            if self.expanded:
                self.collapse()

    def matches(self, initial):
        latest = self.probe.latest if self.probe else self.context
        return bool(initial and self.current(latest) and latest.target == initial.target
                    and latest.editor == initial.editor)

    def continuation_origin(self):
        web = self.runtime()
        initial = self.expanded
        if initial is None and web and trigger_mode(self.core._cfg) == "legacy":
            if self.context and self.context.target == web.edge_target:
                initial = self.context
        probe = self.probe
        if not initial or not probe or not self.matches(initial):
            return None
        return initial.target, lambda: self.probe is probe and probe.recheck(initial)

    def optimize(self):
        web = self.runtime()
        if self.expanded:
            initial = self.expanded
            self.close()
        elif web and web.edge_target:
            initial = self.context
            origin = web.edge_target
            web._hide_entries()
            if not initial or initial.target != origin or trigger_mode(self.core._cfg) != "legacy":
                return True
        else:
            return False

        if not self.context or not self.matches(initial) or self.context.signature != initial.signature:
            self.runtime().notice(self.core.tr("dot_no_text"), "warn")
            return True
        probe = self.probe

        def still_matches():
            if probe and (probe is not self.probe or not probe.recheck(initial)):
                return False
            return self.runtime() is web and web.ready and not web.closed and self.matches(initial)

        self.reserved = True
        self.reserved_until = self.clock() + 1
        self.runtime().submit(lambda: self.core.process_selection(
            select_field=True, expected_target=initial.target, validate_editor=still_matches))
        return True
