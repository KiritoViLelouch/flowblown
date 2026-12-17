"""Trigger settings and bounded, text-free Win32 context inspection."""

from dataclasses import dataclass
import ctypes
from ctypes import wintypes
import time

from windows_uia_edit import scoped_chromium_ranges


MODES = ("hybrid", "inline", "docked", "shortcut", "legacy")


def trigger_mode(settings):
    value = settings.get("trigger_mode")
    return value if value in MODES else "hybrid"


@dataclass(frozen=True)
class Context:
    foreground: int
    stamp: float
    safe: bool = False
    target: tuple[int, int] | None = None
    window: tuple[int, int, int, int] | None = None
    field: tuple[int, int, int, int] | None = None
    anchor: tuple[int, int, int, int] | None = None
    editor: tuple = ()
    ime: bool = False
    maximized_client: tuple[int, int, int, int] | None = None

    @property
    def signature(self):
        return (self.foreground, self.target, self.window, self.field, self.anchor, self.editor,
                self.ime, self.maximized_client)


class NativeContext:
    """Created on Windows. Slow accessibility reads belong to one COM worker."""

    def __init__(self, core):
        self.core = core
        self.user = user = core.user32
        self.kernel = kernel = core.kernel32
        self.security = security = ctypes.WinDLL("advapi32", use_last_error=True)
        self.shell = shell = ctypes.WinDLL("shell32", use_last_error=True)
        self.enumerator = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        handle, arg = wintypes.HANDLE, wintypes.DWORD
        bind = (
            (user.OpenInputDesktop, (arg, wintypes.BOOL, arg), handle),
            (user.CloseDesktop, (handle,), wintypes.BOOL),
            (user.GetUserObjectInformationW, (handle, ctypes.c_int, wintypes.LPVOID, arg, ctypes.POINTER(arg)), wintypes.BOOL),
            (user.SendMessageTimeoutW, (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                        wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)),
             ctypes.c_ssize_t),
            (user.IsZoomed, (wintypes.HWND,), wintypes.BOOL),
            (user.GetClientRect, (wintypes.HWND, ctypes.POINTER(wintypes.RECT)), wintypes.BOOL),
            (user.IsWindowVisible, (wintypes.HWND,), wintypes.BOOL),
            (user.IsChild, (wintypes.HWND, wintypes.HWND), wintypes.BOOL),
            (user.EnumThreadWindows, (arg, self.enumerator, wintypes.LPARAM), wintypes.BOOL),
            (kernel.OpenProcess, (arg, wintypes.BOOL, arg), handle),
            (kernel.CloseHandle, (handle,), wintypes.BOOL),
            (kernel.GetCurrentProcess, (), handle),
            (security.OpenProcessToken, (handle, arg, ctypes.POINTER(handle)), wintypes.BOOL),
            (security.GetTokenInformation, (handle, arg, wintypes.LPVOID, arg, ctypes.POINTER(arg)), wintypes.BOOL),
            (security.GetSidSubAuthorityCount, (wintypes.LPVOID,), ctypes.POINTER(ctypes.c_ubyte)),
            (security.GetSidSubAuthority, (wintypes.LPVOID, arg), ctypes.POINTER(arg)),
            (shell.SHQueryUserNotificationState, (ctypes.POINTER(ctypes.c_int),), ctypes.c_long),
        )
        for function, arguments, result in bind:
            function.argtypes, function.restype = arguments, result
        self.integrity = self._integrity(kernel.GetCurrentProcess())

    def _integrity(self, process):
        token = wintypes.HANDLE()
        if not self.security.OpenProcessToken(process, 0x0008, ctypes.byref(token)):
            return None
        try:
            size = wintypes.DWORD()
            self.security.GetTokenInformation(token, 25, None, 0, ctypes.byref(size))
            if not 0 < size.value <= 4096:
                return None
            buffer = ctypes.create_string_buffer(size.value)
            if not self.security.GetTokenInformation(token, 25, buffer, size, ctypes.byref(size)):
                return None
            sid = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p)).contents
            if not sid:
                return None
            count = self.security.GetSidSubAuthorityCount(sid)[0]
            return self.security.GetSidSubAuthority(sid, count - 1)[0] if count else None
        finally:
            self.kernel.CloseHandle(token)

    def _desktop_safe(self):
        desktop = self.user.OpenInputDesktop(0, False, 0x0001)
        if not desktop:
            return False
        try:
            name = ctypes.create_unicode_buffer(128)
            length = wintypes.DWORD()
            return bool(self.user.GetUserObjectInformationW(desktop, 2, name, ctypes.sizeof(name),
                                                             ctypes.byref(length))) and name.value == "Default"
        finally:
            self.user.CloseDesktop(desktop)

    def _class_name(self, window):
        name = ctypes.create_unicode_buffer(256)
        self.user.GetClassNameW(window, name, len(name))
        return name.value.casefold()

    def _ime_visible(self, thread, info):
        if info.flags & 0x1E or info.menu or info.move:
            return True
        visible = False

        @self.enumerator
        def inspect(window, _):
            nonlocal visible
            if self.user.IsWindowVisible(window):
                name = self._class_name(window)
                visible = "ime" in name or name in ("cicero ui wndframe", "msctf candidate")
            return not visible

        self.user.EnumThreadWindows(thread, inspect, 0)
        return visible

    def _maximized_client(self, hwnd):
        # A maximized normal window can extend past every display edge, e.g.
        # with an auto-hidden taskbar. Only trust its actual mapped client area.
        rect = wintypes.RECT()
        if not self.user.IsZoomed(hwnd) or not self.user.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        origin = wintypes.POINT()
        if not self.user.ClientToScreen(hwnd, ctypes.byref(origin)) or not as_box(rect):
            return None
        return origin.x, origin.y, origin.x + rect.right, origin.y + rect.bottom

    def _native_caret(self, info):
        if not info.caret or info.caret != info.focus:
            return None
        start = wintypes.POINT(info.rect.left, info.rect.top)
        end = wintypes.POINT(info.rect.right, info.rect.bottom)
        if self.user.ClientToScreen(info.caret, ctypes.byref(start)) and self.user.ClientToScreen(info.caret, ctypes.byref(end)):
            return start.x, start.y, max(end.x, start.x + 1), end.y
        return None

    def _note(self, message):
        """Log a text-free reason once per change, so a held-back Dot-first is visible in runs.log."""
        if getattr(self, "_last_note", None) != message:
            self._last_note = message
            try:
                self.core.log(message)
            except Exception:
                pass

    def _uia_editor(self, pids):
        return self._inspect_editor(self.core.auto.GetFocusedControl(), pids)

    def _inspect_editor(self, ctrl, pids):
        auto = self.core.auto
        # UIA may still return the previous element during a focus handoff.
        # A writable ValuePattern alone does not establish keyboard focus.
        if (not ctrl or ctrl.ProcessId not in pids or ctrl.IsPassword is not False
                or ctrl.HasKeyboardFocus is not True):
            return False, None, None, ()
        if ctrl.ControlTypeName not in ("EditControl", "DocumentControl", "GroupControl"):
            return False, None, None, ()
        if ctrl.IsEnabled is not True or ctrl.IsOffscreen is not False:
            return False, None, None, ()
        value = ctrl.GetPattern(auto.PatternId.ValuePattern)
        if value is not None and value.IsReadOnly is not False:
            return False, None, None, ()
        editor = tuple(ctrl.GetRuntimeId() or ())
        if not editor:
            return False, None, None, ()
        pattern = ctrl.GetPattern(auto.PatternId.TextPattern)
        selection = (pattern.GetSelection() or []) if pattern else []
        # Some rich composers expose only TextPattern. Require an affirmative
        # writable range on that exact focused element. Never read its text.
        if ctrl.ControlTypeName == "GroupControl":
            if scoped_chromium_ranges(auto, ctrl, pattern, selection, editor) is None:
                return False, None, None, ()
        elif value is None:
            if (not 1 <= len(selection) <= 8
                    or not all(r.GetAttributeValue(auto.TextAttributeId.IsReadOnlyAttribute) is False
                               for r in selection)):
                return False, None, None, ()
        field = as_box(ctrl.BoundingRectangle)
        boxes = [as_box(rect, caret=True) for text_range in selection[:8] for rect in text_range.GetBoundingRectangles()[:32]]
        boxes = [box for box in boxes if box]
        anchor = ((min(r[0] for r in boxes), min(r[1] for r in boxes),
                   max(r[2] for r in boxes), max(r[3] for r in boxes)) if boxes else None)
        if ctrl.HasKeyboardFocus is not True:
            return False, None, None, ()
        return True, field, anchor, editor

    def sample(self):
        core, user = self.core, self.user
        started = time.monotonic()
        fg = user.GetForegroundWindow()
        denied = Context(fg, started)
        if not fg or core._is_own_hwnd(fg) or not self._desktop_safe():
            return denied
        state = ctypes.c_int()
        # 5 accepts notifications, 6 quiet time, 7 Store app. 2 (QUNS_BUSY) is reported by Windows 11
        # even with no full-screen window (seen on the owner's desktop, 2026-12-12), and silently hid
        # every dot; the full-screen case it stands for is rejected by DotController.refresh from the
        # foreground window's own bounds. Locked/screen saver (1), exclusive D3D full screen (3) and
        # presentation mode (4) still hide the dots.
        if self.shell.SHQueryUserNotificationState(ctypes.byref(state)) != 0 or state.value not in (2, 5, 6, 7):
            self._note(f"dots held back: Windows notification state {state.value}")
            return denied
        info = core._GuiThreadInfo(size=ctypes.sizeof(core._GuiThreadInfo))
        if not user.GetGUIThreadInfo(0, ctypes.byref(info)) or info.active != fg or not info.focus:
            return denied
        name = self._class_name(info.focus)
        native_edit = name == "edit" or name.startswith("richedit")
        style = user.GetWindowLongW(info.focus, -16)
        if native_edit:
            password_char = ctypes.c_size_t()
            # EM_GETPASSWORDCHAR returns only a mask character, never field contents.
            # EM_SETPASSWORDCHAR can mask a control without the original style bit.
            if (style & (0x20 | 0x800) or
                    not user.SendMessageTimeoutW(info.focus, 0x00D2, 0, 0, 0x0002, 30,
                                                 ctypes.byref(password_char)) or password_char.value):
                return denied
        pid = wintypes.DWORD()
        thread = user.GetWindowThreadProcessId(fg, ctypes.byref(pid))
        if not thread:
            return denied
        process = self.kernel.OpenProcess(0x1000, False, pid)
        if not process:
            return denied
        try:
            integrity = self._integrity(process)
        finally:
            self.kernel.CloseHandle(process)
        if integrity is None or self.integrity is None or integrity > self.integrity:
            return denied
        # Hosted web content (WebView2) keeps its focused window and accessibility provider in a
        # separate browser process. Accept that process only for a focus window inside the
        # foreground window, at no higher integrity than ours (P0-B).
        pids = {pid.value}
        focus_pid = wintypes.DWORD()
        if (user.GetWindowThreadProcessId(info.focus, ctypes.byref(focus_pid)) and focus_pid.value != pid.value
                and user.IsChild(fg, info.focus)):
            hosted = self.kernel.OpenProcess(0x1000, False, focus_pid)
            if hosted:
                try:
                    hosted_integrity = self._integrity(hosted)
                finally:
                    self.kernel.CloseHandle(hosted)
                if hosted_integrity is not None and hosted_integrity <= self.integrity:
                    pids.add(focus_pid.value)
        if core._cfg.get("chip_exclude") and core._is_excluded(core._proc_name_of(fg)):
            return denied
        frame = self._rect(fg)
        if not frame:
            return denied
        field = anchor = None
        editor = ()
        # Native Edit is a bounded fallback even when UIA isn't installed.
        if native_edit and not style & 0x800:
            field, anchor, editor = self._rect(info.focus), self._native_caret(info), (pid.value, info.focus)
        if core.UIA_OK:
            try:
                safe, uia_field, selection, uia_editor = self._uia_editor(pids)
                if not safe:
                    return denied
                if uia_editor:
                    field, anchor, editor = uia_field or field, selection or self._native_caret(info), uia_editor
            except Exception:
                # An interrupted UIA validation is not a positive native match.
                return denied
        elif not native_edit:
            return denied
        if core._selection_target() != (fg, info.focus):
            return denied
        ime = self._ime_visible(thread, info)
        # An authenticated UIA editor can lack reliable bounds. It is still
        # eligible for the edge entry, unlike an unknown or non-editable control.
        target = (fg, info.focus) if editor else None
        return Context(fg, started, True, target, frame, field, anchor, editor, ime,
                       self._maximized_client(fg))

    def _rect(self, window):
        box = wintypes.RECT()
        return as_box(box) if self.user.GetWindowRect(window, ctypes.byref(box)) else None


def as_box(box, *, caret=False):
    left, top, right, bottom = (round(getattr(box, key)) for key in ("left", "top", "right", "bottom"))
    if caret and left == right:
        right += 1
    return (left, top, right, bottom) if left < right and top < bottom else None
