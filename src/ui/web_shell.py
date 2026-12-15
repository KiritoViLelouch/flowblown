"""Windows named-pipe transport and process lifecycle for the native shell (M4.1).

The shell (``PromptOptimizer.Shell.exe``) is the named-pipe *server*; this module
starts it, connects as the client and speaks the M3 contract (UTF-8 NDJSON,
JSON-RPC 2.0) through :class:`ui.contract.py.transport.NDJSONCodec`.

On Windows a synchronous pipe handle serialises reads and writes: a blocking
read in the reader thread would also block ``WriteFile`` from the sender, which
is a deadlock.  The transport therefore runs an asyncio Proactor event loop in
one dedicated daemon thread.  The Proactor uses ``FILE_FLAG_OVERLAPPED`` for
both directions, so the reader can stay parked in ``ReadFile`` while writes are
still delivered.  ``send`` validates and encodes synchronously, then marshals
the bytes into the loop with ``call_soon_threadsafe`` (all actual pipe writes
happen on the loop thread).
"""

from __future__ import annotations

import asyncio
import ctypes
from ctypes import wintypes
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time

from .contract.py.transport import ContractError, NDJSONCodec, encode

CONNECT_TIMEOUT = 10.0
_WEBVIEW2_RUNTIME_GUID = "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
# These are normal windows in the shell; floating surfaces never activate.
_FOREGROUND_SURFACES = frozenset({"review", "settings", "memory", "onboarding", "confirm"})


class ShellUnavailable(RuntimeError):
    """The native shell cannot be used; ``reason`` is safe to log."""

    def __init__(self, reason: object):
        self.reason = str(reason)
        super().__init__(self.reason)


def _default_log(message: str) -> None:
    logging.getLogger("prompt_optimizer.web_shell").info(message)


def _reason(exc: BaseException) -> str:
    text = str(exc).strip()
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _app_dir() -> Path:
    candidate = sys.argv[0] if sys.argv and sys.argv[0] else ""
    if candidate:
        try:
            return Path(candidate).resolve().parent
        except OSError:
            pass
    return Path.cwd()


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _find_shell_exe(explicit: str | os.PathLike | None) -> Path:
    if explicit is not None:
        path = Path(explicit)
        if path.is_file():
            return path.resolve()
        raise ShellUnavailable(f"native shell executable not found: {path}")

    override = os.environ.get("PROMPT_OPT_SHELL")
    if override:
        path = Path(override)
        if path.is_file():
            return path.resolve()
        raise ShellUnavailable(f"native shell executable not found: {path}")

    root = _repo_root()
    candidates = (
        root / "shell/artifacts/bin/PromptOptimizer.Shell/release/PromptOptimizer.Shell.exe",
        _app_dir() / "shell/PromptOptimizer.Shell.exe",
    )
    for path in candidates:
        if path.is_file():
            return path.resolve()
    raise ShellUnavailable(
        "native shell executable not found (set PROMPT_OPT_SHELL or build the shell)")


def _find_web_root(explicit: str | os.PathLike | None) -> Path:
    if explicit is not None:
        path = Path(explicit)
        if (path / "index.html").is_file():
            return path.resolve()
        raise ShellUnavailable(f"web UI build not found: {path / 'index.html'}")

    override = os.environ.get("PROMPT_OPT_WEB_ROOT")
    if override:
        path = Path(override)
        if (path / "index.html").is_file():
            return path.resolve()
        raise ShellUnavailable(f"web UI build not found: {path / 'index.html'}")

    root = _repo_root()
    candidates = (root / "ui/web/dist", _app_dir() / "web")
    for path in candidates:
        if (path / "index.html").is_file():
            return path.resolve()
    raise ShellUnavailable("web UI build not found (set PROMPT_OPT_WEB_ROOT)")


def _resolve_user_data(explicit: str | os.PathLike | None) -> Path:
    if explicit is not None:
        return Path(explicit).resolve()
    override = os.environ.get("PROMPT_OPT_WEBVIEW2_DATA")
    if override:
        return Path(override).resolve()
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return (Path(base) / "PromptOptimizer" / "WebView2").resolve()


def _webview2_available() -> bool:
    """Evergreen WebView2 runtime check through the EdgeUpdate client registry key."""
    if sys.platform != "win32":
        return False
    try:
        import winreg
    except ImportError:  # pragma: no cover - Windows only
        return False
    subkeys = (
        rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_RUNTIME_GUID}",
        rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{_WEBVIEW2_RUNTIME_GUID}",
    )
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for subkey in subkeys:
            try:
                with winreg.OpenKey(root, subkey) as key:
                    value, _kind = winreg.QueryValueEx(key, "pv")
            except OSError:
                continue
            if isinstance(value, str) and value.strip() not in ("", "0.0.0.0"):
                return True
    return False


_user32 = None
_user32_lock = threading.Lock()


def _win_user32():
    global _user32
    with _user32_lock:
        if _user32 is None:
            handle = ctypes.WinDLL("user32", use_last_error=True)
            handle.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
            handle.AllowSetForegroundWindow.restype = wintypes.BOOL
            _user32 = handle
        return _user32


class _ClientProtocol(asyncio.Protocol):
    """Proactor protocol feeding bytes to the owning ShellProcess."""

    def __init__(self, owner: "ShellProcess"):
        self.owner = owner

    def connection_made(self, transport) -> None:
        self.owner._transport_made(transport)

    def data_received(self, data: bytes) -> None:
        self.owner._data_received(data)

    def eof_received(self) -> bool:
        self.owner._pipe_lost("the shell closed the pipe")
        return False

    def connection_lost(self, exc: Exception | None) -> None:
        self.owner._pipe_lost("pipe closed" if exc is None else f"pipe error: {type(exc).__name__}")


class ShellProcess:
    """A started native shell plus its named-pipe transport.

    Implements :class:`ui.contract.py.transport.ShellTransport` (``send`` /
    ``on_message`` / ``close``) and adds process lifecycle and the handshake
    wait.  Message contents are never logged; only method names, frame sizes
    and failure reasons are.
    """

    def __init__(self, *, exe: str | os.PathLike | None = None,
                 web_root: str | os.PathLike | None = None,
                 user_data: str | os.PathLike | None = None,
                 on_closed=None, logger=None, connect_timeout: float = CONNECT_TIMEOUT,
                 extra_args: tuple[str, ...] | list[str] = ()):
        self._extra_args = tuple(str(argument) for argument in extra_args)
        self._exe = _find_shell_exe(exe)
        self._web_root = _find_web_root(web_root)
        self._user_data = _resolve_user_data(user_data)
        if not _webview2_available():
            raise ShellUnavailable("the WebView2 Evergreen runtime is not installed")
        self._log = logger or _default_log
        self.connect_timeout = float(connect_timeout)
        self.on_closed = on_closed
        self._receive = None
        self._ready = threading.Event()
        self._connected = threading.Event()
        self._state = threading.Lock()
        self._codec = NDJSONCodec("from_shell")
        self._closed = False
        self._closed_once = False
        self._closing = False
        self._notified = False
        self._failure: str | None = None
        self._transport = None
        self._loop = None
        self._thread = None
        self._process = None
        self._started = False
        self._pipe_name = ""
        self._pipe_path = ""
        self.versions = None

    # ----- public state -------------------------------------------------
    @property
    def process(self):
        return self._process

    @property
    def pid(self):
        return self._process.pid if self._process is not None else None

    @property
    def pipe_name(self) -> str:
        return self._pipe_name

    @property
    def ready(self) -> bool:
        return self._ready.is_set()

    @property
    def closed(self) -> bool:
        return self._closed

    # ----- ShellTransport ----------------------------------------------
    def on_message(self, callback) -> None:
        self._receive = callback

    def send(self, message) -> None:
        with self._state:
            if self._closed:
                raise ConnectionError("Shell closed")
        frame = encode(message, "to_shell")
        method = str(message.get("method") or "response")
        params = message.get("params")
        if isinstance(params, dict) and (
                (method == "surface.activate" and "activation" not in params)
                or (method == "surface.show" and not params.get("defer_focus")
                    and params.get("type") in _FOREGROUND_SURFACES)):
            self._allow_set_foreground()
        self._write_frame(frame, method)

    def send_raw(self, frame: bytes | str) -> None:
        """Write an already framed line.  Test-only helper for fail-closed checks."""
        if isinstance(frame, str):
            frame = frame.encode()
        self._write_frame(frame, "raw")

    def close(self) -> None:
        with self._state:
            if self._closed_once:
                return
            self._closed_once = True
            self._closing = True
            self._closed = True
        self._close_transport()
        process = self._process
        if process is not None:
            try:
                process.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                try:
                    process.terminate()
                except OSError:
                    pass
                try:
                    process.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    try:
                        process.kill()
                    except OSError:
                        pass
                    try:
                        process.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        pass
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)

    # ----- lifecycle ----------------------------------------------------
    def start(self) -> None:
        with self._state:
            if self._started:
                raise RuntimeError("ShellProcess.start() called twice")
            self._started = True
            if self._closed:
                raise ShellUnavailable("the native shell transport is already closed")
            # Publish the child and I/O thread before close() can collect them.
            self._pipe_name = f"po-shell-{os.getpid()}-{secrets.token_hex(8)}"
            self._pipe_path = rf"\\.\pipe\{self._pipe_name}"
            self._launch()
            self._thread = threading.Thread(target=self._io_main, name="po-shell-io", daemon=True)
            self._thread.start()
        if not self._connected.wait(self.connect_timeout + 1.0):
            reason = "timed out connecting to the native shell pipe"
            with self._state:
                self._failure = self._failure or reason
                self._closed = True
            self.close()
            raise ShellUnavailable(reason)
        if self._failure is not None:
            reason = self._failure
            self.close()
            raise ShellUnavailable(reason)

    def wait_ready(self, timeout: float = 15.0) -> None:
        """Block until ``shell.ready`` arrived (it is still delivered to the callback)."""
        deadline = time.monotonic() + float(timeout)
        while not self._ready.is_set():
            if self._failure is not None:
                raise ShellUnavailable(self._failure)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            self._ready.wait(min(0.05, remaining))
        if self._ready.is_set():
            return
        if self._failure is not None:
            raise ShellUnavailable(self._failure)
        if self._closed:
            raise ShellUnavailable("the native shell closed before shell.ready")
        raise ShellUnavailable("timed out waiting for shell.ready")

    # ----- process / loop ----------------------------------------------
    def _launch(self) -> None:
        log_directory = Path(self._user_data).parent
        try:
            log_directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        log_path = log_directory / "shell.log"
        arguments = [
            str(self._exe), "--pipe", self._pipe_name,
            "--web-root", str(self._web_root),
            "--user-data", str(self._user_data),
            "--parent-pid", str(os.getpid()),
        ]
        arguments.extend(self._extra_args)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        log_file = None
        try:
            log_file = open(log_path, "ab", buffering=0)
        except OSError:
            log_file = subprocess.DEVNULL
        try:
            self._process = subprocess.Popen(
                arguments, stdin=subprocess.DEVNULL, stdout=log_file,
                stderr=subprocess.STDOUT, creationflags=creationflags, close_fds=True)
        except OSError as exc:
            raise ShellUnavailable(f"could not start the native shell: {_reason(exc)}") from None
        finally:
            if log_file not in (None, subprocess.DEVNULL):
                try:
                    log_file.close()
                except OSError:
                    pass
        self._log(f"shell started pid={self._process.pid}")

    def _io_main(self) -> None:
        loop = asyncio.ProactorEventLoop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._connect())
        except Exception as exc:  # ShellUnavailable / OSError
            self._connect_failed(_reason(exc))
        else:
            self._connected.set()
            try:
                loop.run_forever()
            except Exception as exc:
                self._lost(_reason(exc))
        finally:
            self._connected.set()
            try:
                pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass
            if (self._failure is None and not self._ready.is_set()
                    and not self._closing and not self._notified):
                self._lost("the pipe closed before shell.ready")

    async def _connect(self) -> None:
        deadline = time.monotonic() + self.connect_timeout
        while True:
            process = self._process
            code = process.poll() if process is not None else None
            if code is not None:
                raise ShellUnavailable(
                    f"the native shell exited with code {code} before the pipe connected")
            try:
                transport, _protocol = await self._loop.create_pipe_connection(
                    lambda: _ClientProtocol(self), self._pipe_path)
            except (OSError, ValueError):
                if time.monotonic() >= deadline:
                    raise ShellUnavailable(
                        "timed out connecting to the native shell pipe") from None
                await asyncio.sleep(0.05)
                continue
            self._transport_made(transport)
            return

    def _connect_failed(self, reason: str) -> None:
        with self._state:
            if self._failure is None:
                self._failure = reason
            self._closed = True
        self._connected.set()
        self._stop_loop()

    # ----- pipe I/O -----------------------------------------------------
    def _transport_made(self, transport) -> None:
        with self._state:
            self._transport = transport
            closed = self._closed
        if closed:
            try:
                transport.close()
            except Exception:
                pass

    def _data_received(self, data: bytes) -> None:
        try:
            messages = self._codec.feed(data)
        except ContractError as exc:
            self._lost(_reason(exc))
            return
        for message in messages:
            self._deliver(message)

    def _deliver(self, message) -> None:
        ready = message.get("method") == "shell.ready"
        if ready:
            params = message.get("params") or {}
            self.versions = params.get("versions")
            self._log("shell <- shell.ready")
        callback = self._receive
        if callback is not None:
            try:
                callback(message)
            except Exception as exc:
                self._log(f"shell message callback failed: {type(exc).__name__}")
        if ready:
            # Only now: the callback (which queues shell.ready for the UI thread) runs first, so
            # whatever wait_ready() releases is queued after the runtime has become ready. In the
            # other order the router released the startup onboarding/settings to Qt (P0).
            self._ready.set()

    def _write_frame(self, frame: bytes, method: str) -> None:
        with self._state:
            if self._closed:
                raise ConnectionError("Shell closed")
            loop = self._loop
        if loop is None or loop.is_closed():
            raise ConnectionError("the native shell pipe is not connected")
        try:
            loop.call_soon_threadsafe(self._write, frame, method)
        except RuntimeError:
            raise ConnectionError("the native shell pipe is closed") from None

    def _write(self, frame: bytes, method: str) -> None:
        transport = self._transport
        if transport is None:
            return
        try:
            transport.write(frame)
        except Exception as exc:
            self._lost(f"pipe write failed: {type(exc).__name__}")
            return
        self._log(f"shell -> {method} ({len(frame)} bytes)")

    def _pipe_lost(self, reason: str) -> None:
        if not self._closing:
            try:
                self._codec.finish()
            except ContractError:
                reason = "incomplete bridge frame"
        self._lost(reason)

    def _lost(self, reason: str) -> None:
        with self._state:
            already = self._closed and self._notified
            if already:
                return
            self._closed = True
            if self._failure is None:
                self._failure = reason
            notify = not self._closing and not self._notified
            if notify:
                self._notified = True
        self._log(f"shell transport closed: {reason}")
        if not self._closing:
            self._log_exit_code()
        if self._closing:
            self._stop_loop()
        else:
            # Close the client handle (and let the transport finish) before stopping.
            self._close_transport()
        if notify:
            callback = self.on_closed
            if callback is not None:
                try:
                    callback(reason)
                except Exception as exc:
                    self._log(f"shell on_closed callback failed: {type(exc).__name__}")

    def _stop_loop(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(loop.stop)
        except RuntimeError:
            pass

    def _log_exit_code(self) -> None:
        """Record how an unexpected shell exit ended (diagnostics only)."""
        process = self._process
        if process is None:
            return
        try:
            code = process.wait(timeout=2)
        except Exception:
            self._log("shell exit code: still running")
            return
        self._log(f"shell exit code: {code} (0x{code & 0xFFFFFFFF:08X})")

    def _close_transport(self) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._close_transport_in_loop)
        except RuntimeError:
            pass

    def _close_transport_in_loop(self) -> None:
        transport = self._transport
        if transport is not None:
            try:
                transport.close()
            except Exception:
                pass
        loop = self._loop
        if loop is not None and not loop.is_closed():
            # Let the transport flush and close its handle before stopping.
            loop.call_later(0.25, loop.stop)

    # ----- foreground permission ---------------------------------------
    def _allow_set_foreground(self) -> None:
        if sys.platform != "win32":
            return
        pid = self.pid
        if pid is None:
            return
        try:
            _win_user32().AllowSetForegroundWindow(pid)
        except (OSError, AttributeError, ValueError):
            self._log("AllowSetForegroundWindow failed")
