"""Launch FlowBlown with the packaged runtime and isolated settings.
The executable and the offline verifier use this entry. The guard owns the exit shortcut,
tracks processes by ID and creation time, and shuts down with the app.
"""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid
from io import BytesIO

RC = Path(__file__).resolve().parent
PRODUCT = "FlowBlown 1.0"  # Must work even when app/src is absent or incomplete.
APP = RC / "app"
SRC = APP / "src"
SCRIPT = SRC / "prompt_optimizer_clipboard.py"
PROFILE = RC / "profile"
OFFLINE_PROFILE = RC / "offline-profile"

# Same isolation map as tools/web_rc_check.py.
FILES = {
    "PROMPT_OPT_CONFIG": "config.json",
    "PROMPT_OPT_STATS": "model_stats.json",
    "PROMPT_OPT_HISTORY": "history.jsonl",
    "PROMPT_OPT_CACHE": "result_cache.json",
    "PROMPT_OPT_LOG": "runs.log",
    "PROMPT_OPT_STYLE": "style_profile.md",
    "PROMPT_OPT_AOI": "aoi.db",
    "PROMPT_OPT_PROFILES": "prompt_profiles.json",
    "CODEX_SESSIONS": "codex_sessions",
    "DSH_SESSIONS": "dsh_sessions",
}

MODES = ("web", "offline", "qt")
RUN_RECORD = PROFILE / "rc-running.json"
CLEAN_QUIT_SECONDS = 6.0
QUIT_HOTKEY = "Ctrl+Shift+Alt+Q"
BACKENDS = {"web": "web", "offline": "web", "qt": "qt"}


# ---------------------------------------------------------------------------
# isolation
# ---------------------------------------------------------------------------
def isolation_map(profile: Path) -> dict:
    """The exact environment the RC will run with (values are absolute paths)."""
    env = {key: str(profile / name) for key, name in FILES.items()}
    env["PROMPT_OPT_KEY_FILE"] = str(profile / "no-opencode-key")
    env["PROMPT_OPT_GEMINI_KEY_FILE"] = str(profile / "no-gemini-key")
    env["PROMPT_OPT_WEBVIEW2_DATA"] = str(profile / "webview2")
    return env


def prepare(profile: Path = PROFILE) -> Path:
    """Remove inherited state, install the isolation map and prepend app\\src."""
    profile = Path(profile).resolve()
    profile.mkdir(parents=True, exist_ok=True)
    prefixes = ("PROMPT_OPT_", "WEBVIEW2_") if (RC / "HANDOFF.json").exists() else ("PROMPT_OPT_",)
    for key in [key for key in os.environ if key.startswith(prefixes)]:
        del os.environ[key]
    os.environ.update(isolation_map(profile))
    manifest = RC / "RC-MANIFEST.json"
    if manifest.is_file():
        os.environ["PROMPT_OPT_BUILD"] = json.loads(manifest.read_text(encoding="utf-8-sig"))["commit"][:10]
    # Never read the owner's legacy key files and never write bytecode into the RC.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ["PYTHONUTF8"] = "1"
    sys.path.insert(0, str(SRC))
    return profile


def backend_for(mode: str) -> str:
    try:
        return BACKENDS[mode]
    except KeyError:
        raise SystemExit(f"usage: rc_launch.py [{'|'.join(MODES)}|check <mode>]") from None


# ---------------------------------------------------------------------------
# process guard (read-only query, never kills anything)
# ---------------------------------------------------------------------------
# Evaluate the existing instance markers in WMI. Return IDs only, never the
# command lines of a whole desktop or arguments passed to another application.
PS_QUERY = (
    "$ErrorActionPreference='Stop'; Get-CimInstance -Query \""
    "SELECT ProcessId,ParentProcessId FROM Win32_Process WHERE "
    "(Name LIKE 'python%.exe' OR Name='py.exe' OR Name='pyw.exe' OR Name='PromptOptimizer.exe') "
    "AND (CommandLine LIKE '%prompt_optimizer_clipboard.py%' OR CommandLine LIKE '%rc_launch.py%')"
    "\" | Select-Object ProcessId,ParentProcessId | ConvertTo-Json -Compress"
)


def _message(text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(
            None, text, PRODUCT, 0x00000010)  # MB_ICONERROR
    except Exception:
        sys.stderr.write(text + "\n")


def _other_instances() -> list:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_QUERY],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", timeout=90,
        creationflags=flags)
    if proc.returncode != 0:
        raise RuntimeError(f"process query failed ({proc.returncode})")
    payload = (proc.stdout or "").strip()
    if not payload:
        return []
    rows = json.loads(payload)
    if isinstance(rows, dict):
        rows = [rows]
    rows = rows if isinstance(rows, list) else []
    parents = {}
    for row in rows:
        try:
            parents[int(row.get("ProcessId") or 0)] = int(row.get("ParentProcessId") or 0)
        except (TypeError, ValueError):
            continue
    # This process and its ancestors are this launch: a venv python.exe is a redirector
    # that starts the real interpreter as its child with the same command line.
    own = set()
    pid = os.getpid()
    while pid and pid not in own:
        own.add(pid)
        pid = parents.get(pid, 0)
    others = []
    for row in rows:
        try:
            pid = int(row.get("ProcessId") or 0)
        except (TypeError, ValueError):
            continue
        # Only this launch is exempt. A second launch of the same RC folder
        # must also be refused: it would register the same global hooks.
        if pid in own:
            continue
        others.append(pid)
    return others


def guard_existing_instance(mode=None) -> bool | None:
    """Refuse to start when another Prompt Optimizer owns the global shortcuts."""
    try:
        others = _other_instances()
    except Exception as exc:  # noqa: BLE001 - reported through a dialog, not a log
        _message("Could not check whether FlowBlown or Prompt Optimizer is already running.\n\n"
                 f"{type(exc).__name__}: {exc}\n\n"
                 "Close other instances, then start FlowBlown again.")
        return False
    if not others:
        return True
    if mode == "web" and (RC / "HANDOFF.json").exists() and _restore_settings(others, mode):
        return None  # The existing instance handled this launch.
    _message("FlowBlown or Prompt Optimizer is already running. Use its Settings shortcut.\n\n"
             "Close the existing application completely (tray icon included) before "
             "starting FlowBlown. Two instances would register the "
             "same global shortcuts and fight over keyboard and mouse hooks.\n\n"
             f"Running instance(s): {len(others)} process(es).")
    return False


# ---------------------------------------------------------------------------
# offline fixtures for isolated tests
# ---------------------------------------------------------------------------
def deny_cloud(*_args, **_kwargs):
    raise ValueError("qa_cloud_disabled")


def _offline_continuation(messages):
    """Match the actual Continue request, not a rewrite of a JSON-looking draft."""
    if len(messages) != 2 or not all(isinstance(item, dict) for item in messages):
        return None
    first, last = messages
    if first.get("role") != "system" or last.get("role") != "user":
        return None
    try:
        payload = json.loads(last.get("content"))
    except (TypeError, ValueError, RecursionError):
        return None
    if not isinstance(payload, dict) or not set(payload) <= {"prefix", "preferences"}:
        return None
    prefix = payload.get("prefix")
    preferences = payload.get("preferences", [])
    if (not isinstance(prefix, str) or not prefix.strip() or not isinstance(preferences, list)
            or not all(isinstance(item, str) for item in preferences)):
        return None

    from enhancement import continuation_messages
    if first.get("content") != continuation_messages(prefix)[0]:
        return None
    if any("\u3400" <= char <= "\u4dbf" or "\u4e00" <= char <= "\u9fff" for char in prefix):
        return "还想核对哪些地方需要进一步说明。"
    return "I would also like to check which details still need clarification."


def offline_candidate(request, *, timeout):
    wire = json.loads(request.data)
    stream = wire["stream"]
    messages = wire["messages"]
    action = messages[-1]["content"]
    suffix = None if stream else _offline_continuation(messages)
    if suffix is not None:
        result = json.dumps({"suffix": suffix}, ensure_ascii=False)
    else:
        result = ("请先给出结论，再列出两项可以验证的改进建议。"
                  if '"feedback"' in action else "请审阅这份示例说明，并给出两项可以验证的改进建议。")
    choice = {"delta" if stream else "message": {"content": result}, "finish_reason": "stop"}
    response = json.dumps({"choices": [choice], "usage": {"prompt_tokens": 0, "completion_tokens": 0}})
    return BytesIO((f"data: {response}\n\ndata: [DONE]\n\n" if stream else response).encode("utf-8"))


class LocalCredentialStore:
    def read(self, provider):
        return "offline-fixture-only"

    def write(self, provider, value):
        deny_cloud()


def is_loopback(address) -> bool:
    """True only for a literal 127.0.0.1 / ::1 socket address (never a host name)."""
    if not isinstance(address, tuple) or not address:
        return False
    return address[0] in ("127.0.0.1", "::1")


def offline_mode(profile: Path) -> int:
    """Offline candidates and local-only governance, but on the real web UI."""
    prepare(profile)
    os.environ.update(PROMPT_OPT_UI="web", PROMPT_OPT_HISTORY_ENABLED="0", PROMPT_OPT_OFFLINE_DEMO="1")

    def deny_network(event, args):
        if not event.startswith("socket.") or event in ("socket.__new__", "socket.bind"):
            return
        # asyncio's Windows event loop (the shell pipe transport) builds a loopback socketpair;
        # refusing it made the offline demo fall back to the classic Qt UI every time (P0).
        if event == "socket.connect" and is_loopback(args[1] if len(args) > 1 else None):
            return
        deny_cloud()

    sys.addaudithook(deny_network)
    import prompt_optimizer_clipboard as core
    from aoi import semantic
    from model_client import Client, Operation

    core.credentials.store = LocalCredentialStore()
    core.credentials.legacy_paths = {}
    core._model_client = Client(lambda _: "offline-fixture-only", open_request=offline_candidate)
    core.aoi_memory.authorize_semantic = deny_cloud
    permit_source = core.aoi_memory.permit_source

    def local_source_permission(namespace, permit):
        if permit:
            deny_cloud()
        return permit_source(namespace, False)

    core.aoi_memory.permit_source = local_source_permission
    core.aoi_memory.provider = deny_cloud
    # The demo has a separate data directory. It never grants learning, retention
    # or cloud permissions on a user's behalf.
    semantic.pause(core.aoi_store)
    core.aoi_evidence.refresh()
    if not core.get_scenario() and not core.save_config({"scenario": "writing", "overlay_mode": "compact", "candidates": 1}):
        raise RuntimeError("Cannot write the isolated offline configuration")
    print("Offline RC profile", profile, flush=True)
    try:
        return run_app("offline")
    finally:
        core.aoi_memory.stop()
        core.aoi_evidence.queue.join()


# ---------------------------------------------------------------------------
# emergency stop: run record, guard process, stop (no input injection, own PIDs only)
# ---------------------------------------------------------------------------
from ctypes import wintypes  # noqa: E402

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_u32 = ctypes.WinDLL("user32", use_last_error=True)
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32.OpenEventW.restype = wintypes.HANDLE
_k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.SetEvent.argtypes = [wintypes.HANDLE]
_k32.OpenThread.restype = wintypes.HANDLE
_k32.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.GetProcessIdOfThread.argtypes = [wintypes.HANDLE]
_k32.GetProcessIdOfThread.restype = wintypes.DWORD
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_u32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_u32.MsgWaitForMultipleObjects.argtypes = [wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL,
                                           wintypes.DWORD, wintypes.DWORD]
_u32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
_u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
SYNCHRONIZE, PROCESS_TERMINATE, PROCESS_QUERY_LIMITED = 0x00100000, 0x0001, 0x1000
WM_QUIT, WM_HOTKEY = 0x0012, 0x0312
WM_RESTORE_SETTINGS = 0x8000 + 82
INVALID_HANDLE = wintypes.HANDLE(-1).value


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]


def _open(pid: int, access: int = SYNCHRONIZE | PROCESS_TERMINATE | PROCESS_QUERY_LIMITED):
    return _k32.OpenProcess(access, False, int(pid)) or None


def _created(handle) -> int | None:
    times = [wintypes.FILETIME() for _ in range(4)]
    if not _k32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
        return None
    return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime


def _process_table() -> dict:
    """pid -> parent pid, from a Toolhelp snapshot (read-only)."""
    table = {}
    snapshot = _k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snapshot or snapshot == INVALID_HANDLE:
        return table
    try:
        entry = _ProcessEntry(dwSize=ctypes.sizeof(_ProcessEntry))
        ok = _k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            table[int(entry.th32ProcessID)] = int(entry.th32ParentProcessID)
            ok = _k32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snapshot)
    return table


def _descendants(pid: int, since: int) -> list:
    """(pid, creation time) of every process started under ``pid`` -- created after it, so a
    reused parent PID can never pull in an unrelated process."""
    table = _process_table()
    # Never the stopping process itself nor its own launcher chain: the guard and the stop
    # command run under a venv launcher that is itself one of the app's children.
    me, chain = os.getpid(), set()
    while me and me not in chain:
        chain.add(me)
        me = table.get(me, 0)
    found, frontier = [], [int(pid)]
    while frontier:
        parent = frontier.pop()
        for child, owner in table.items():
            if owner != parent or child == parent or child in chain or any(child == p for p, _ in found):
                continue
            handle = _open(child, PROCESS_QUERY_LIMITED)
            if not handle:
                continue
            try:
                created = _created(handle)
            finally:
                _k32.CloseHandle(handle)
            if created is not None and created >= since:
                found.append((child, created))
                frontier.append(child)
    return found


def use_profile(profile: Path) -> None:
    global PROFILE, RUN_RECORD
    PROFILE = Path(profile).resolve()
    RUN_RECORD = PROFILE / "rc-running.json"


def write_run_record(input_tid: int, mode=None) -> None:
    handle = _open(os.getpid(), PROCESS_QUERY_LIMITED)
    created = _created(handle) if handle else None
    if handle:
        _k32.CloseHandle(handle)
    if not created:
        raise OSError("Unable to confirm launch identity")
    RUN_RECORD.parent.mkdir(parents=True, exist_ok=True)
    temporary = RUN_RECORD.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps({"pid": os.getpid(), "created": created, "input_tid": int(input_tid), "mode": mode}),
                         encoding="utf-8")
    temporary.replace(RUN_RECORD)


def _read_run_record() -> dict | None:
    try:
        record = json.loads(RUN_RECORD.read_text(encoding="utf-8"))
        if isinstance(record, dict) and all(type(record.get(k)) is int and record[k] > 0
                                            for k in ("pid", "created", "input_tid")):
            return record
    except (OSError, ValueError, TypeError):
        pass
    return None


def _restore_settings(others, mode):
    # Only a second launch of this exact folder and mode can raise the window.
    # A stale PID, a different release, or an offline/live mismatch is refused.
    record = _read_run_record()
    if not record or record.get("mode") != mode or record["pid"] not in others:
        return False
    handle = _open(record["pid"], PROCESS_QUERY_LIMITED)
    if not handle:
        return False
    try:
        return (_created(handle) == record["created"]
                and _post_input(record["pid"], record["input_tid"], WM_RESTORE_SETTINGS))
    finally:
        _k32.CloseHandle(handle)


def _quit_input(pid, tid):
    return _post_input(pid, tid, WM_QUIT)


def _post_input(pid, tid, message):
    # Keep the thread object open while posting so a stale TID cannot target someone else.
    thread = _k32.OpenThread(0x0800, False, tid)  # THREAD_QUERY_LIMITED_INFORMATION
    if not thread:
        return False
    try:
        return (_k32.GetProcessIdOfThread(thread) == pid
                and bool(_u32.PostThreadMessageW(tid, message, 0, 0)))
    finally:
        _k32.CloseHandle(thread)


def _log(line: str) -> None:
    try:
        stamp = __import__("time").strftime("%Y-%m-%dT%H:%M:%S")
        with open(PROFILE / "runs.log", "a", encoding="utf-8") as stream:
            stream.write(f"[{stamp}] {line}\n")
    except OSError:
        pass


def stop_app(pid: int, created: int | None, input_tid: int | None,
             clean_seconds: float = CLEAN_QUIT_SECONDS) -> str:
    """Stop the RC app ``pid`` (only if its creation time still matches) and its own children.

    Returns "clean", "forced" or "not running". Never matches processes by name.
    """
    handle = _open(pid)
    if not handle:
        return "not running"
    try:
        since = _created(handle)
        if not created or since != created:
            return "not running"          # the PID now belongs to another process
        children = _descendants(pid, since)
        outcome = "forced"
        if input_tid and _quit_input(pid, input_tid):
            # The app's own normal exit path: its Win32 input loop ends, the UI and shell close.
            if _k32.WaitForSingleObject(handle, int(clean_seconds * 1000)) == 0:
                outcome = "clean"
        if outcome == "forced":
            _k32.TerminateProcess(handle, 1)   # the low-level hook ends with this process
            _k32.WaitForSingleObject(handle, 5000)
    finally:
        _k32.CloseHandle(handle)
    for child, child_created in children:      # the shell normally exits on its own
        child_handle = _open(child)
        if not child_handle:
            continue
        try:
            if _created(child_handle) == child_created and _k32.WaitForSingleObject(child_handle, 3000) != 0:
                _k32.TerminateProcess(child_handle, 1)
                outcome = "forced"
        finally:
            _k32.CloseHandle(child_handle)
    return outcome


def _stopped_message(outcome: str) -> None:
    text = {"clean": f"{PRODUCT} has closed.",
            "forced": f"{PRODUCT} did not close by itself and was stopped.\n"
                      "Only the RC's own processes were ended.",
            "not running": f"{PRODUCT} is not running."}[outcome]
    try:
        _u32.MessageBoxW(None, text, PRODUCT, 0x40 | 0x40000)  # info, topmost
    except Exception:
        pass


def stop_mode(quiet: bool = False) -> int:
    _log("emergency stop (stop command) requested")
    record = _read_run_record()
    outcome = stop_app(record["pid"], record.get("created"), record.get("input_tid")) if record else "not running"
    _log(f"emergency stop (stop command): {outcome}")
    if quiet:
        print(json.dumps({"outcome": outcome}))
    else:
        _stopped_message(outcome)
    return 0


def guard_mode(pid: int, *, quiet=False, ready_event=None) -> int:
    """Separate process: owns Ctrl+Shift+Alt+Q and stops the app even if the app is frozen."""
    handle = _open(pid, SYNCHRONIZE | PROCESS_QUERY_LIMITED)
    if not handle:
        return 0
    armed = False
    try:
        created = _created(handle)
        if not created:
            return 2
        # MOD_ALT | MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, VK_Q
        if not _u32.RegisterHotKey(None, 1, 0x1 | 0x2 | 0x4 | 0x4000, 0x51):
            _log(f"emergency stop shortcut {QUIT_HOTKEY} unavailable (error {ctypes.get_last_error()})")
            return 2  # The launcher refuses to install hooks unless the guard is armed.
        armed = True
        msg = wintypes.MSG()
        _u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # create the guard's own queue
        if ready_event:
            event = _k32.OpenEventW(0x0002, False, ready_event)  # EVENT_MODIFY_STATE
            if not event:
                return 2
            try:
                if not _k32.SetEvent(event):
                    return 2
            finally:
                _k32.CloseHandle(event)
        _log(f"emergency stop shortcut {QUIT_HOTKEY} armed")
        handles = (wintypes.HANDLE * 1)(handle)
        while True:
            status = _u32.MsgWaitForMultipleObjects(1, handles, False, 0xFFFFFFFF, 0x04FF)
            if status != 1:
                return 0 if status == 0 else 2  # app exited, or wait error
            while _u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == WM_HOTKEY and msg.wParam == 1:
                    _log(f"emergency stop ({QUIT_HOTKEY}) requested")
                    record = _read_run_record() or {}
                    tid = record.get("input_tid") if (record.get("pid"), record.get("created")) == (pid, created) else None
                    outcome = stop_app(pid, created, tid)
                    _log(f"emergency stop ({QUIT_HOTKEY}): {outcome}")
                    if not quiet:
                        _stopped_message(outcome)
                    return 0
    finally:
        if armed:
            _u32.UnregisterHotKey(None, 1)
        _k32.CloseHandle(handle)


def spawn_detached(arguments: list) -> subprocess.Popen:
    """Start a helper outside this process's job if Windows allows it.

    The venv launcher runs the interpreter in a kill-on-close job; a helper left inside it
    would die with the app before it could finish or report a stop."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    common = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return subprocess.Popen(arguments, creationflags=flags | 0x01000000, **common)  # BREAKAWAY_FROM_JOB
    except OSError:
        return subprocess.Popen(arguments, creationflags=flags, **common)


def start_guard(*, quiet=False, timeout=8):
    """Bounded startup handshake. No input registration before a live guard owns Q."""
    name = "Local\\PromptOptimizer.RC." + uuid.uuid4().hex
    event = _k32.CreateEventW(None, True, False, name)
    if not event:
        return None
    try:
        arguments = [sys.executable, str(Path(__file__).resolve()), "guard", str(os.getpid()),
                     "--ready-event", name]
        if not (RC / "HANDOFF.json").exists():
            arguments.extend(("--profile", str(PROFILE)))
        if quiet:
            arguments.append("--quiet")
        guard = spawn_detached(arguments)
        deadline = time.monotonic() + timeout
        while guard.poll() is None and time.monotonic() < deadline:
            if _k32.WaitForSingleObject(event, 50) == 0:
                return guard if guard.poll() is None else None
    except OSError as exc:
        _log(f"emergency stop guard could not start: {type(exc).__name__}")
    finally:
        _k32.CloseHandle(event)
    return None


def run_app(mode: str, *, tray_executable=None) -> int:
    """Start the emergency path before letting the application install input hooks."""
    import prompt_optimizer_clipboard as core

    register = core._register_input
    guard = start_guard()
    if guard is None:
        _message(f"Cannot arm {QUIT_HOTKEY}. Close any other FlowBlown, Prompt Optimizer or application using "
                 "that shortcut and try again. No input hooks were installed.")
        return 2

    def register_and_record():
        if guard.poll() is not None:
            return False
        try:
            write_run_record(__import__("threading").get_native_id(), mode)
        except OSError as exc:
            _log(f"emergency stop record could not be written: {type(exc).__name__}")
            return False
        return register()

    core._register_input = register_and_record
    core._exit_guard_ready = lambda: guard.poll() is None
    try:
        if tray_executable is not None:
            return core.main(tray_executable=tray_executable)
        return core.main()
    finally:
        core._register_input = register
        core._exit_guard_ready = lambda: False
        try:
            if (_read_run_record() or {}).get("pid") == os.getpid():
                RUN_RECORD.unlink()
        except OSError:
            pass
        # Guard holds a handle to us and exits when we do. Waiting here would
        # hold the last three seconds of the emergency-stop budget for no reason.


# ---------------------------------------------------------------------------
# check (start nothing)
# ---------------------------------------------------------------------------
def _under(path: Path) -> bool:
    try:
        Path(path).resolve().relative_to(RC)
        return True
    except (OSError, ValueError):
        return False


def _import_record(name: str) -> dict:
    import importlib
    try:
        module = importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    filename = getattr(module, "__file__", None)
    record = {"ok": True, "file": filename}
    if filename:
        record["under_dest"] = _under(Path(filename))
        if not record["under_dest"]:
            record["ok"] = False
    return record


def check(mode: str) -> int:
    if mode not in MODES:
        print(json.dumps({"ok": False, "error": f"unknown mode {mode!r}"}, indent=2))
        return 2
    result = {
        "mode": "check",
        "backend": mode,
        "ok": False,
        "rc": str(RC),
        "app": str(APP),
        "profile": str(OFFLINE_PROFILE if mode == "offline" else PROFILE),
        "python": sys.executable,
    }
    try:
        profile = prepare(OFFLINE_PROFILE if mode == "offline" else PROFILE)
        os.environ["PROMPT_OPT_UI"] = backend_for(mode)
        # Resolve through the same functions the application uses.
        import ui.web_shell as web_shell
        shell = web_shell._find_shell_exe(None)
        web_root = web_shell._find_web_root(None)
        env = isolation_map(profile)
        profiles = [profile] + [Path(value) for value in env.values()] + [Path(p) for p in sys.path if _under(Path(p))]
        paths = {
            "src": SRC,
            "shell": shell,
            "web_root": web_root,
        }
        result["backend_env"] = os.environ.get("PROMPT_OPT_UI")
        result["isolation"] = env
        result["sys_path"] = [p for p in sys.path if _under(Path(p))]
        result["paths"] = {key: str(value) for key, value in paths.items()}
        result["web_root"] = {"path": str(web_root), "index": (web_root / "index.html").is_file()}
        result["shell"] = {"path": str(shell), "exists": shell.is_file()}
        unique = []
        for path in profiles + list(paths.values()):
            text = str(Path(path).resolve())
            if text not in unique:
                unique.append(text)
        result["all_paths"] = unique
        outside = [text for text in unique if not _under(Path(text))]
        if outside:
            result["outside_dest"] = outside
        result["imports"] = {
            "PySide6": _import_record("PySide6"),
            # Dot-first field detection and UIA reads; the app would silently run without them.
            "uiautomation": _import_record("uiautomation"),
            "comtypes.gen.UIAutomationClient": _import_record("comtypes.gen.UIAutomationClient"),
            "zstandard": _import_record("zstandard"),
            "jsonschema": _import_record("jsonschema"),
            "ui.contract.py.transport": _import_record("ui.contract.py.transport"),
        }
        problems = []
        if outside:
            problems.append(f"{len(outside)} resolved path(s) lie outside {RC}")
        if not shell.is_file():
            problems.append(f"shell executable missing: {shell}")
        if not (web_root / "index.html").is_file():
            problems.append(f"web UI index missing: {web_root / 'index.html'}")
        if not (SRC / "prompt_optimizer_clipboard.py").is_file():
            problems.append(f"application source missing: {SRC / 'prompt_optimizer_clipboard.py'}")
        for name, record in result["imports"].items():
            if not record.get("ok"):
                problems.append(f"import {name} failed: {record.get('error') or 'outside the RC'}")
        result["problems"] = problems
        result["ok"] = not problems
    except Exception as exc:  # noqa: BLE001
        result["error"] = f"{type(exc).__name__}: {exc}"
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result.get("ok") else 1


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------
def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(json.dumps({"ok": False, "error": "usage: rc_launch.py [web|offline|qt|check <mode>]"}))
        return 2
    mode = argv[0].strip().lower()
    portable = (RC / "HANDOFF.json").exists()
    if portable and (mode not in ("check", "stop", "guard") and argv != ["web", "--from-exe"]
                     or "--profile" in argv):
        print(json.dumps({"ok": False, "error": "Start FlowBlown 1.0 with FlowBlown.exe."}))
        return 2
    if mode in ("stop", "guard"):
        if "--profile" in argv:
            # Only the run record and log location; used by a disposable test profile.
            use_profile(Path(argv[argv.index("--profile") + 1]))
        if mode == "stop":
            return stop_mode(quiet="--quiet" in argv)
        event = argv[argv.index("--ready-event") + 1] if "--ready-event" in argv else None
        return guard_mode(int(argv[1]), quiet="--quiet" in argv, ready_event=event) if len(argv) > 1 and argv[1].isdigit() else 2
    if mode == "check":
        if len(argv) != 2:
            print(json.dumps({"ok": False, "error": "usage: rc_launch.py check <web|offline|qt>"}))
            return 2
        return check(argv[1].strip().lower())
    if mode not in MODES:
        print(json.dumps({"ok": False, "error": f"unknown mode {mode!r}"}))
        return 2
    start = guard_existing_instance(mode)
    if start is None:
        return 0
    if not start:
        return 2
    try:
        if mode == "offline":
            return offline_mode(OFFLINE_PROFILE)
        tray_executable = None
        if portable:
            # Connected releases share a dedicated local account profile. The
            # exit guard/run record stays per package, never pointing at other builds.
            local = Path(os.environ["LOCALAPPDATA"])
            if not local.is_absolute():
                raise ValueError("LOCALAPPDATA must be absolute")
            # Local trial builds must not read or write a daily profile. Credential
            # targets are also derived from the absolute config path. The package
            # can select a known channel, never supply a path.
            channel = json.loads((RC / "HANDOFF.json").read_text(encoding="utf-8-sig")).get("channel")
            if channel not in (None, "Candidate"):
                raise ValueError("Unknown portable channel")
            data = local / "FlowBlown" / (channel or "Live")
            if channel and data.resolve() != local.resolve() / "FlowBlown" / channel:
                raise ValueError("The local trial needs its own profile directory")
            prepare(data)
            os.environ["PROMPT_OPT_PORTABLE_LIVE"] = "1"
            tray_executable = RC / "FlowBlown.exe"
        else:
            prepare()
        os.environ["PROMPT_OPT_UI"] = backend_for(mode)
        sys.argv = [str(SCRIPT)]
        if tray_executable is not None:
            return run_app(mode, tray_executable=tray_executable)
        return run_app(mode)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else (0 if code is None else 1)
    except Exception as exc:  # noqa: BLE001 - surfaced in a dialog, never silently
        _message(f"{PRODUCT} could not start.\n\n"
                 f"{type(exc).__name__}: {exc}\n\n"
                 "The isolated profile is in profile\\. Check profile\\runs.log for details.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
