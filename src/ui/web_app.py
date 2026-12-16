"""WebView2-only backend. Qt supplies a main loop and timers, never a UI fallback."""

from __future__ import annotations

from collections import deque
import ctypes
from ctypes import wintypes
import logging
import signal
import sys
import threading

from PySide6.QtCore import QObject, Signal, Qt, QTimer
from PySide6.QtWidgets import QApplication

from product import DISPLAY

from .web_dots import WebDotController
from .web_hotkeys import WebHotkeys
from .web_runtime import WebRuntime
from .web_settings import is_live
from .web_shell import ShellProcess


def _router_log(message: str) -> None:
    logging.getLogger("prompt_optimizer.web_app").info(message)


def _reason(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


class WebRouter:
    """Serialize UI events on the main loop and bound the queue during shell startup/recovery."""

    def __init__(self, core, *, post, submit, shell_factory, runtime_factory, log=None, fatal=None):
        self.core = core
        self._fatal = fatal or (lambda: None)
        self._post = post
        self._submit = submit
        self._shell_factory = shell_factory
        self._runtime_factory = runtime_factory
        self._log = log or _router_log
        self._main_thread = threading.get_ident()
        self._lock = threading.Lock()
        self.shell = None
        self.web = None
        self.failed = False
        self.reason = None
        self._stopping = False
        self._restart_used = False
        self._restarting = False
        self._booting = False
        self._held = deque(maxlen=64)

    def dispatch(self, event) -> None:
        if threading.get_ident() != self._main_thread:
            self._post(lambda: self.dispatch(event))
            return
        if self.failed or self._stopping:
            return
        web = self.web
        if web is not None and web.ready and not web.closed:
            try:
                web.dispatch(event)
            except Exception as exc:
                self._log(f"web dispatch {event[0]}: {type(exc).__name__}")
            return
        if event[0] in {"chip_track", "dot_outside_press"}:
            return  # Never replay stale pointer activity.
        if event[0] == "restore_settings":
            previous = next((item for item in self._held if item[0] == "restore_settings"), None)
            if previous is not None:
                self._held.remove(previous)
        if len(self._held) == self._held.maxlen:
            self._fail("web startup queue exhausted")
            return
        self._held.append(event)

    def _release_held(self, attempts=0):
        if self.failed or self._stopping:
            self._held.clear()
            return
        if not self.web or self.web.closed:
            return
        if not self.web.ready:
            if attempts < 40:
                self._post(lambda: self._release_held(attempts + 1))
            else:
                self._fail("web runtime did not finish its handshake")
            return
        events = list(self._held)
        self._held.clear()
        for event in events:
            self.dispatch(event)

    # ----- shell lifecycle ---------------------------------------------
    def start(self) -> None:
        self._submit(self._boot)

    def close(self) -> None:
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
            shell, self.shell = self.shell, None
        self._held.clear()
        if self.web:
            self.web.dispose()
        self._close_shell(shell)
        self.core._web_shell_pid = None

    def _boot(self) -> None:
        reason = "the native shell is unavailable"
        with self._lock:
            self._booting = True
        try:
            for _attempt in range(2):
                try:
                    self._boot_once()
                    return
                except Exception as exc:
                    reason = _reason(exc)
                    self._log(f"web shell start failed: {reason}")
                    self._close_current()
        finally:
            with self._lock:
                self._booting = False
        self._fail(reason)

    def _boot_once(self) -> None:
        shell = None
        try:
            shell = self._shell_factory(lambda reason: self._shell_closed(shell, reason))
            runtime = self._runtime_factory(shell, self._runtime_closed)
            with self._lock:
                if self._stopping:
                    raise RuntimeError("web UI is shutting down")
                self.shell, self.web = shell, runtime
            shell.start()
            self.core._web_shell_pid = getattr(shell, "pid", None)
            shell.wait_ready()
            if getattr(shell, "closed", False):
                raise RuntimeError("the shell pipe closed during the handshake")
        except Exception:
            self._close_current()
            raise
        self._log("web shell ready")
        self._post(self._release_held)

    def _close_current(self) -> None:
        with self._lock:
            shell, self.shell = self.shell, None
            self.web = None
        self._close_shell(shell)

    def _close_shell(self, shell) -> None:
        if shell is None:
            return
        try:
            shell.close()
        except Exception as exc:
            self._log(f"web shell close failed: {type(exc).__name__}")

    def _shell_closed(self, shell, reason: str) -> None:
        # A late callback from a retired process must not kill its replacement.
        with self._lock:
            if self._stopping or shell is not self.shell:
                return
            web = self.web
        self._log(f"web shell pipe dropped: {reason}")
        self._post(lambda: self._disconnect_web(web))

    def _disconnect_web(self, expected) -> None:
        if self._stopping or self.failed or self.web is not expected or expected.closed:
            return
        web = self.web
        if web is not None and not getattr(web, "closed", False):
            web.disconnect()
        else:
            self._runtime_closed()

    def _runtime_closed(self) -> None:
        """``WebRuntime.disconnect`` finished: run at most one restart."""
        with self._lock:
            if self._stopping or self.failed or self._restarting:
                return
            if self._restart_used:
                fail_reason = "the web shell disconnected again after its restart"
                start_restart = False
            else:
                self._restart_used = True
                self._restarting = True
                start_restart = True
                fail_reason = ""
        if not start_restart:
            self._fail(fail_reason)
            return
        self._log("web shell disconnected; restarting once")
        self._submit(self._restart)

    def _restart(self) -> None:
        with self._lock:
            self._booting = True
        try:
            self._boot_once()
        except Exception as exc:
            reason = _reason(exc)
            self._log(f"web shell restart failed: {reason}")
            self._fail(reason)
        else:
            self._log("web shell restarted")
            # An interrupted first run has no saved scenario. Reopen only the
            # setup UI, never replay an old selection or a privileged action.
            if getattr(self.core, "get_scenario", lambda: True)() is None:
                self._post(lambda: self.dispatch(("onboarding",)))
        finally:
            with self._lock:
                self._booting = False
                self._restarting = False

    def _fail(self, reason: str) -> None:
        with self._lock:
            if self.failed or self._stopping:
                return
            self.failed = True
            self.reason = reason
        self._log(f"web UI failed: {reason}")
        self._post(self._fatal)


class _UiBridge(QObject):
    """Queued hop from any thread onto the Qt main thread."""

    incoming = Signal(object)
    posted = Signal(object)
    native_finished = Signal(int)


# ----- monitor name ------------------------------------------------------
class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


_monitor_user32 = None
_monitor_lock = threading.Lock()


def _monitor_api():
    global _monitor_user32
    with _monitor_lock:
        if _monitor_user32 is None:
            handle = ctypes.WinDLL("user32", use_last_error=True)
            handle.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
            handle.MonitorFromPoint.restype = wintypes.HANDLE
            handle.GetMonitorInfoW.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(_MONITORINFOEXW)]
            handle.GetMonitorInfoW.restype = wintypes.BOOL
            _monitor_user32 = handle
        return _monitor_user32


def monitor_at(point):
    """Return the monitor device name for a screen point, or ``None``."""
    if sys.platform != "win32" or not point:
        return None
    try:
        handle = _monitor_api()
        monitor = handle.MonitorFromPoint(
            wintypes.POINT(int(point[0]), int(point[1])), 2)  # MONITOR_DEFAULTTONEAREST
        if not monitor:
            return None
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if not handle.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        name = str(info.szDevice)
        return name or None
    except (OSError, AttributeError, ValueError, TypeError, ctypes.ArgumentError):
        return None


def run(core, *, open_settings=False, tray_executable=None):
    """Own Qt on the main thread, the Win32 pump on one worker, the shell on another."""
    prev_fg = core.user32.GetForegroundWindow()
    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName(DISPLAY)
    app.setQuitOnLastWindowClosed(False)
    bridge = _UiBridge()
    submit = lambda fn: threading.Thread(target=fn, daemon=True).start()

    def post(fn):
        bridge.posted.emit(fn)

    def run_posted(fn):
        try:
            fn()
        except Exception as exc:
            try:
                core.log(f"web UI post failed: {type(exc).__name__}")
            except Exception:
                pass

    def runtime_factory(shell, runtime_closed):
        return WebRuntime(core, shell, submit=submit, post=post, dots=dots,
                          restore_editor=core._return_to_editor, monitor_at=monitor_at,
                          on_disconnect=runtime_closed, quit_app=app.quit)

    def shell_factory(on_closed):
        return ShellProcess(on_closed=on_closed, logger=core.log)

    router = WebRouter(
        core, fatal=lambda: app.exit(2), post=post, submit=submit,
        shell_factory=shell_factory, runtime_factory=runtime_factory, log=core.log)

    dots = WebDotController(core, lambda: router.web)
    bridge.incoming.connect(router.dispatch, Qt.ConnectionType.QueuedConnection)
    bridge.posted.connect(run_posted, Qt.ConnectionType.QueuedConnection)
    core._ui_sink = bridge.incoming.emit
    core._web_hotkeys = WebHotkeys(core, post)
    bridge.native_finished.connect(app.exit, Qt.ConnectionType.QueuedConnection)
    registered = threading.Event()
    services_started = threading.Event()

    def native():
        registered_input = False
        code = 1
        try:
            registered_input = core._register_input()
            if not registered_input:
                return
            registered.set()
            mouse_on = core.start_mouse_hook()
            # An explicit tray click can already be opening a window while the
            # input worker starts. Don't return focus to the pre-launch editor.
            core._start_services(None if open_settings or tray is not None else prev_fg, mouse_on)
            services_started.set()
            shortcut_conflict = "in_use" in core._web_hotkeys.view()["shortcut_states"].values()
            if shortcut_conflict and core.get_scenario():
                event = ("shortcut_conflict",)
            else:
                event = ("settings" if open_settings and core.get_scenario() else "onboarding",)
            sink = core._ui_sink
            if sink is not None:
                sink(event)
            core._pump_input()
            code = 0
        except Exception as exc:
            core.log(f"Win32 input loop error: {type(exc).__name__}")
        finally:
            if registered_input:
                core._release_input()
            bridge.native_finished.emit(code)

    thread = threading.Thread(target=native, name="win32-input", daemon=True)
    # The event loop must periodically return to Python to deliver console Ctrl+C.
    pulse = QTimer(bridge)
    tray = None

    def tick():
        web = router.web
        ready = bool(web and web.ready and not web.closed)
        if ready:
            web.tick()
        if tray is not None:
            if ready and services_started.is_set():
                status = "tray_ready"
            else:
                status = "tray_recovering" if router._restart_used else "tray_starting"
            tray.update(status)

    pulse.timeout.connect(tick)
    previous_interrupt = signal.signal(signal.SIGINT, lambda *_: app.quit())
    try:
        if tray_executable is not None and sys.platform == "win32" and is_live():
            try:
                from .web_tray import NotificationIcon
                tray = NotificationIcon(tray_executable, core, post=post, quit_app=app.quit,
                                        open_settings=lambda source: router.dispatch(("restore_settings", source)))
                tray.update("tray_starting")
            except Exception as exc:
                core.log(f"Windows notification icon unavailable: {type(exc).__name__}")
                if tray is not None:
                    tray.close()
                    tray = None
        dots.start()
        router.start()
        thread.start()
        pulse.start(150)
        code = app.exec()
    finally:
        pulse.stop()
        if tray is not None:
            tray.close()
        dots.stop()
        signal.signal(signal.SIGINT, previous_interrupt)
        if thread.is_alive():
            registered.wait(timeout=.5)
        if registered.is_set() and thread.is_alive():
            post_message = core.user32.PostThreadMessageW
            post_message.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
            post_message.restype = wintypes.BOOL
            post_message(thread.native_id, core.WM_QUIT, 0, 0)
            thread.join(timeout=1.5)
        router.close()
        bridge.native_finished.disconnect()
        core._ui_sink = None
        core._web_hotkeys = None
    if router.failed or code:
        core._report_ui_failure("input_unavailable" if not registered.is_set() and not router.failed else "web_stopped")
        return code or 2
    return 0
