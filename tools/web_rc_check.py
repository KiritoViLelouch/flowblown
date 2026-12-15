"""Isolated Windows/WebView2 application checks.

The packaged verifier runs the smoke scenario against synthetic UI data and a
temporary profile. No provider or user's editor participates in this test.
"""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import logging
import math
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import traceback

PROCESS_START = time.monotonic()
ROOT = Path(__file__).resolve().parents[1]

# Match the isolation map used by tools/rc_launch.py.
FILES = {
    "PROMPT_OPT_CONFIG": "config.json",
    "PROMPT_OPT_STATS": "model_stats.json",
    "PROMPT_OPT_HISTORY": "history.jsonl",
    "PROMPT_OPT_CACHE": "result_cache.json",
    "PROMPT_OPT_LOG": "runs.log",
    "PROMPT_OPT_STYLE": "style_profile.md",
    "PROMPT_OPT_AOI": "aoi.db",
    "PROMPT_OPT_PROFILES": "prompt_profiles.json",
    "PROMPT_OPT_KEY_FILE": "no-opencode-key",
    "PROMPT_OPT_GEMINI_KEY_FILE": "no-gemini-key",
    "PROMPT_OPT_CHIP_IMAGE": "chip_icon.png",
    "CODEX_SESSIONS": "codex_sessions",
    "DSH_SESSIONS": "dsh_sessions",
}

IDLE_WS_BUDGET_MB = 180.0
OPENED_WS_BUDGET_MB = 380.0
RESULT_LATENCY_BUDGET_MS = 100.0
LATENCY_SAMPLES = 20
MB = 1024.0 * 1024.0

DRAFT = "Fixture original prompt text for the web resource check"
TEXT1 = "Fixture first candidate text from the offline adapter"
TEXT2 = "Fixture second candidate text from the offline adapter"
POINT = (240, 240)
TARGET = (501, 502)

RESULT_CLOSE = '.result-head button[aria-label="Close"]'
RESULT_REVIEW = '.result-head button[aria-label="Expand"]'
SETTINGS_CLOSE = '.winctl .close'
ONBOARDING_CLOSE = '.onb-head button'
INNER_TEXT = "(document.querySelector('#surface')||document.body).innerText"
TOAST_TEXT = "(document.querySelector('.toast')||document.body).innerText"


class ScenarioError(RuntimeError):
    pass


DEBUG = bool(os.environ.get("WEB_RC_DEBUG"))


def dprint(*args):
    if DEBUG:
        print("[web-rc]", *args, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# isolation
# ---------------------------------------------------------------------------
def prepare_profile(profile: Path, *, first_run: bool, backend: str = "web") -> dict:
    """Redirect every path the application may use, before the core is imported."""
    profile = profile.resolve()
    home = profile / "home"
    po = home / ".prompt-optimizer"
    appdata = home / "AppData" / "Roaming"
    localappdata = home / "AppData" / "Local"
    temp = profile / "temp"
    for folder in (home, po, appdata, localappdata, temp):
        folder.mkdir(parents=True, exist_ok=True)

    for key in [key for key in os.environ if key.startswith("PROMPT_OPT_")]:
        del os.environ[key]

    env = {
        "USERPROFILE": str(home),
        "HOME": str(home),
        "APPDATA": str(appdata),
        "LOCALAPPDATA": str(localappdata),
        "TEMP": str(temp),
        "TMP": str(temp),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
        # The Python-side Qt fallback stays off screen too.
        "QT_QPA_PLATFORM": "offscreen",
    }
    os.environ.update(env)
    for key, name in FILES.items():
        os.environ[key] = str(po / name)
    os.environ["PROMPT_OPT_WEBVIEW2_DATA"] = str(profile / "webview2")

    if backend == "qt":
        # main() takes the PROMPT_OPT_UI override; the config records the same choice.
        os.environ["PROMPT_OPT_UI"] = "qt"
    config = {
        "ui_backend": backend,
        "language": "en",
        "theme": "dark",
        "candidates": 2,
        "history_enabled": False,
        # 'shortcut' keeps Dot-first from sampling the desktop; no hook is registered anyway.
        "trigger_mode": "shortcut",
    }
    if not first_run:
        config["scenario"] = "development"
    (po / "config.json").write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return {"profile": str(profile), "backend": backend, "config": config,
            "env": {**env, **{k: os.environ[k] for k in FILES}}}


# ---------------------------------------------------------------------------
# process / memory / CPU helpers (Win32 + PowerShell performance counters)
# ---------------------------------------------------------------------------
_kernel32 = None


def kernel32():
    global _kernel32
    if _kernel32 is None:
        handle = ctypes.WinDLL("kernel32", use_last_error=True)
        handle.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
        handle.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        handle.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        handle.Process32FirstW.restype = wintypes.BOOL
        handle.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        handle.Process32NextW.restype = wintypes.BOOL
        handle.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        handle.OpenProcess.restype = wintypes.HANDLE
        handle.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        handle.GetExitCodeProcess.restype = wintypes.BOOL
        handle.GetProcessTimes.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_void_p]
        handle.GetProcessTimes.restype = wintypes.BOOL
        handle.CloseHandle.argtypes = [wintypes.HANDLE]
        handle.CloseHandle.restype = wintypes.BOOL
        _kernel32 = handle
    return _kernel32


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]


STILL_ACTIVE = 259
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TH32CS_SNAPPROCESS = 0x00000002


def process_table() -> dict:
    """pid -> {ppid, name} for every live process (Toolhelp snapshot)."""
    api = kernel32()
    snapshot = api.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == wintypes.HANDLE(-1).value:
        return {}
    table = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if not api.Process32FirstW(snapshot, ctypes.byref(entry)):
            return {}
        while True:
            table[int(entry.th32ProcessID)] = {
                "ppid": int(entry.th32ParentProcessID),
                "name": str(entry.szExeFile),
            }
            if not api.Process32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        api.CloseHandle(snapshot)
    return table


def descendants(roots, table) -> set:
    children = {}
    for pid, info in table.items():
        children.setdefault(info["ppid"], set()).add(pid)
    seen = set()
    stack = [int(pid) for pid in roots]
    while stack:
        pid = stack.pop()
        for child in children.get(pid, ()):
            if child not in seen:
                seen.add(child)
                stack.append(child)
    return seen


def pid_alive(pid) -> bool:
    if not pid:
        return False
    api = kernel32()
    handle = api.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        if not api.GetExitCodeProcess(handle, ctypes.byref(code)):
            return False
        return code.value == STILL_ACTIVE
    finally:
        api.CloseHandle(handle)


def cpu_seconds(pid):
    api = kernel32()
    handle = api.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        creation, exit_, kernel, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        if not api.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_),
                                   ctypes.byref(kernel), ctypes.byref(user)):
            return None
        def seconds(value):
            return ((value.dwHighDateTime << 32) | value.dwLowDateTime) / 1e7
        return seconds(kernel) + seconds(user)
    finally:
        api.CloseHandle(handle)


def process_creation_epoch(pid):
    """Wall-clock seconds since 1970 when the process started, or None."""
    api = kernel32()
    handle = api.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not handle:
        return None
    try:
        creation, exit_, kernel, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
        if not api.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_),
                                   ctypes.byref(kernel), ctypes.byref(user)):
            return None
        ticks = (creation.dwHighDateTime << 32) | creation.dwLowDateTime
        return ticks / 1e7 - 11644473600.0
    finally:
        api.CloseHandle(handle)


PS_METRICS = (
    "$ErrorActionPreference='Stop';"
    "$p=Get-CimInstance Win32_PerfFormattedData_PerfProc_Process -ErrorAction Stop | "
    "Where-Object { $_.IDProcess -gt 0 } | "
    "Select-Object IDProcess,Name,WorkingSetPrivate,PrivateBytes,HandleCount;"
    "$q=Get-CimInstance Win32_Process -ErrorAction Stop | "
    "Select-Object ProcessId,ParentProcessId;"
    "ConvertTo-Json -Compress -InputObject @{perf=@($p);proc=@($q)}"
)


def perf_table():
    """Return (by_pid, parent_by_pid, helper_pid). The helper itself is excluded later."""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", PS_METRICS],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace", creationflags=creationflags)
    try:
        out, err = proc.communicate(timeout=45)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        raise RuntimeError("performance counter query timed out")
    if proc.returncode != 0:
        raise RuntimeError(f"performance counter query failed ({proc.returncode}): {err.strip()[:400]}")
    try:
        data = json.loads(out)
    except ValueError as exc:
        raise RuntimeError(f"performance counter output was not JSON: {exc}") from None
    by_pid = {}
    for row in data.get("perf") or []:
        try:
            pid = int(row["IDProcess"])
        except (KeyError, TypeError, ValueError):
            continue
        if pid <= 0:
            continue
        by_pid[pid] = {
            "name": str(row.get("Name") or ""),
            "ws_private": int(row.get("WorkingSetPrivate") or 0),
            "private_bytes": int(row.get("PrivateBytes") or 0),
            "handles": int(row.get("HandleCount") or 0),
        }
    parents = {}
    for row in data.get("proc") or []:
        try:
            parents[int(row["ProcessId"])] = int(row["ParentProcessId"])
        except (KeyError, TypeError, ValueError):
            continue
    return by_pid, parents, proc.pid


def process_metrics(roots, *, extra_parents=None, min_creation_epoch=None):
    """Private working set / private bytes / handles for roots + all descendants.

    The PowerShell measurement process is a child of this process; it is explicitly
    excluded (together with any child of it) so the tool does not measure itself.  A
    pre-existing process whose PID equals a reused parent PID is filtered by creation
    time (it cannot be a descendant of a shell started later).
    """
    by_pid, parents, helper = perf_table()
    table = process_table()
    for pid, info in table.items():
        parents.setdefault(pid, info["ppid"])
        by_pid.setdefault(pid, {"name": info["name"], "ws_private": None,
                                "private_bytes": None, "handles": None})
    if extra_parents:
        for pid, ppid in extra_parents.items():
            parents.setdefault(pid, ppid)
    roots = [int(pid) for pid in roots if pid]
    candidates = descendants(roots, table)
    if min_creation_epoch is not None:
        kept = set()
        for pid in candidates:
            created = process_creation_epoch(pid)
            if created is None or created >= min_creation_epoch:
                kept.add(pid)
        candidates = kept
    pids = set(roots) | candidates
    # Remove the measurement helper's subtree.
    excluded = {helper} | descendants([helper], table)
    pids -= excluded
    rows = []
    missing = []
    for pid in sorted(pids):
        info = by_pid.get(pid)
        if not info or info.get("ws_private") is None:
            missing.append(pid)
            info = info or {"name": table.get(pid, {}).get("name", "?")}
        rows.append({"pid": pid, "name": info.get("name", ""),
                     "ws_private": info.get("ws_private"),
                     "private_bytes": info.get("private_bytes"),
                     "handles": info.get("handles")})
    if missing:
        # Perf counters occasionally lag a freshly created renderer; one fresh query.
        time.sleep(0.2)
        retry, _parents, _helper = perf_table()
        for row in rows:
            if row["pid"] in missing and row["pid"] in retry:
                fresh = retry[row["pid"]]
                row.update(name=fresh.get("name") or row["name"],
                           ws_private=fresh.get("ws_private"),
                           private_bytes=fresh.get("private_bytes"),
                           handles=fresh.get("handles"))
        missing = [row["pid"] for row in rows if row["ws_private"] is None]
    total_ws = sum(row["ws_private"] or 0 for row in rows)
    total_private = sum(row["private_bytes"] or 0 for row in rows)
    total_handles = sum(row["handles"] or 0 for row in rows)
    if missing:
        raise RuntimeError(f"performance counters missing PIDs {missing}")
    return {
        "roots": roots,
        "pids": [row["pid"] for row in rows],
        "processes": rows,
        "working_set_private": total_ws,
        "working_set_private_mb": total_ws / MB,
        "private_bytes": total_private,
        "private_bytes_mb": total_private / MB,
        "handles": total_handles,
        "excluded_helper_pid": helper,
        "sampled_at": time.monotonic(),
    }


def shell_process_ids() -> list:
    """PIDs of every live PromptOptimizer.Shell process (read-only snapshot)."""
    return sorted(pid for pid, info in process_table().items()
                  if "promptoptimizer.shell" in str(info.get("name") or "").lower())


def percentile(values, fraction):
    values = sorted(values)
    if not values:
        return None
    index = max(0, min(len(values) - 1, int(math.ceil(fraction * len(values))) - 1))
    return values[index]


def latency_summary(values):
    if not values:
        return {"count": 0, "p50": None, "p95": None, "max": None, "min": None, "mean": None}
    return {
        "count": len(values),
        "p50": percentile(values, 0.50),
        "p95": percentile(values, 0.95),
        "max": max(values),
        "min": min(values),
        "mean": sum(values) / len(values),
    }


# ---------------------------------------------------------------------------
# probe file channel (same M5-P protocol as tests/web_probe.py)
# ---------------------------------------------------------------------------
class ProbeError(RuntimeError):
    pass


class ProbeHandle:
    __slots__ = ("op", "done", "value", "error")

    def __init__(self, op):
        self.op = op
        self.done = False
        self.value = None
        self.error = None


class ProbeChannel:
    """probe-out tailer (1-2 ms while a latency watch is armed) + probe-in worker."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.out_path = self.directory / "probe-out.jsonl"
        self.in_path = self.directory / "probe-in.jsonl"
        self.in_path.write_bytes(b"")
        self._lines = []          # [(line_dict, recv_monotonic)]
        self._base = 0            # absolute index of self._lines[0]
        self.retain = None        # keep at most this many lines (soak); None keeps all
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._offset = 0
        self._pending = b""
        self._seq = 0
        self._stop = threading.Event()
        self._watch = None
        self._read_thread = threading.Thread(
            target=self._read_loop, name=f"web-rc-probe-{self.directory.name}", daemon=True)
        self._write_queue = queue.Queue()
        self._write_thread = threading.Thread(
            target=self._write_loop, name=f"web-rc-ops-{self.directory.name}", daemon=True)
        self._read_thread.start()
        self._write_thread.start()

    # ----- files ---------------------------------------------------------
    def _pump_locked(self):
        now = time.monotonic()
        if self.out_path.exists():
            try:
                with open(self.out_path, "rb") as stream:
                    stream.seek(self._offset)
                    chunk = stream.read()
            except OSError:
                chunk = b""
            if chunk:
                self._offset += len(chunk)
                self._pending += chunk
                complete, self._pending = (self._pending.split(b"\n")[:-1],
                                           self._pending.split(b"\n")[-1])
                for raw in complete:
                    if not raw.strip():
                        continue
                    try:
                        line = json.loads(raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    self._lines.append((line, now))
                    self._match_locked(line, now)
                if self.retain and len(self._lines) > 2 * self.retain:
                    drop = len(self._lines) - self.retain
                    del self._lines[:drop]
                    self._base += drop

    def _match_locked(self, line, now):
        watch = self._watch
        if not watch or watch["result"] is not None:
            return
        if line.get("ev") not in ("shown", "layout"):
            return
        if line.get("kind") != watch["kind"]:
            return
        if line.get("id") in watch["exclude_ids"]:
            return
        if self._line_count_locked() - 1 < watch["start_index"]:
            return
        watch["result"] = {
            "line": line,
            "recv": now,
            "latency_ms": (now - watch["t0"]) * 1000.0,
        }

    def _line_count_locked(self):
        return self._base + len(self._lines)

    def _read_loop(self):
        while not self._stop.is_set():
            with self._cond:
                if self._stop.is_set():
                    break
                self._pump_locked()
                active = bool(self._watch and self._watch["result"] is None)
                self._cond.wait(0.002 if active else 0.010)

    # ----- observation ---------------------------------------------------
    def mark(self):
        with self._cond:
            self._pump_locked()
            return self._line_count_locked()

    def events(self):
        with self._cond:
            self._pump_locked()
            return [line for line, _recv in self._lines]

    def find(self, predicate, *, after=0):
        with self._cond:
            self._pump_locked()
            start = max(0, after - self._base)
            for offset in range(start, len(self._lines)):
                line, recv = self._lines[offset]
                if predicate(line):
                    return {"line": line, "recv": recv, "index": self._base + offset}
        return None

    def find_first(self, ev, kind, *, after=0):
        return self.find(lambda line: line.get("ev") == ev and line.get("kind") == kind,
                         after=after)

    def ids_for(self, kind):
        with self._cond:
            self._pump_locked()
            return {line.get("id") for line, _recv in self._lines
                    if line.get("kind") == kind and line.get("id")}

    def hidden_event(self, identifier, after=0):
        return self.find(lambda line: line.get("ev") == "hidden" and line.get("id") == identifier,
                         after=after)

    # ----- latency watch -------------------------------------------------
    def arm(self, kind, t0, exclude_ids=()):
        with self._cond:
            self._pump_locked()
            self._watch = {
                "kind": kind,
                "t0": t0,
                "start_index": self._line_count_locked(),
                "exclude_ids": set(exclude_ids),
                "result": None,
            }
            self._cond.notify_all()

    def watch_result(self):
        with self._cond:
            self._pump_locked()
            return None if not self._watch else self._watch["result"]

    def clear_watch(self):
        with self._cond:
            self._watch = None

    # ----- probe-in ------------------------------------------------------
    def submit(self, op, **fields):
        handle = ProbeHandle(op)
        self._write_queue.put((handle, op, fields))
        return handle

    def _write_loop(self):
        while not self._stop.is_set():
            try:
                handle, op, fields = self._write_queue.get(timeout=0.1)
            except queue.Empty:
                continue
            if handle is None:
                break
            try:
                with self._lock:
                    self._seq += 1
                    seq = self._seq
                payload = {"seq": seq, "op": op, **fields}
                with open(self.in_path, "ab") as stream:
                    stream.write(json.dumps(payload, ensure_ascii=False).encode("utf-8") + b"\n")
                    stream.flush()
                deadline = time.monotonic() + 30.0
                with self._cond:
                    while not self._stop.is_set():
                        self._pump_locked()
                        found = None
                        for line, _recv in reversed(self._lines):
                            if line.get("ev") == "result" and line.get("seq") == seq:
                                found = line
                                break
                        if found is not None:
                            if found.get("ok"):
                                handle.value = found.get("value")
                            else:
                                handle.error = ProbeError(
                                    f"probe {op} failed: {found.get('error')}")
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            handle.error = ProbeError(f"probe {op} timed out")
                            break
                        self._cond.wait(min(0.05, remaining))
            except Exception as exc:  # noqa: BLE001 - reported to the caller
                handle.error = ProbeError(f"probe {op} failed: {type(exc).__name__}: {exc}")
            finally:
                handle.done = True
                with self._cond:
                    self._cond.notify_all()

    def stop(self):
        self._stop.set()
        self._write_queue.put((None, None, None))
        with self._cond:
            self._cond.notify_all()
        for thread in (self._read_thread, self._write_thread):
            if thread.is_alive():
                thread.join(timeout=0.5)


# ---------------------------------------------------------------------------
# scenario context / driver
# ---------------------------------------------------------------------------
class Ctx:
    def __init__(self, options):
        self.options = options
        self.profile = Path(options.profile)
        self.out = Path(options.out)
        self.lock = threading.RLock()
        self.shells = []
        self.channels = []
        self.run_shells = []
        self.shell_attempts = 0
        self.run_id = 0
        self.router = None
        self.controller = None
        self.channel = None
        self.ready = False
        self.scenario = None
        self.run_call = None
        self.run_returned = None
        self.quit_time = None
        self.rc = None
        self.pump_event = threading.Event()
        self.paste_calls = 0
        self.clipboard_writes = 0
        self.logs = []
        self.errors = []
        self.failures = []
        self.data = {}
        self.sampler_stop = threading.Event()
        self.sampler_thread = None
        self.descendants_seen = {}
        self.controller_events = []
        self.driver = None
        self.watchdog = None
        self.started_at = time.monotonic()
        self.run_start_epoch = time.time()

    # ----- run lifecycle -------------------------------------------------
    def begin_run(self):
        self.run_id += 1
        self.run_start_epoch = time.time()
        self.router = None
        self.controller = None
        self.channel = None
        self.ready = False
        self.run_call = None
        self.run_returned = None
        self.quit_time = None
        self.run_shells = []
        self.shell_attempts = 0
        self.controller_events = []
        self.pump_event.clear()
        self.release_events = []
        self.sampler_stop = threading.Event()
        self.descendants_seen = {}

    def note_shell(self, shell):
        with self.lock:
            self.shell_attempts += 1
            self.shells.append(shell)
            self.run_shells.append(shell)
            channel = getattr(shell, "probe", None)
            if channel is not None:
                self.channels.append(channel)

    def shell_pids(self):
        with self.lock:
            # Live shells only: an exited shell has no counters left to read.
            return [shell.pid for shell in self.run_shells
                    if shell is not None and getattr(shell, "process", None) is not None
                    and shell.pid and shell.process.poll() is None]

    def current_shell(self):
        router = self.router
        return getattr(router, "shell", None) if router is not None else None

    # ----- Qt-thread generator helpers ----------------------------------
    def until(self, predicate, timeout, label):
        deadline = time.monotonic() + float(timeout)
        def check():
            if predicate():
                return True
            if time.monotonic() > deadline:
                raise ScenarioError(f"timed out after {timeout:.1f}s: {label}")
            return False
        return check

    def sleep(self, seconds):
        deadline = time.monotonic() + float(seconds)
        return self.until(lambda: time.monotonic() >= deadline, seconds + 2.0, "sleep")

    def poll(self, predicate, timeout, label):
        """A condition that never raises: times out into a recorded result."""
        deadline = time.monotonic() + float(timeout)
        state = {"ok": False, "timed_out": False, "label": label}
        def check():
            if predicate():
                state["ok"] = True
                return True
            if time.monotonic() > deadline:
                state["timed_out"] = True
                return True
            return False
        check.state = state
        return check

    def post(self, event):
        from prompt_optimizer_clipboard import _ui_post
        _ui_post(event)

    def surface_id(self, kind, required=True):
        web = getattr(self.router, "web", None) if self.router else None
        identifier = web.surface_ids.get(kind) if web is not None else None
        if identifier is None and required:
            raise ScenarioError(f"no {kind} surface is open")
        return identifier

    def surface_present(self, kind):
        web = getattr(self.router, "web", None) if self.router else None
        return bool(web is not None and kind in web.surface_ids)

    def wait_surface(self, kind, present, timeout=30.0):
        return self.until(lambda: self.surface_present(kind) == present, timeout,
                          f"{kind} {'present' if present else 'closed'}")

    def wait_shown(self, kind, mark, timeout=30.0):
        return self.until(lambda: self.channel.find_first("shown", kind, after=mark) is not None,
                          timeout, f"probe shown kind={kind}")

    def probe(self, op, **fields):
        if self.channel is None:
            raise ScenarioError("the probe channel is not available")
        return self.channel.submit(op, **fields)

    def await_probe(self, handle, timeout=30.0):
        yield self.until(lambda: handle.done, timeout, f"probe {handle.op}")
        if handle.error is not None:
            raise ScenarioError(str(handle.error))
        return handle.value

    def click(self, kind, selector, timeout=30.0):
        identifier = self.surface_id(kind)
        handle = self.probe("click", id=identifier, selector=selector)
        yield from self.await_probe(handle, timeout)

    def read_text(self, kind, expr=INNER_TEXT, timeout=30.0):
        deadline = time.monotonic() + float(timeout)
        while True:
            identifier = self.surface_id(kind, required=False)
            if identifier:
                handle = self.probe("eval", id=identifier, expr=expr)
                yield self.until(lambda: handle.done, timeout, f"eval {kind}")
                if handle.error is None and isinstance(handle.value, str) and handle.value.strip():
                    return handle.value
            if time.monotonic() > deadline:
                raise ScenarioError(f"no rendered text in {kind} after {timeout:.1f}s")
            yield self.sleep(0.05)

    def make_session(self, texts=(TEXT1, TEXT2)):
        from prompt_optimizer_clipboard import new_enhancement_session
        session = new_enhancement_session(DRAFT, single=len(texts) == 1)
        pending = [session.start_initial(key) for key in session.candidate_ids]
        for request, text in zip(pending, texts):
            session.finish(request.ids, text)
        return session

    def dismiss_toast(self):
        web = getattr(self.router, "web", None) if self.router else None
        if web is not None and "toast" in web.surface_ids:
            web._dismiss("toast")

    def open_result(self, session=None, timeout=30.0):
        mark = self.channel.mark()
        request = object()
        session = session or self.make_session()
        self.post(("picker", DRAFT, POINT, request, TARGET, session, "selection", None))
        yield self.wait_shown("result", mark, timeout)
        return request

    def close_result(self, timeout=30.0):
        if not self.surface_present("result"):
            return
        identifier = self.surface_id("result")
        mark = self.channel.mark()
        yield from self.click("result", RESULT_CLOSE)
        yield self.wait_surface("result", False, timeout)
        yield self.until(
            lambda: self.channel.hidden_event(identifier, after=mark) is not None,
            timeout, "result hidden event")

    def quit(self):
        from PySide6.QtWidgets import QApplication
        self.pump_event.set()
        self.quit_time = time.monotonic()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    # ----- measurement ---------------------------------------------------
    def measure_memory(self, label):
        roots = [os.getpid(), *self.shell_pids()]
        metrics = process_metrics(roots, min_creation_epoch=self.run_start_epoch - 2.0)
        metrics["label"] = label
        metrics["python_threads"] = threading.active_count()
        return metrics

    # ----- background sampler -------------------------------------------
    def start_sampler(self):
        def loop():
            while not self.sampler_stop.wait(0.5):
                table = process_table()
                with self.lock:
                    pids = {pid: info["name"] for pid, info in table.items()}
                    threshold = self.run_start_epoch - 2.0
                    for shell_pid in self.shell_pids():
                        for child in descendants([shell_pid], table):
                            created = process_creation_epoch(child)
                            if created is not None and created < threshold:
                                continue
                            self.descendants_seen[child] = pids.get(child, "")
        self.sampler_thread = threading.Thread(target=loop, name="web-rc-sampler", daemon=True)
        self.sampler_thread.start()

    def stop_sampler(self):
        self.sampler_stop.set()
        if self.sampler_thread is not None and self.sampler_thread.is_alive():
            self.sampler_thread.join(timeout=1.0)

    def scan_descendants_once(self):
        table = process_table()
        with self.lock:
            threshold = self.run_start_epoch - 2.0
            for shell_pid in self.shell_pids():
                for child in descendants([shell_pid], table):
                    created = process_creation_epoch(child)
                    if created is not None and created < threshold:
                        continue
                    self.descendants_seen[child] = table.get(child, {}).get("name", "")

    # ----- watchdog ------------------------------------------------------
    def arm_watchdog(self, seconds):
        def fire():
            self.errors.append(f"shutdown watchdog fired after {seconds:.0f}s")
            shell = self.current_shell()
            try:
                if shell is not None and shell.pid:
                    shell.process.kill()
            except (OSError, AttributeError):
                pass
            try:
                from PySide6.QtWidgets import QApplication
                app = QApplication.instance()
                if app is not None:
                    app.quit()
            except Exception:
                pass
        self.watchdog = threading.Timer(seconds, fire)
        self.watchdog.daemon = True
        self.watchdog.start()

    def disarm_watchdog(self):
        if self.watchdog is not None:
            self.watchdog.cancel()
            self.watchdog = None


class Driver:
    """Runs one scenario generator on the Qt thread, 10 ms at a time."""

    def __init__(self, ctx):
        from PySide6.QtCore import QTimer
        self.ctx = ctx
        self.gen = None
        self.pending = None
        self.busy = False
        self.ticks = 0
        self.timer = QTimer()
        self.timer.setInterval(ctx.options.tick_ms)
        self.timer.timeout.connect(self.tick)

    def start(self, generator):
        self.gen = generator
        self.pending = None
        self.timer.start()
        self.tick()

    def stop(self):
        self.timer.stop()
        self.gen = None
        self.pending = None

    def tick(self):
        if self.busy:
            return
        self.busy = True
        self.ticks += 1
        try:
            while self.gen is not None:
                failure = None
                if self.pending is not None:
                    try:
                        ready = self.pending()
                    except Exception as exc:  # noqa: BLE001
                        # Raise a failed wait inside the scenario, so its own handling runs.
                        failure, ready = exc, True
                    if not ready:
                        break
                    self.pending = None
                try:
                    condition = self.gen.throw(failure) if failure is not None else next(self.gen)
                except StopIteration:
                    self.gen = None
                    self.timer.stop()
                    break
                except Exception as exc:  # noqa: BLE001
                    self.ctx.errors.append(
                        f"scenario exception: {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
                    self.gen = None
                    self.timer.stop()
                    self.ctx.disarm_watchdog()
                    self.ctx.arm_watchdog(20.0)
                    self.ctx.quit()
                    break
                if condition is not None:
                    self.pending = condition
                    if not condition():
                        break
        finally:
            self.busy = False


# ---------------------------------------------------------------------------
# application wiring
# ---------------------------------------------------------------------------
def build_application(ctx):
    """Patch the real modules so run() uses the probe shell and our recording classes."""
    sys.path.insert(0, str(ROOT / "src"))
    import ui.web_shell as web_shell

    BaseShell = web_shell.ShellProcess

    class ProbeShellProcess(BaseShell):
        def __init__(self, *args, **kwargs):
            index = ctx.shell_attempts + 1
            base = ctx.profile / "shells" / f"{index:03d}"
            base.mkdir(parents=True, exist_ok=True)
            self.probe_index = index
            self.probe = ProbeChannel(base)
            self.ready_monotonic = None
            self.started_monotonic = None
            ctx.note_shell(self)
            extra = list(kwargs.pop("extra_args", ()))
            extra += ["--test-offscreen",
                      "--probe-out", str(self.probe.out_path),
                      "--probe-in", str(self.probe.in_path)]
            # Per-shell WebView2 data avoids a lock fight between a killed shell and its
            # restart; it still lives inside the isolated --profile folder.
            kwargs.setdefault("user_data", base / "webview2")
            super().__init__(*args, extra_args=extra, **kwargs)

        def start(self):
            self.started_monotonic = time.monotonic()
            return super().start()

        def start(self):
            self.started_monotonic = time.monotonic()
            return super().start()

        def _deliver(self, message):
            if message.get("method") == "shell.ready" and self.ready_monotonic is None:
                self.ready_monotonic = time.monotonic()
            return super()._deliver(message)

    web_shell.ShellProcess = ProbeShellProcess

    import ui.web_app as web_app
    web_app.ShellProcess = ProbeShellProcess
    BaseRouter = web_app.WebRouter
    web_app.WebDotController.start = lambda self: None  # Do not sample the desktop.

    class RecordingRouter(BaseRouter):
        def __init__(self, *args, **kwargs):
            fatal = kwargs["fatal"]
            def stop():
                ctx.pump_event.set()  # release the test pump, which does not receive WM_QUIT
                fatal()
            super().__init__(*args, **{**kwargs, "fatal": stop})
            ctx.router = self
            self.ready_seen_at = None
            if ctx.driver is not None:
                ctx.driver.stop()
            ctx.driver = Driver(ctx)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, lambda: bootstrap(ctx))

    web_app.WebRouter = RecordingRouter
    real_run = web_app.run

    def run_recorder(core_module, *, open_settings=False, tray_executable=None):
        ctx.run_call = time.monotonic()
        try:
            # Even when called by the EXE path, the automated desktop stays isolated from Explorer.
            return real_run(core_module, open_settings=open_settings, tray_executable=None)
        finally:
            ctx.run_returned = time.monotonic()

    web_app.run = run_recorder
    return web_app


def build_qt_application(ctx):
    """Patch the classic Qt runtime, which is the path main() takes for PROMPT_OPT_UI=qt."""
    sys.path.insert(0, str(ROOT / "src"))
    import ui.qt.runtime as qt_runtime
    import ui.qt.dots as qt_dots

    # The dot probe samples the real desktop; this check never inspects a real window.
    def start_without_desktop_probe(self):
        ctx.data["dots_sampler"] = "disabled for the automated Qt backend check"
        return None

    qt_dots.DotController.start = start_without_desktop_probe
    BaseQtRuntime = qt_runtime.QtRuntime

    class RecordingQtRuntime(BaseQtRuntime):
        def __init__(self, core):
            super().__init__(core)
            ctx.controller = self
            ctx.data["qt_runtime_constructed"] = True
            if ctx.driver is not None:
                ctx.driver.stop()
            ctx.driver = Driver(ctx)
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, lambda: bootstrap_qt(ctx))

        def dispatch(self, event):
            ctx.controller_events.append((time.monotonic(), event))
            return super().dispatch(event)

    qt_runtime.QtRuntime = RecordingQtRuntime
    real_run = qt_runtime.run

    def run_recorder(core_module, *, open_settings=False):
        ctx.run_call = time.monotonic()
        ctx.data["qt_run_called"] = True
        try:
            return real_run(core_module, open_settings=open_settings)
        finally:
            ctx.run_returned = time.monotonic()

    qt_runtime.run = run_recorder
    return qt_runtime


def bootstrap_qt(ctx):
    """Qt-thread start: wait for the native startup event, then run the scenario."""
    if ctx.driver is None:
        return

    def boot():
        yield ctx.until(lambda: ctx.controller is not None, 30.0, "Qt controller construction")
        ctx.arm_watchdog(max(60.0, ctx.options.scenario_timeout))
        yield from ctx.scenario(ctx)

    ctx.driver.start(boot())


def bootstrap(ctx):
    """Qt-thread start: wait for the router/web runtime, then run the scenario."""
    if ctx.driver is None:
        return

    def boot():
        yield ctx.until(lambda: ctx.router is not None, 30.0, "router construction")
        def ready_or_failed():
            web = getattr(ctx.router, "web", None)
            return bool((web is not None and getattr(web, "ready", False))
                        or ctx.router.failed)
        yield ctx.until(ready_or_failed, 60.0, "web runtime ready or fatal exit")
        ctx.ready = bool(getattr(ctx.router, "web", None) is not None
                         and getattr(ctx.router.web, "ready", False))
        if ctx.ready:
            shell = ctx.current_shell()
            ctx.channel = getattr(shell, "probe", None)
            ctx.data["shell_ready_monotonic"] = getattr(shell, "ready_monotonic", None)
            ctx.data["web_ready_monotonic"] = time.monotonic()
            ctx.start_sampler()
        ctx.arm_watchdog(max(60.0, ctx.options.scenario_timeout))
        yield from ctx.scenario(ctx)

    ctx.driver.start(boot())


def install_core_fakes(ctx):
    """No global input, no real clipboard, no model/network request."""
    import urllib.request
    import prompt_optimizer_clipboard as core

    core._register_input = lambda: True
    core.start_mouse_hook = lambda: False
    core._start_services = lambda *args, **kwargs: None

    def pump():
        return ctx.pump_event.wait()

    core._pump_input = pump
    core._release_input = lambda: ctx.release_events.append("released")
    core._report_ui_failure = lambda key: ctx.release_events.append(key)
    core.credentials.status = lambda _provider: "missing"

    board = {"text": ""}

    def fake_set(text):
        ctx.clipboard_writes += 1
        board["text"] = text

    def fake_get():
        return board["text"]

    def paste_guard(*args, **kwargs):
        ctx.paste_calls += 1
        return None

    core.set_clipboard_text = fake_set
    core.get_clipboard_text = fake_get
    core._copy_current_selection = lambda *args, **kwargs: None
    core._selection_target = lambda *args, **kwargs: None
    core._apply_choice = paste_guard
    core.tap_ctrl = paste_guard
    core._paste = paste_guard
    # Display-only helpers must not inspect real windows.
    core._target_app = lambda *args, **kwargs: "Fixture"
    core._capture_app = lambda *args, **kwargs: "Fixture"
    core._proc_name_of = lambda *args, **kwargs: "fixture-editor.exe"
    core._cursor_pos = lambda *args, **kwargs: (400, 280)
    core.aoi_post = lambda *args, **kwargs: None

    real_log = core.log

    def log(message):
        with ctx.lock:
            ctx.logs.append((time.monotonic(), str(message)))
        try:
            real_log(message)
        except Exception:
            pass

    core.log = log

    def forbidden(*args, **kwargs):
        raise AssertionError("model/network use is disabled in web_rc_check")

    if hasattr(core, "run_enhancement"):
        core.run_enhancement = forbidden
    client = getattr(core, "_model_client", None)
    if client is not None:
        client.open_request = forbidden
    urllib.request.urlopen = forbidden
    return core


# ---------------------------------------------------------------------------
# scenarios
# ---------------------------------------------------------------------------
def scenario_smoke(ctx):
    first_run = ctx.options.first_run
    ctx.data["first_run"] = first_run
    if not ctx.ready:
        ctx.failures.append("the web runtime never became ready")
        yield ctx.sleep(0.1)
        ctx.quit()
        return

    onboarding = {"shown": False, "rendered": False}
    if first_run:
        # web_app posts ("onboarding",) from the native thread before the first shell.ready.
        # The router holds that event and releases it to the web
        # runtime once it is ready, so the app shows onboarding by itself. The tool posts the
        # event again only if it has not appeared: an unconditional second post re-renders
        # the surface while the close click below is in flight, and the click can be lost
        # (RC2 rc_verify 2026-12-12, smoke --first-run, 1 of 2 runs).
        wait = ctx.poll(
            lambda: ctx.channel.find_first("shown", "onboarding", after=0) is not None,
            3.0, "onboarding shown by the app")
        yield wait
        ctx.data["onboarding_posted_by_tool"] = not wait.state.get("ok")
        if not wait.state.get("ok"):
            ctx.post(("onboarding",))
            wait = ctx.poll(
                lambda: ctx.channel.find_first("shown", "onboarding", after=0) is not None,
                10.0, "onboarding shown")
            yield wait
        onboarding["shown"] = bool(wait.state.get("ok"))
        if onboarding["shown"]:
            text = yield from ctx.read_text("onboarding")
            onboarding["rendered"] = bool(text.strip())
            mark = ctx.channel.mark()
            yield from ctx.click("onboarding", ONBOARDING_CLOSE)
            yield ctx.wait_surface("onboarding", False, 15)
            yield ctx.until(
                lambda: ctx.channel.find(
                    lambda line: (line.get("ev") == "hidden"
                                  and line.get("kind") == "onboarding"), after=mark) is not None,
                15, "onboarding hidden")
    else:
        yield ctx.sleep(0.3)
        onboarding["shown"] = ctx.channel.find_first("shown", "onboarding", after=0) is not None
    ctx.data["onboarding"] = onboarding

    # result with two completed candidates
    session = ctx.make_session()
    request = object()
    mark = ctx.channel.mark()
    ctx.post(("picker", DRAFT, POINT, request, TARGET, session, "selection", None))
    yield ctx.wait_shown("result", mark, 30)
    result_text = yield from ctx.read_text("result")
    yield from ctx.close_result()

    # verified outcome toast
    mark = ctx.channel.mark()
    ctx.post(("replace_outcome", "verified", "Fixture", "smoke-undo", False))
    yield ctx.wait_shown("toast", mark, 30)
    toast_text = yield from ctx.read_text("toast", TOAST_TEXT)

    # settings window
    mark = ctx.channel.mark()
    ctx.post(("settings",))
    yield ctx.wait_shown("settings", mark, 30)
    settings_text = yield from ctx.read_text("settings")
    yield from ctx.click("settings", SETTINGS_CLOSE)
    yield ctx.wait_surface("settings", False, 15)

    ctx.data["rendered"] = {
        "result": bool(result_text.strip()),
        "toast": bool(toast_text.strip()),
        "settings": bool(settings_text.strip()),
    }
    ctx.data["text_lengths"] = {
        "result": len(result_text), "toast": len(toast_text), "settings": len(settings_text),
    }

    # close the toast before shutdown so only the shell remains
    ctx.dismiss_toast()
    yield ctx.sleep(0.2)
    ctx.arm_watchdog(30.0)
    ctx.quit()


def scenario_qt(ctx):
    """Qt path: native startup event, toast and settings handled by QtRuntime, clean quit."""
    events = ctx.controller_events

    def seen(kind, after=0):
        return any(event[0] == kind for _at, event in events[after:])

    # run() emits ("onboarding",) or ("settings",) from its native thread.
    yield ctx.until(lambda: seen("onboarding") or seen("settings"), 60.0,
                    "native startup event reaches the Qt runtime")
    ctx.data["startup_event"] = next(event[0] for _at, event in events
                                    if event[0] in ("onboarding", "settings"))
    ctx.data["startup_reached_qt"] = True

    # A toast event must be dispatched by QtRuntime and produce its widget.
    mark = len(events)
    ctx.post(("toast", "qt backend fixture toast", "info"))
    yield ctx.until(lambda: seen("toast", mark), 20.0, "toast event reaches Qt")
    yield ctx.until(lambda: getattr(ctx.controller, "toast", None) is not None, 20.0,
                    "toast widget")
    toast = ctx.controller.toast
    ctx.data["toast"] = {"dispatched": True, "handled": toast is not None,
                         "visible": bool(toast is not None and toast.isVisible())}

    # Settings is the other normal-window path; the same QtRuntime must own it.
    mark = len(events)
    ctx.post(("settings",))
    yield ctx.until(lambda: seen("settings", mark), 20.0, "settings event reaches Qt")
    yield ctx.until(lambda: getattr(ctx.controller, "settings", None) is not None, 30.0,
                    "settings window")
    settings = ctx.controller.settings
    ctx.data["settings"] = {"dispatched": True, "handled": settings is not None,
                            "visible": bool(settings is not None and settings.isVisible())}

    if toast is not None:
        toast.close()
    if settings is not None:
        settings.close()
    yield ctx.sleep(0.2)
    ctx.arm_watchdog(30.0)
    ctx.quit()


def scenario_budgets(ctx):
    if not ctx.ready:
        ctx.failures.append("the web runtime never became ready")
        yield ctx.sleep(0.1)
        ctx.quit()
        return

    # (a) idle after ready, no panel opened
    yield ctx.sleep(ctx.options.idle_settle)
    idle = ctx.measure_memory("idle_after_ready")
    ctx.data["memory_idle"] = idle

    # result
    yield from ctx.open_result()
    result_text = yield from ctx.read_text("result")
    # review, then close it (closing the review dismisses the kept picker)
    mark = ctx.channel.mark()
    yield from ctx.click("result", RESULT_REVIEW)
    yield ctx.wait_shown("review", mark, 30)
    review_text = yield from ctx.read_text("review")
    yield from ctx.click("review", SETTINGS_CLOSE)
    yield ctx.wait_surface("review", False, 15)
    yield ctx.wait_surface("result", False, 15)
    # settings
    mark = ctx.channel.mark()
    ctx.post(("settings",))
    yield ctx.wait_shown("settings", mark, 30)
    settings_text = yield from ctx.read_text("settings")
    yield from ctx.click("settings", SETTINGS_CLOSE)
    yield ctx.wait_surface("settings", False, 15)
    yield ctx.sleep(1.0)
    opened = ctx.measure_memory("after_result_review_settings")
    ctx.data["memory_opened"] = opened
    ctx.data["surfaces"] = {
        "result_shown": True, "review_shown": bool(review_text.strip()),
        "settings_shown": bool(settings_text.strip()),
        "result_closed": not ctx.surface_present("result"),
        "review_closed": not ctx.surface_present("review"),
        "settings_closed": not ctx.surface_present("settings"),
    }
    ctx.data["rendered"] = {
        "result": bool(result_text.strip()), "review": bool(review_text.strip()),
        "settings": bool(settings_text.strip()),
    }

    # result first-paint latency
    result_latencies = []
    for _index in range(LATENCY_SAMPLES):
        session = ctx.make_session()
        request = object()
        ctx.dismiss_toast()
        yield ctx.sleep(0.05)
        exclude = ctx.channel.ids_for("result")
        t0 = time.monotonic()
        ctx.channel.arm("result", t0, exclude)
        ctx.post(("picker", DRAFT, POINT, request, TARGET, session, "selection", None))
        yield ctx.until(lambda: ctx.channel.watch_result() is not None, 30, "result watch")
        watch = ctx.channel.watch_result()
        result_latencies.append(watch["latency_ms"])
        ctx.channel.clear_watch()
        yield from ctx.close_result()
        yield ctx.sleep(0.05)
    ctx.data["latency_result"] = {
        "samples_ms": result_latencies,
        "summary": latency_summary(result_latencies),
        "budget_ms": RESULT_LATENCY_BUDGET_MS,
        "note": ("Measured from the Python dispatch timestamp to the shell probe's shown/layout "
                 "event with --test-offscreen (timer resolution about 16 ms)."),
    }

    # toast show latency
    toast_latencies = []
    for _index in range(LATENCY_SAMPLES):
        ctx.dismiss_toast()
        yield ctx.sleep(0.03)
        exclude = ctx.channel.ids_for("toast")
        t0 = time.monotonic()
        ctx.channel.arm("toast", t0, exclude)
        ctx.post(("replace_outcome", "not_replaced", "Fixture", None, True))
        yield ctx.until(lambda: ctx.channel.watch_result() is not None, 30, "toast watch")
        watch = ctx.channel.watch_result()
        toast_latencies.append(watch["latency_ms"])
        ctx.channel.clear_watch()
    ctx.dismiss_toast()
    ctx.data["latency_toast"] = {
        "samples_ms": toast_latencies,
        "summary": latency_summary(toast_latencies),
        "budget_ms": None,
    }

    yield ctx.sleep(0.2)
    ctx.arm_watchdog(30.0)
    ctx.quit()


def scenario_recovery(ctx):
    """Run 1: kill twice.  Run 2 is launched with a missing PROMPT_OPT_SHELL."""
    if not ctx.ready:
        ctx.failures.append("the web runtime never became ready")
        yield ctx.sleep(0.1)
        ctx.quit()
        return

    run = {}
    # result before the first kill proves the surface works in this run
    yield from ctx.open_result()
    yield from ctx.read_text("result")
    yield from ctx.close_result()

    first = ctx.current_shell()
    first_pid = first.pid
    t_kill = time.monotonic()
    first.process.kill()
    yield ctx.until(
        lambda: (ctx.router is not None and not ctx.router.failed
                 and getattr(ctx.router, "web", None) is not None
                 and ctx.router.web.ready
                 and ctx.current_shell() is not None
                 and ctx.current_shell() is not first),
        90.0, "router restart after the first kill")
    second = ctx.current_shell()
    restart_observed = time.monotonic()
    restart_ms = (restart_observed - t_kill) * 1000.0
    run["first_kill"] = {
        "killed_pid": first_pid,
        "restarted": True,
        "restart_ms": restart_ms,
        "shell_ready_after_kill_ms": ((second.ready_monotonic or restart_observed) - t_kill) * 1000.0,
        "router_failed": ctx.router.failed,
    }
    ctx.channel = second.probe
    yield from ctx.open_result()
    yield from ctx.read_text("result")
    yield from ctx.close_result()
    run["result_after_restart"] = True

    run["second_pid"] = second.pid
    ctx.data["run1"] = run
    second.process.kill()
    yield ctx.until(lambda: False, 30.0, "fatal exit after second disconnect")


def scenario_missing_shell(ctx):
    yield ctx.until(lambda: False, 30.0, "fatal exit after missing shell")


def scenario_soak(ctx):
    minutes = ctx.options.minutes
    if not ctx.ready:
        ctx.failures.append("the web runtime never became ready")
        yield ctx.sleep(0.1)
        ctx.quit()
        return
    yield ctx.sleep(2.0)
    total_seconds = max(1.0, minutes * 60.0)
    # The generic boot watchdog is sized for short scenarios; soak needs its full duration.
    ctx.disarm_watchdog()
    ctx.arm_watchdog(total_seconds + 120.0)
    started = time.monotonic()
    next_sample = started + 30.0
    trace_base = None
    if ctx.options.tracemalloc:
        import tracemalloc
        tracemalloc.start(8)
    samples = []
    cycles = 0
    cycle_errors = []

    def soak_cycle(index):
        session = ctx.make_session()
        request = object()
        mark = ctx.channel.mark()
        ctx.post(("picker", DRAFT, POINT, request, TARGET, session, "selection", None))
        yield ctx.wait_shown("result", mark, 20)
        ctx.post(("picker_update", request, 0, TEXT1, "success"))
        ctx.post(("picker_update", request, 1, TEXT2, "success"))
        yield ctx.sleep(0.05)
        mark = ctx.channel.mark()
        ctx.post(("replace_outcome", "verified", "Fixture", None, True))
        yield ctx.wait_shown("toast", mark, 20)
        yield from ctx.close_result()
        ctx.dismiss_toast()
        if index % max(1, int(ctx.options.settings_every)) == 0:
            mark = ctx.channel.mark()
            ctx.post(("settings",))
            yield ctx.wait_shown("settings", mark, 20)
            yield from ctx.click("settings", SETTINGS_CLOSE)
            yield ctx.wait_surface("settings", False, 15)

    restarts = 0
    ctx.channel.retain = 4000
    while time.monotonic() - started < total_seconds:
        # Bound the tool's own bookkeeping so the samples measure the application.
        del ctx.logs[:-2000]
        del ctx.controller_events[:-2000]
        # Follow the router to a restarted shell (a restart itself is a soak failure).
        probe = getattr(ctx.current_shell(), "probe", None)
        if probe is not None and probe is not ctx.channel:
            restarts += 1
            ctx.errors.append(f"soak: the shell restarted before cycle {cycles + 1}")
            ctx.channel = probe
            ctx.channel.retain = 4000
        cycles += 1
        try:
            yield from soak_cycle(cycles)
        except ScenarioError as exc:
            cycle_errors.append(f"cycle {cycles}: {exc}")
            ctx.errors.append(f"soak cycle {cycles}: {exc}")
            ctx.dismiss_toast()
            try:
                yield from ctx.close_result(5.0)
            except ScenarioError:
                pass
        if ctx.router is None or ctx.router.failed:
            ctx.failures.append("the router fell back to Qt during soak")
            break
        if time.monotonic() >= next_sample:
            try:
                metrics = ctx.measure_memory(f"soak_{len(samples)}")
            except Exception as exc:  # noqa: BLE001
                ctx.errors.append(f"soak sample failed: {type(exc).__name__}: {exc}")
            else:
                shell = ctx.current_shell()
                browser = [row for row in metrics["processes"]
                           if row["name"].lower().startswith("msedgewebview2")]
                metrics["shell_pid"] = getattr(shell, "pid", None)
                metrics["shell_handles"] = next(
                    (row["handles"] for row in metrics["processes"]
                     if row["pid"] == getattr(shell, "pid", None)), None)
                metrics["browser"] = browser
                metrics["python_threads"] = threading.active_count()
                metrics["elapsed_s"] = time.monotonic() - started
                samples.append(metrics)
                if ctx.options.tracemalloc and trace_base is None:
                    trace_base = tracemalloc.take_snapshot()
            next_sample += 30.0

    traced = None
    if trace_base is not None:
        final = tracemalloc.take_snapshot()
        traced = [
            {"size_diff_kb": round(stat.size_diff / 1024, 1), "count_diff": stat.count_diff,
             "trace": [f"{frame.filename}:{frame.lineno}" for frame in stat.traceback]}
            for stat in final.compare_to(trace_base, "traceback")[:25]]
        tracemalloc.stop()
    import gc
    from collections import Counter
    gc.collect()
    alive = Counter(type(obj).__name__ for obj in gc.get_objects())
    ctx.data["soak"] = {
        "python_objects_top": alive.most_common(15),
        "tracemalloc_top": traced,
        "minutes": minutes,
        "cycles": cycles,
        "samples": samples,
        "cycle_errors": cycle_errors[:20],
        "router_failed": bool(ctx.router.failed) if ctx.router else True,
        "shell_restarts": restarts,
    }
    if not samples:
        ctx.failures.append("no soak memory samples were collected")
    else:
        values = [sample["working_set_private_mb"] for sample in samples]
        third = max(1, len(values) // 3)
        first_avg = sum(values[:third]) / len(values[:third])
        last_avg = sum(values[-third:]) / len(values[-third:])
        growth_pct = ((last_avg - first_avg) / first_avg * 100.0) if first_avg else 0.0
        ctx.data["soak"]["growth"] = {
            "first_third_avg_mb": first_avg,
            "last_third_avg_mb": last_avg,
            "growth_pct": growth_pct,
            "budget_pct": 10.0,
            "values_mb": values,
        }
    yield ctx.sleep(0.2)
    ctx.arm_watchdog(30.0)
    ctx.quit()


def scenario_cpu(ctx):
    if not ctx.ready:
        ctx.failures.append("the web runtime never became ready")
        yield ctx.sleep(0.1)
        ctx.quit()
        return
    cores = os.cpu_count() or 1
    yield ctx.sleep(3.0)
    idle = yield from measure_cpu_window(ctx, 60.0, "idle", cores)
    ctx.data["idle"] = idle
    yield from ctx.open_result()
    yield from ctx.read_text("result")
    busy = yield from measure_cpu_window(ctx, 60.0, "result_visible", cores)
    ctx.data["result_visible"] = busy
    yield from ctx.close_result()
    ctx.data["cores"] = cores
    yield ctx.sleep(0.2)
    ctx.arm_watchdog(30.0)
    ctx.quit()


def measure_cpu_window(ctx, seconds, label, cores):
    started = time.monotonic()

    def current_pids():
        table = process_table()
        roots = [os.getpid(), *ctx.shell_pids()]
        candidates = descendants(roots, table)
        threshold = ctx.run_start_epoch - 2.0
        kept = set()
        for pid in candidates:
            created = process_creation_epoch(pid)
            if created is None or created >= threshold:
                kept.add(pid)
        return set(roots) | kept

    pids = current_pids()
    pids.discard(0)
    previous = {pid: cpu_seconds(pid) for pid in pids if pid_alive(pid)}
    previous = {pid: value for pid, value in previous.items() if value is not None}
    delta = 0.0
    wall = 0.0
    last = started
    missed = set()
    while time.monotonic() - started < seconds:
        yield ctx.sleep(5.0)
        now = time.monotonic()
        current_pids_now = current_pids()
        current = {pid: cpu_seconds(pid) for pid in current_pids_now if pid_alive(pid)}
        current = {pid: value for pid, value in current.items() if value is not None}
        wall += now - last
        last = now
        for pid, value in current.items():
            if pid in previous:
                delta += max(0.0, value - previous[pid])
            else:
                missed.add(pid)
        missed |= {pid for pid in previous if pid not in current}
        previous = current
    wall = max(wall, 0.001)
    return {
        "label": label,
        "seconds": wall,
        "cpu_seconds": delta,
        "cores": cores,
        "average_percent": delta / wall / cores * 100.0,
        "processes_seen": len(previous),
        "pids_entered_or_left": sorted(missed),
    }


# ---------------------------------------------------------------------------
# mode evaluation / output
# ---------------------------------------------------------------------------
def evaluate_smoke(ctx):
    failures = list(ctx.failures)
    data = ctx.data
    rendered = data.get("rendered") or {}
    for key in ("result", "toast", "settings"):
        if not rendered.get(key):
            failures.append(f"{key} did not render")
    onboarding = data.get("onboarding") or {}
    if ctx.options.first_run:
        if not onboarding.get("shown"):
            failures.append("onboarding surface was never shown in the web UI")
        if not onboarding.get("rendered"):
            failures.append("onboarding surface had no rendered text")
    else:
        if onboarding.get("shown"):
            failures.append("onboarding appeared even though a scenario is configured")

    shell = ctx.run_shells[-1] if ctx.run_shells else None
    process = getattr(shell, "process", None) if shell is not None else None
    exit_code = getattr(process, "returncode", None)
    if exit_code is None and process is not None:
        try:
            process.wait(timeout=5.0)
            exit_code = process.returncode
        except subprocess.TimeoutExpired:
            exit_code = None
    ctx.scan_descendants_once()
    with ctx.lock:
        seen = dict(ctx.descendants_seen)
    alive = {pid: name for pid, name in seen.items() if pid_alive(pid)}
    shutdown = {
        "quit_requested": ctx.quit_time is not None,
        "run_returned": ctx.run_returned is not None,
        "run_return_ms": ((ctx.run_returned - ctx.quit_time) * 1000.0
                          if ctx.run_returned and ctx.quit_time else None),
        "shell_exit_code": exit_code,
        "descendants_seen": len(seen),
        "descendants_alive": alive,
        "webview2_alive": {pid: name for pid, name in alive.items()
                           if "msedgewebview2" in (name or "").lower()},
    }
    if not shutdown["quit_requested"]:
        failures.append("the scenario never requested shutdown")
    if shutdown["run_return_ms"] is None:
        failures.append("run() did not return after quit")
    if ctx.rc not in (0, None):
        failures.append(f"run() returned {ctx.rc}")
    if exit_code != 0:
        failures.append(f"the shell did not exit with code 0 (got {exit_code})")
    if alive:
        failures.append(f"{len(alive)} shell descendant process(es) survived shutdown: "
                        f"{sorted(alive)}")
    return failures, {"shutdown": shutdown}


def evaluate_qt(ctx):
    """Every Qt-path condition of the --backend qt smoke mode."""
    failures = list(ctx.failures) + list(ctx.errors)
    data = ctx.data
    if not data.get("startup_reached_qt"):
        failures.append("the native startup event did not reach the Qt runtime")
    if not data.get("qt_run_called"):
        failures.append("ui.qt.runtime.run was not called")
    toast = data.get("toast") or {}
    if not (toast.get("handled") and toast.get("visible")):
        failures.append("the toast event was not handled by the Qt runtime")
    settings = data.get("settings") or {}
    if not (settings.get("handled") and settings.get("visible")):
        failures.append("the settings event was not handled by the Qt runtime")
    if ctx.run_shells:
        failures.append(f"{len(ctx.run_shells)} native shell(s) were started on the Qt path")
    if "ui.web_app" in sys.modules:
        failures.append("the web runtime was imported on the Qt path")
    new_shells = data.get("new_shell_pids") or []
    if new_shells:
        failures.append(f"PromptOptimizer.Shell process(es) appeared: {new_shells}")
    if ctx.quit_time is None:
        failures.append("the scenario never requested shutdown")
    if ctx.run_returned is None:
        failures.append("ui.qt.runtime.run did not return after quit")
    if ctx.rc not in (0, None):
        failures.append(f"run() returned {ctx.rc}")
    checks = {
        "startup_reached_qt": bool(data.get("startup_reached_qt")),
        "toast_handled": bool(toast.get("handled") and toast.get("visible")),
        "settings_handled": bool(settings.get("handled") and settings.get("visible")),
        "no_shell_process": not ctx.run_shells and not new_shells,
        "web_runtime_not_imported": "ui.web_app" not in sys.modules,
        "clean_shutdown": bool(ctx.quit_time is not None and ctx.run_returned is not None
                               and ctx.rc in (0, None)),
    }
    return failures, {"qt": checks, "backend": "qt"}


def evaluate_budgets(ctx):
    failures = list(ctx.failures)
    data = ctx.data
    if ctx.rc not in (0, None):
        failures.append(f"run() returned {ctx.rc}")
    idle = data.get("memory_idle")
    opened = data.get("memory_opened")
    if not idle:
        failures.append("idle memory was not measured")
    elif idle["working_set_private_mb"] > IDLE_WS_BUDGET_MB:
        failures.append(f"idle private working set {idle['working_set_private_mb']:.1f} MB "
                        f"> {IDLE_WS_BUDGET_MB:.0f} MB")
    if not opened:
        failures.append("opened-panel memory was not measured")
    elif opened["working_set_private_mb"] > OPENED_WS_BUDGET_MB:
        failures.append(f"opened-panel private working set {opened['working_set_private_mb']:.1f} MB "
                        f"> {OPENED_WS_BUDGET_MB:.0f} MB")
    latency = (data.get("latency_result") or {}).get("summary") or {}
    if latency.get("p95") is None:
        failures.append("result latency was not measured")
    elif latency["p95"] >= RESULT_LATENCY_BUDGET_MS:
        failures.append(f"result first-paint P95 {latency['p95']:.1f} ms "
                        f">= {RESULT_LATENCY_BUDGET_MS:.0f} ms")
    budgets = {
        "idle_working_set_mb": {
            "measured": idle["working_set_private_mb"] if idle else None,
            "budget": IDLE_WS_BUDGET_MB,
            "pass": bool(idle and idle["working_set_private_mb"] <= IDLE_WS_BUDGET_MB),
        },
        "opened_working_set_mb": {
            "measured": opened["working_set_private_mb"] if opened else None,
            "budget": OPENED_WS_BUDGET_MB,
            "pass": bool(opened and opened["working_set_private_mb"] <= OPENED_WS_BUDGET_MB),
        },
        "result_first_paint_p95_ms": {
            "measured": latency.get("p95"),
            "budget": RESULT_LATENCY_BUDGET_MS,
            "pass": bool(latency.get("p95") is not None
                         and latency["p95"] < RESULT_LATENCY_BUDGET_MS),
        },
    }
    return failures, {"budgets": budgets}


def evaluate_recovery(ctx):
    failures = list(ctx.failures)
    run = ctx.data.get("run1", {})
    first = run.get("first_kill", {})
    checks = {"restart_after_first_kill": bool(first.get("restarted") and not first.get("router_failed")),
              "result_after_restart": bool(run.get("result_after_restart")),
              "second_kill": bool(run.get("second_pid")),
              "fatal_logged": sum(msg.startswith("web UI failed:") for _, msg in ctx.logs) == 2,
              "no_qt": not any("Qt UI <-" in msg for _, msg in ctx.logs)}
    for name in ("run1", "run2"):
        row = ctx.data.get(name, {})
        checks[name+"_two_attempts"] = row.get("attempts") == 2
        checks[name+"_fatal"] = row.get("failed") and row.get("exit") == 2
        checks[name+"_input_first"] = row.get("release_order") == ["released", "web_stopped"]
        checks[name+"_no_paste"] = row.get("paste_calls") == 0
    failures.extend(name for name, passed in checks.items() if not passed)
    return failures, {"checks": checks}


def evaluate_soak(ctx):
    failures = list(ctx.failures)
    data = ctx.data.get("soak") or {}
    soak_data = data
    if ctx.rc not in (0, None):
        failures.append(f"run() returned {ctx.rc}")
    if soak_data.get("router_failed"):
        failures.append("the router fell back to Qt during soak")
    errors = list(ctx.errors) + list(soak_data.get("cycle_errors") or [])
    if errors:
        failures.append(f"{len(errors)} error(s)/exception(s) during soak")
    growth = soak_data.get("growth") or {}
    if growth.get("growth_pct") is None:
        failures.append("soak growth was not measured")
    elif growth["growth_pct"] >= 10.0:
        failures.append(f"working-set growth {growth['growth_pct']:.1f}% >= 10%")
    checks = {
        "no_errors": not errors,
        "router_never_failed": not soak_data.get("router_failed"),
        "samples": len(soak_data.get("samples") or []),
        "growth_pct": growth.get("growth_pct"),
        "growth_budget_pct": 10.0,
        "growth_pass": bool(growth.get("growth_pct") is not None
                            and growth["growth_pct"] < 10.0),
    }
    return failures, {"checks": checks, "errors": errors[:20]}


def evaluate_cpu(ctx):
    failures = list(ctx.failures)
    if ctx.rc not in (0, None):
        failures.append(f"run() returned {ctx.rc}")
    idle = ctx.data.get("idle")
    visible = ctx.data.get("result_visible")
    if not idle or not visible:
        failures.append("both CPU windows were not measured")
    checks = {
        "idle_measured": bool(idle),
        "result_visible_measured": bool(visible),
        "idle_average_percent": idle.get("average_percent") if idle else None,
        "result_visible_average_percent": visible.get("average_percent") if visible else None,
    }
    return failures, {"checks": checks}


MODE_FACTORIES = {
    "smoke": (scenario_smoke, evaluate_smoke),
    "budgets": (scenario_budgets, evaluate_budgets),
    "recovery": (scenario_recovery, evaluate_recovery),
    "soak": (scenario_soak, evaluate_soak),
    "cpu": (scenario_cpu, evaluate_cpu),
}


# ---------------------------------------------------------------------------
# orchestration
# ---------------------------------------------------------------------------
def run_one(ctx, core, scenario, *, install_missing_shell=False):
    ctx.scenario = scenario
    if install_missing_shell:
        os.environ["PROMPT_OPT_SHELL"] = str(ctx.profile / "missing-shell.exe")
    else:
        os.environ.pop("PROMPT_OPT_SHELL", None)
    ctx.begin_run()
    try:
        code = core.main()
    except Exception as exc:  # noqa: BLE001
        ctx.errors.append(f"core.main raised: {type(exc).__name__}: {exc}\n{traceback.format_exc()}")
        code = None
    ctx.rc = code
    if ctx.options.mode == "recovery":
        run = ctx.data.setdefault("run2" if install_missing_shell else "run1", {})
        run.update(exit=code, attempts=ctx.shell_attempts, release_order=list(ctx.release_events),
                   failed=bool(ctx.router and ctx.router.failed), paste_calls=ctx.paste_calls)
    ctx.pump_event.set()
    if ctx.driver is not None:
        ctx.driver.stop()
    ctx.stop_sampler()
    ctx.scan_descendants_once()
    # A run's native thread emits native_finished (connected to app.exit) as it unwinds.
    # That queued signal must not exit the *next* run's event loop.
    try:
        if ctx.controller is not None:
            ctx.controller.native_finished.disconnect()
    except (RuntimeError, TypeError):
        pass
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
    except Exception:
        pass
    return code


def finalize_shells(ctx):
    """Close any shell still alive (ours only) and wait briefly for descendants."""
    for shell in list(ctx.run_shells):
        process = getattr(shell, "process", None)
        if process is not None and process.poll() is None:
            try:
                shell.close()
            except Exception as exc:  # noqa: BLE001
                ctx.errors.append(f"shell close failed: {type(exc).__name__}: {exc}")
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        alive = {pid: name for pid, name in ctx.descendants_seen.items() if pid_alive(pid)}
        if not alive:
            break
        time.sleep(0.1)


def write_report(ctx, mode, data, failures, extra):
    report = {
        "mode": mode,
        "backend": getattr(ctx.options, "backend", "web"),
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "process_start_epoch_monotonic": PROCESS_START,
        "python": sys.executable,
        "repo": str(ROOT),
        "profile": str(ctx.profile),
        "options": {
            "mode": mode,
            "backend": getattr(ctx.options, "backend", "web"),
            "out": str(ctx.out),
            "profile": str(ctx.profile),
            "minutes": ctx.options.minutes,
            "first_run": ctx.options.first_run,
            "idle_settle": ctx.options.idle_settle,
        },
        "budgets": {
            "idle_working_set_mb": IDLE_WS_BUDGET_MB,
            "opened_working_set_mb": OPENED_WS_BUDGET_MB,
            "result_first_paint_p95_ms": RESULT_LATENCY_BUDGET_MS,
        },
        "result": data,
        "extra": extra,
        "errors": ctx.errors,
        "failures": failures,
        "pass": not failures,
        "logs": [{"t": t, "message": message} for t, message in ctx.logs[-200:]],
    }
    ctx.out.mkdir(parents=True, exist_ok=True)
    name = mode
    if mode == "smoke":
        if ctx.options.first_run:
            name = "smoke-first-run"
        elif getattr(ctx.options, "backend", "web") == "qt":
            name = "smoke-qt"
    path = ctx.out / f"{name}.json"
    path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    return path, report


def startup_metrics(ctx):
    shell = ctx.run_shells[0] if ctx.run_shells else None
    ready = getattr(shell, "ready_monotonic", None)
    web_ready = ctx.data.get("web_ready_monotonic")
    created = process_creation_epoch(os.getpid())
    if created and ready:
        ready_wall = time.time() - (time.monotonic() - ready)
        process_to_ready_ms = (ready_wall - created) * 1000.0
    else:
        process_to_ready_ms = ((ready - PROCESS_START) * 1000.0 if ready else None)
    data = {
        "process_start_to_shell_ready_ms": process_to_ready_ms,
        "run_call_to_shell_ready_ms": ((ready - ctx.run_call) * 1000.0
                                       if ready and ctx.run_call else None),
        "run_call_to_web_runtime_ready_ms": ((web_ready - ctx.run_call) * 1000.0
                                             if web_ready and ctx.run_call else None),
        "run_call_to_return_ms": ((ctx.run_returned - ctx.run_call) * 1000.0
                                  if ctx.run_returned and ctx.run_call else None),
        "run_exit_code": ctx.rc,
    }
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Measure the real FlowBlown 1.0 web-mode application.")
    parser.add_argument("mode", choices=sorted(MODE_FACTORIES))
    parser.add_argument("--out", default=str(ROOT / "out" / "checks"))
    parser.add_argument("--profile", default=None)
    parser.add_argument("--minutes", type=float, default=10.0)
    parser.add_argument("--shell", help="PromptOptimizer.Shell.exe to test (default: the repo build)")
    parser.add_argument("--tracemalloc", action="store_true",
                        help="soak: report the Python allocations that grew (diagnostic)")
    parser.add_argument("--settings-every", type=int, default=10,
                        help="soak: open and close settings every N cycles")
    parser.add_argument("--first-run", action="store_true")
    parser.add_argument("--idle-settle", type=float, default=2.0)
    parser.add_argument("--tick-ms", type=int, default=10)
    parser.add_argument("--scenario-timeout", type=float, default=300.0)
    parser.add_argument("--backend", choices=("web", "qt"), default="web",
                        help="qt runs the classic Qt path for the smoke mode only")
    options = parser.parse_args(argv)
    if options.backend == "qt" and options.mode != "smoke":
        parser.error("--backend qt is supported by the smoke mode only")
    if DEBUG:
        logging.basicConfig(level=logging.INFO, format="[router] %(name)s %(message)s")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    profile = Path(options.profile) if options.profile else (
        ROOT / "out" / "web-rc-check" / stamp)
    options.profile = str(profile.resolve())
    options.out = str(Path(options.out).resolve())
    setup = prepare_profile(profile, first_run=options.first_run, backend=options.backend)
    if options.shell:
        # An explicit shell build under test (the isolation above cleared PROMPT_OPT_*).
        os.environ["PROMPT_OPT_SHELL"] = str(Path(options.shell).resolve())
        setup["shell"] = os.environ["PROMPT_OPT_SHELL"]

    ctx = Ctx(options)
    ctx.data["isolation"] = setup
    scenario, evaluate = MODE_FACTORIES[options.mode]
    if options.backend == "qt":
        scenario, evaluate = scenario_qt, evaluate_qt
    data = {}
    failures = []
    extra = {}
    extra["startup"] = {}
    if options.backend == "qt":
        ctx.data["shell_pids_before"] = shell_process_ids()

    try:
        app = build_qt_application(ctx) if options.backend == "qt" else build_application(ctx)
        core = install_core_fakes(ctx)
        code = run_one(ctx, core, scenario)
        extra["startup"] = startup_metrics(ctx)
        data = ctx.data
        if options.backend == "qt":
            before = set(data.get("shell_pids_before") or [])
            data["new_shell_pids"] = sorted(set(shell_process_ids()) - before)

        if options.mode == "recovery":
            # The missing-shell start must be a separate run() invocation.  The Qt
            # application object is reused; exec() resets Qt's quit flag.
            run_one(ctx, core, scenario_missing_shell, install_missing_shell=True)
            extra["recovery_second_run"] = {
                "core_main_return": ctx.rc,
                "shell_attempts": ctx.shell_attempts,
            }
            data = ctx.data

        finalize_shells(ctx)
        failures, extra_eval = evaluate(ctx)
        extra.update(extra_eval)
        extra["startup"] = extra.get("startup") or startup_metrics(ctx)
    except Exception as exc:  # noqa: BLE001
        failures = [f"tool failure: {type(exc).__name__}: {exc}"]
        extra["traceback"] = traceback.format_exc()
        data = ctx.data
    finally:
        ctx.disarm_watchdog()
        ctx.stop_sampler()
        for channel in ctx.channels:
            try:
                channel.stop()
            except Exception:
                pass

    path, report = write_report(ctx, options.mode, data, failures, extra)
    summary = {
        "mode": options.mode,
        "backend": options.backend,
        "pass": report["pass"],
        "failures": failures,
        "report": str(path),
    }
    print(json.dumps(summary, indent=2, default=str))
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
