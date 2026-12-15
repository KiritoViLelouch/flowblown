"""Windows notification icon owned by the existing Qt main loop."""

import ctypes as C
from ctypes import wintypes as W
from time import monotonic

from product import DISPLAY
from .web_hotkeys import QUIT_SHORTCUT


WINDOW_CLASS = "FlowBlown.NotificationIcon"
ICON_ID = 1
CALLBACK = 0x8000 + 83  # WM_APP; distinct from the input worker's messages.
NIN_SELECT, NIN_KEYSELECT = 0x0400, 0x0401
WM_CONTEXTMENU = 0x007B

NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETFOCUS, NIM_SETVERSION = range(5)
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_SHOWTIP = 0x01, 0x02, 0x04, 0x80
NOTIFYICON_VERSION_4 = 4
OPEN_SETTINGS, SHORTCUT_GUIDE, QUIT = 1, 2, 3
RETRY_DELAYS = (0.25, 0.75, 1.5, 3.0)

LRESULT = C.c_ssize_t
WNDPROC = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


class _WNDCLASSW(C.Structure):
    _fields_ = [
        ("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int),
        ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
        ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH), ("lpszMenuName", W.LPCWSTR),
        ("lpszClassName", W.LPCWSTR),
    ]


class _GUID(C.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD), ("Data4", W.BYTE * 8)]


class _NOTIFYICONDATAW(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT),
        ("uCallbackMessage", W.UINT), ("hIcon", W.HICON), ("szTip", W.WCHAR * 128),
        ("dwState", W.DWORD), ("dwStateMask", W.DWORD), ("szInfo", W.WCHAR * 256),
        ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD),
        ("guidItem", _GUID), ("hBalloonIcon", W.HICON),
    ]


class _NOTIFYICONIDENTIFIER(C.Structure):
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("guidItem", _GUID)]


class _Win32:
    def __init__(self):
        user = C.WinDLL("user32", use_last_error=True)
        shell = C.WinDLL("shell32", use_last_error=True)
        kernel = C.WinDLL("kernel32", use_last_error=True)

        def bind(dll, name, result, *arguments):
            function = getattr(dll, name)
            function.restype = result
            function.argtypes = arguments
            setattr(self, name, function)

        bind(kernel, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)
        bind(user, "RegisterClassW", W.ATOM, C.POINTER(_WNDCLASSW))
        bind(user, "UnregisterClassW", W.BOOL, W.LPCWSTR, W.HINSTANCE)
        bind(user, "RegisterWindowMessageW", W.UINT, W.LPCWSTR)
        bind(user, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
             C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID)
        bind(user, "DefWindowProcW", LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        bind(user, "DestroyWindow", W.BOOL, W.HWND)
        bind(user, "DestroyIcon", W.BOOL, W.HICON)
        bind(user, "CreatePopupMenu", W.HMENU)
        bind(user, "AppendMenuW", W.BOOL, W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR)
        bind(user, "DestroyMenu", W.BOOL, W.HMENU)
        bind(user, "TrackPopupMenu", W.BOOL, W.HMENU, W.UINT, C.c_int, C.c_int,
             C.c_int, W.HWND, C.POINTER(W.RECT))
        bind(user, "SetForegroundWindow", W.BOOL, W.HWND)
        bind(user, "GetForegroundWindow", W.HWND)
        bind(user, "GetCursorPos", W.BOOL, C.POINTER(W.POINT))
        bind(user, "PostMessageW", W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        bind(user, "MessageBoxW", C.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)
        bind(shell, "ExtractIconExW", W.UINT, W.LPCWSTR, C.c_int, C.POINTER(W.HICON),
             C.POINTER(W.HICON), W.UINT)
        bind(shell, "Shell_NotifyIconW", W.BOOL, W.DWORD, C.POINTER(_NOTIFYICONDATAW))
        bind(shell, "Shell_NotifyIconGetRect", C.c_long, C.POINTER(_NOTIFYICONIDENTIFIER), C.POINTER(W.RECT))


def _shortcut_lines(core):
    hotkeys = core._web_hotkeys.view()
    statuses = dict(in_use="tray_conflict", inactive="tray_inactive", unset="tray_unbound")
    labels = dict(optimize="optimize_this_text", capsule="tray_capsule", reopen="tray_reopen",
                  settings="tray_settings", quit="tray_quit")
    shortcuts = dict(hotkeys["shortcuts"], quit=QUIT_SHORTCUT)
    states = dict(hotkeys["shortcut_states"], quit="active" if core._exit_guard_ready() else "inactive")
    for action, label in labels.items():
        shortcut, state = shortcuts[action], states[action]
        note = statuses.get(state)
        if action == "capsule" and state == "active" and hotkeys["capsule_fallback"]:
            note = "tray_alternate"
        value = shortcut or core.tr("tray_unbound")
        if shortcut and note:
            value += f" ({core.tr(note)})"
        yield f"{core.tr(label)}  ·  {value}"


class NotificationIcon:
    """Create, maintain and destroy one HWND/uID pair on the Qt main thread."""

    def __init__(self, executable, core, *, open_settings, quit_app, post):
        self._api = _Win32()
        self._core = core
        self._open_settings = open_settings
        self._quit_app = quit_app
        self._post = post
        self._instance = self._api.GetModuleHandleW(None)
        self._registered_class = False
        self._callback = WNDPROC(self._window_proc)
        self._icon = W.HICON()
        self.hwnd = None
        self._visible_tip = None
        self._retry_index = 0
        self._retry_at = 0.0
        self._menu_open = False
        try:
            self._taskbar_created = self._api.RegisterWindowMessageW("TaskbarCreated")
            if not self._taskbar_created:
                raise C.WinError(C.get_last_error())
            self._api.ExtractIconExW(str(executable), 0, None, C.byref(self._icon), 1)
            if not self._icon:
                raise OSError("Embedded notification icon unavailable")
            window_class = _WNDCLASSW(lpfnWndProc=self._callback, hInstance=self._instance,
                                     lpszClassName=WINDOW_CLASS)
            self._registered_class = bool(self._api.RegisterClassW(C.byref(window_class)))
            if not self._registered_class:
                raise C.WinError(C.get_last_error())
            # A hidden top-level WS_POPUP receives Explorer's TaskbarCreated broadcast.
            self.hwnd = self._api.CreateWindowExW(0x80, WINDOW_CLASS, "", 0x80000000,
                                                  0, 0, 0, 0, None, None, self._instance, None)
            if not self.hwnd:
                raise C.WinError(C.get_last_error())
        except Exception:
            self.close()
            raise

    def _notify(self, command, *, flags=0, tip="", version=0):
        data = _NOTIFYICONDATAW(cbSize=C.sizeof(_NOTIFYICONDATAW), hWnd=self.hwnd, uID=ICON_ID,
                               uFlags=flags, uCallbackMessage=CALLBACK, hIcon=self._icon,
                               szTip=tip, uVersion=version)
        return bool(self._api.Shell_NotifyIconW(command, C.byref(data)))

    def update(self, status):
        if not self.hwnd:
            return
        tip = f"{DISPLAY} · {self._core.tr(status)}"
        if tip == self._visible_tip:
            return
        if self._visible_tip is not None:
            if self._notify(NIM_MODIFY, flags=NIF_TIP | NIF_SHOWTIP, tip=tip):
                self._visible_tip = tip
                return
            self._visible_tip = None
        now = monotonic()
        if now < self._retry_at:
            return
        flags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
        # TaskbarCreated can also be broadcast on a DPI change. Update the same
        # identity if Explorer already has it.
        if (self._notify(NIM_ADD, flags=flags, tip=tip) or
                self._notify(NIM_MODIFY, flags=flags, tip=tip)):
            if self._notify(NIM_SETVERSION, version=NOTIFYICON_VERSION_4):
                self._visible_tip = tip
                self._retry_index = 0
                self._retry_at = 0.0
                return
            self._notify(NIM_DELETE)
        if self._retry_index == len(RETRY_DELAYS):
            self._retry_at = float("inf")
            self._core.log("Windows notification icon registration failed")
        else:
            self._retry_at = now + RETRY_DELAYS[self._retry_index]
            self._retry_index += 1

    def close(self):
        if self.hwnd:
            self._notify(NIM_DELETE)
            self._api.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self._registered_class:
            self._api.UnregisterClassW(WINDOW_CLASS, self._instance)
            self._registered_class = False
        if self._icon:
            self._api.DestroyIcon(self._icon)
            self._icon = W.HICON()

    def _window_proc(self, hwnd, message, wparam, lparam):
        if message == self._taskbar_created:
            self._visible_tip = None
            self._retry_index = 0
            self._retry_at = 0.0
            return 0
        if message == CALLBACK and ((lparam >> 16) & 0xffff) == ICON_ID:
            try:
                event = lparam & 0xffff
                if event in (NIN_SELECT, NIN_KEYSELECT):
                    self._api.SetForegroundWindow(hwnd)
                    self._post_settings()
                elif event == WM_CONTEXTMENU and not self._menu_open:
                    self._show_menu()
            except Exception as exc:
                self._core.log(f"Windows notification icon callback failed: {type(exc).__name__}")
            return 0
        return self._api.DefWindowProcW(hwnd, message, wparam, lparam)

    def _menu_position(self):
        identity = _NOTIFYICONIDENTIFIER(cbSize=C.sizeof(_NOTIFYICONIDENTIFIER), hWnd=self.hwnd, uID=ICON_ID)
        rect = W.RECT()
        if self._api.Shell_NotifyIconGetRect(C.byref(identity), C.byref(rect)) == 0:
            return (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2
        point = W.POINT()
        self._api.GetCursorPos(C.byref(point))
        return point.x, point.y

    def _show_menu(self):
        menu = self._api.CreatePopupMenu()
        if not menu:
            return
        self._menu_open = True
        try:
            for command, label in ((OPEN_SETTINGS, "tray_settings"), (SHORTCUT_GUIDE, "tray_shortcuts"),
                                   (QUIT, "tray_quit")):
                if not self._api.AppendMenuW(menu, 0, command, self._core.tr(label)):
                    return
            x, y = self._menu_position()
            self._api.SetForegroundWindow(self.hwnd)
            # TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON
            command = self._api.TrackPopupMenu(menu, 0x0182, x, y, 0, self.hwnd, None)
            self._api.PostMessageW(self.hwnd, 0, 0, 0)  # WM_NULL, required for repeat context menus.
        finally:
            self._api.DestroyMenu(menu)
            self._menu_open = False
        action = {SHORTCUT_GUIDE: self._show_shortcuts, QUIT: self._quit_app}
        if command == OPEN_SETTINGS:
            self._post_settings()
        elif command in action:
            self._post(action[command])
        else:
            self._notify(NIM_SETFOCUS)

    def _post_settings(self):
        source = self._api.GetForegroundWindow() or 0
        self._post(lambda: self._open_settings(source))

    def _show_shortcuts(self):
        if not self.hwnd:
            return
        title = f"{DISPLAY} · {self._core.tr('tray_shortcuts')}"
        self._api.MessageBoxW(self.hwnd, "\n".join(_shortcut_lines(self._core)), title, 0x00010000)
        self._notify(NIM_SETFOCUS)
