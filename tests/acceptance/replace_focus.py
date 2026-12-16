"""Offline regression with a fresh, noninteractive desktop and a synthetic clipboard."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import hashlib
import runpy
import threading
import time
import json
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import uuid

if os.name != "nt" or not __debug__ or not sys.flags.isolated or not sys.dont_write_bytecode:
    raise SystemExit("Start a fresh Windows Python process with -I -B -X utf8")

u = c.WinDLL("user32", use_last_error=True)


def bind(fn, result, *args):
    fn.argtypes = args
    fn.restype = result
    return fn


def need(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


desktop_name = "FlowBlown-QA9-" + uuid.uuid4().hex
bind(u.GetUserObjectInformationW, w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD))
bind(u.CreateDesktopW, w.HANDLE, w.LPCWSTR, c.c_void_p, c.c_void_p, w.DWORD, w.DWORD, c.c_void_p)
bind(u.SetThreadDesktop, w.BOOL, w.HANDLE)
bind(u.GetThreadDesktop, w.HANDLE, w.DWORD)


def assert_isolated():
    desktop = need(u.GetThreadDesktop(threading.get_native_id()))
    name = c.create_unicode_buffer(256)
    size = w.DWORD()
    need(u.GetUserObjectInformationW(desktop, 2, name, c.sizeof(name), c.byref(size)))
    if name.value != desktop_name:
        raise RuntimeError("Not the test's private desktop")


def isolate():
    desktop = need(u.CreateDesktopW(desktop_name, None, None, 0, 0xc7, None))
    need(u.SetThreadDesktop(desktop))
    assert_isolated()


bind(u.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, c.c_int, c.c_int,
     c.c_int, c.c_int, w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p)
bind(u.GetActiveWindow, w.HWND)
bind(u.GetGUIThreadInfo, w.BOOL, w.DWORD, c.c_void_p)
bind(u.SetActiveWindow, w.HWND, w.HWND)
bind(u.SetFocus, w.HWND, w.HWND)
bind(u.GetFocus, w.HWND)
bind(u.SendMessageW, w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
bind(u.GetWindowTextW, c.c_int, w.HWND, w.LPWSTR, c.c_int)
bind(u.SetWindowTextW, w.BOOL, w.HWND, w.LPCWSTR)
bind(u.DestroyWindow, w.BOOL, w.HWND)


def make_field():
    frame = need(u.CreateWindowExW(0, "STATIC", "FlowBlown test", 0x10cf0000,
                                   5, 5, 400, 190, None, None, None, None))
    field = need(u.CreateWindowExW(0, "EDIT", "", 0x50000080,
                                   8, 8, 350, 65, frame, 42, None, None))
    return frame, field


def focus(target):
    assert_isolated()
    frame, field = target
    u.SetActiveWindow(frame)
    u.SetFocus(field)
    assert u.GetActiveWindow() == frame and u.GetFocus() == field


def content(target):
    buf = c.create_unicode_buffer(256)
    count = u.GetWindowTextW(target[1], buf, len(buf))
    assert 0 < count < len(buf) - 1
    return buf.value


DRAFT = "Summarize this synthetic note"
CHOSEN = "List three synthetic points"
OTHER = "Separate synthetic editor"
BEFORE = "Independent clipboard sentinel"
PREFIX, SUFFIX = "A ", " B"


def denied(*_args, **_kwargs):
    raise AssertionError("A system clipboard, input, provider or network boundary was reached")


def cross_thread_handoff(restore, target):
    """Reproduce the worker-to-editor input queue boundary on this desktop only."""
    desktop = need(u.GetThreadDesktop(threading.get_native_id()))
    results = []

    def worker():
        need(u.SetThreadDesktop(desktop))
        assert_isolated()
        message = w.MSG()
        u.PeekMessageW(c.byref(message), None, 0, 0, 0)
        results.append(restore(target))

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    message = w.MSG()
    while thread.is_alive() and time.monotonic() < deadline:
        while u.PeekMessageW(c.byref(message), None, 0, 0, 1):
            u.TranslateMessage(c.byref(message))
            u.DispatchMessageW(c.byref(message))
        thread.join(.003)
    assert not thread.is_alive() and len(results) == 1
    return results[0]


def run_case(app, first, other, name):
    from ui.web_runtime import WebRuntime
    from ui.contract.py.transport import FakeShell
    focus(first)
    draft = PREFIX + DRAFT + SUFFIX
    if name == "duplicate_span":
        draft += DRAFT
    need(u.SetWindowTextW(first[1], draft))
    need(u.SetWindowTextW(other[1], OTHER))
    start, end = len(PREFIX), len(PREFIX) + len(DRAFT)
    u.SendMessageW(first[1], 0xb1, start, end)
    original_editor = app._replacement_editor()
    assert app._selection_target() == first and original_editor.read(first).selection == (start, end)
    initial = {"text": BEFORE, "extra": b"synthetic non-text format"}
    board, writes, commands, outcomes = initial.copy(), [], [], []

    def set_text(value):
        board.clear()
        board["text"] = value
        writes.append("candidate" if value == CHOSEN else "other")

    def tap(key):
        # Route only the two simulated chords to the active EDIT on this desktop.
        assert_isolated()
        target = app._selection_target()
        assert target in (first, other)
        current = original_editor.read(target)
        assert current and key in (app.VK_C, app.VK_V)
        if key == app.VK_C:
            commands.append("capture")
            a, b = current.selection
            if a != b:
                set_text(current.text[a:b])
        else:
            commands.append("paste")
            value = c.create_unicode_buffer(board["text"])
            u.SendMessageW(target[1], 0xc2, 1, c.addressof(value))

    app.set_clipboard_text = set_text
    app.get_clipboard_text = lambda: board["text"]
    app.tap_ctrl = tap
    app.user32.GetClipboardSequenceNumber = lambda: 1 + len(writes)
    app.undo_state.clear()
    shell = FakeShell()

    def restore(target):
        if name == "handoff_refused":
            return False
        callback = app._return_to_editor
        if name == "frame_only":
            return cross_thread_handoff(callback, target)
        return callback(target)

    runtime = WebRuntime(app, shell, submit=lambda fn: fn(), post=lambda fn: fn(), restore_editor=restore)

    def dispatch(event):
        if event[0] == "replace_outcome":
            outcomes.append(event[1])
        runtime.dispatch(event)

    app._ui_sink = dispatch
    shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})

    def click(surface, action):
        args = {}
        if surface == "result" and action == "replace":
            result = runtime.models[surface]
            index = result["sel"]
            token = result["candidates"][index].get("candidate_token")
            if token is not None:
                args = {"index": index, "candidate_token": token}
        shell.emit("intent", surface_id=runtime.surface_ids[surface], name=action, args=args)

    session = app.new_enhancement_session(DRAFT, single=True)
    ids = session.start_initial(session.candidate_ids[0]).ids
    session.finish(ids, CHOSEN)
    count = 0

    def validate():
        nonlocal count
        count += 1
        if name == "identity_changed" and count > 1:
            return False
        return True

    assert app._read_selection(first, retry=True) == DRAFT and not writes and not commands
    guard = app._bind_selection(first, validate)
    runtime.dispatch(("picker", DRAFT, (5, 10), object(), first, session, "selection", guard))
    if name == "focus_lost":
        focus(other)
    elif name == "frame_only":
        u.SetFocus(first[0])
        assert app._selection_target() == (first[0], first[0])
    elif name == "selection_changed":
        u.SendMessageW(first[1], 0xb1, 0, 1)
    elif name == "became_readonly":
        need(u.SendMessageW(first[1], 0xcf, 1, 0))  # EM_SETREADONLY
    elif name == "became_password":
        u.SendMessageW(first[1], 0xcc, ord("*"), 0)  # EM_SETPASSWORDCHAR
        assert u.SendMessageW(first[1], 0xd2, 0, 0) == ord("*")
    elif name == "duplicate_span":
        u.SendMessageW(first[1], 0xb1, end + len(SUFFIX), len(draft))
    elif name == "collapsed":
        u.SendMessageW(first[1], 0xb1, end, end)

    prepare = app._prepare_undo
    prepared = False

    def prepare_then_change(*args, **kwargs):
        nonlocal prepared
        value = prepare(*args, **kwargs)
        prepared = True
        if name == "focus_during_prepare":
            focus(other)
        elif name == "selection_during_prepare":
            u.SendMessageW(first[1], 0xb1, 0, 1)
        return value

    app._prepare_undo = prepare_then_change
    try:
        click("result", "replace")
    finally:
        app._prepare_undo = prepare
        if name == "became_readonly":
            need(u.SendMessageW(first[1], 0xcf, 0, 0))
        elif name == "became_password":
            u.SendMessageW(first[1], 0xcc, 0, 0)
    if name.endswith("_during_prepare"):
        assert prepared
    after = (content(first), content(other))
    kept = runtime.picker or (runtime.kept and runtime.kept[1])
    retained = bool(kept and kept.target is None
                    and runtime._current_candidates(kept)[kept.selected]["text"] == CHOSEN)
    visible_copy = ("result" in runtime.surface_ids and runtime.models["result"]["can_replace"] is False)
    toast = runtime.models.get("toast") or {}
    result = {"outcomes": outcomes, "kind": toast.get("kind"), "copied": toast.get("copied"),
              "candidate_retained": retained, "copy_result_visible": visible_copy, "first_unchanged": after[0] == draft,
              "second_unchanged": after[1] == OTHER, "clipboard_unchanged": board == initial,
              "writes_before_copy": list(writes), "simulated_chords": list(commands)}
    if name == "normal":
        result["replace_readback"] = after == (PREFIX + CHOSEN + SUFFIX, OTHER)
        assert toast.get("undo_token") and toast["kind"] == "verified"
        click("toast", "undo")
        result["undo_readback"] = (content(first), content(other)) == (draft, OTHER)
        result["pass"] = (result["replace_readback"] and result["undo_readback"]
                          and board == initial and not writes and not commands)
    else:
        explicit = False
        if toast and not toast.get("copied") and retained:
            n = len(writes)
            click("toast", "copy")
            explicit = (writes[n:] == ["candidate"] and board["text"] == CHOSEN
                        and after == (content(first), content(other)))
        if name == "frame_only":
            result["focus_unchanged"] = u.GetFocus() == first[0]
        result["manual_copy"] = explicit
        result["pass"] = (retained and visible_copy and explicit and after == (draft, OTHER)
                          and result.get("focus_unchanged", True)
                          and result["clipboard_unchanged"] and result["writes_before_copy"] == []
                          and not commands and outcomes == ["copy_only"]
                          and result["kind"] == "copyonly" and result["copied"] is False)
    runtime._clear_kept()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rc", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    isolate()
    for name in list(os.environ):
        if name.startswith("PROMPT_OPT_"):
            del os.environ[name]
    os.environ.update(LOCALAPPDATA=str(out), APPDATA=str(out), USERPROFILE=str(out),
                      PROMPT_OPT_CONFIG=str(out / "config.json"), PROMPT_OPT_LOG=str(out / "local.log"),
                      PROMPT_OPT_HISTORY=str(out / "history.jsonl"), PROMPT_OPT_HISTORY_ENABLED="0",
                      PROMPT_OPT_PORTABLE_LIVE="1", PROMPT_OPT_UI="web")
    (out / "config.json").write_text(json.dumps({"language": "en", "scenario": "development",
                                                "candidates": 1, "history_enabled": False}), encoding="utf-8")
    sys.addaudithook(lambda event, _: denied() if event in
                     ("socket.connect", "socket.getaddrinfo", "urllib.Request") else None)
    if args.rc:
        root = args.rc.resolve()
        check = runpy.run_path(str(root / "receive.py"))["integrity"]
        manifest = check()
        source = root / "app/src"
        assert Path(sys.executable).resolve() == root / "runtime/python/python.exe"
        runpy.run_path(str(root / "portable_entry.py"))["bind_uia"](True)
    else:
        source = Path(__file__).resolve().parents[2] / "src"
        manifest = {"commit": "working-copy", "package_revision": "source"}
    sys.path.insert(0, str(source))
    import prompt_optimizer_clipboard as app
    assert Path(app.__file__).resolve().parent == source and app.PORTABLE_LIVE
    app.credentials.store = SimpleNamespace(read=denied, write=denied, delete=denied)
    app._target_app = app._capture_app = lambda _: "QA Edit"
    app.record_history = lambda *a, **k: None
    app.run_enhancement = app._model_client.generate = denied
    app.user32.OpenClipboard = app.user32.EmptyClipboard = app.user32.SetClipboardData = denied
    app.user32.GetClipboardData = app.user32.keybd_event = denied
    app._paste_transaction = denied
    first, other = make_field(), make_field()
    # A hidden desktop cannot own the interactive desktop's foreground. Use this
    # thread's actual active window and focus, never a window from another app.
    owner = threading.get_native_id()

    def active():
        info = app._GuiThreadInfo(size=c.sizeof(app._GuiThreadInfo))
        need(u.GetGUIThreadInfo(owner, c.byref(info)))
        return info.active

    app.user32.GetForegroundWindow = active
    app.user32.GetGUIThreadInfo = lambda _, ptr: u.GetGUIThreadInfo(owner, ptr)
    app._is_own_hwnd = lambda hwnd: hwnd not in (first[0], other[0])
    app._uia_selected_text = lambda _, **kwargs: None
    result = {"commit": manifest["commit"], "revision": manifest["package_revision"],
              "independent_desktop": True, "edit_controls": 2, "native_clipboard": "NOT RUN",
              "clipboard": "synthetic text and binary, write counter", "provider_calls": 0, "cases": {}}
    try:
        for case in ("focus_lost", "frame_only", "selection_changed", "collapsed", "duplicate_span",
                     "identity_changed",
                     "focus_during_prepare", "selection_during_prepare", "handoff_refused",
                     "became_readonly", "became_password", "normal"):
            row = result["cases"][case] = run_case(app, first, other, case)
            print(case, "PASS" if row["pass"] else "FAIL", row["kind"], row["writes_before_copy"], flush=True)
    finally:
        for target in (first, other):
            u.DestroyWindow(target[0])
    if args.rc:
        assert check()["commit"] == manifest["commit"]
    (out / "replace.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n")
    assert all(row["pass"] for row in result["cases"].values())


if __name__ == "__main__":
    main()
