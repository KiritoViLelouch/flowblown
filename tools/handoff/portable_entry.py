"""Initialize UI Automation from this PC's type libraries before the original entry point."""
import ctypes
from contextlib import redirect_stdout
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parent


def bind_uia(probe):
    import comtypes.client

    # Generate both UIAutomationClient and its stdole dependency in memory.
    # A disk cache captures this Windows build's paths and timestamps and
    # would also change the sealed runtime after the first invocation.
    comtypes.client.gen_dir = None
    system = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(system, len(system))
    if not 0 < length < len(system):
        raise OSError("Cannot resolve the Windows system directory")
    library = Path(system.value) / "UIAutomationCore.dll"
    module = comtypes.client.GetModule(str(library))
    if Path(module.__file__).name != "<memory>" or Path(module.typelib_path) != library:
        raise ImportError("Expected in-memory bindings for the local UIAutomationCore library")
    if probe:
        # Same lazy initialization used by uiautomation 2.0.29. No focused
        # element lookup, text access, hotkeys, or interaction with other apps.
        from uiautomation.uiautomation import _AutomationClient
        client = _AutomationClient.instance()
        if client.UIAutomationCore is not module or not client.ViewWalker:
            raise RuntimeError("UI Automation client initialization failed")


def main():
    if len(sys.argv) < 2:
        raise SystemExit("Unknown portable entry point")
    entry, *args = sys.argv[1:]
    probe = entry == "rc_launch.py" and args in (["check", "offline"], ["check", "web"])
    live = entry == "rc_launch.py" and args == ["web", "--from-exe"]
    smoke = entry == "app/tools/web_rc_check.py" and args[:1] == ["smoke"]
    if not (probe or live or smoke):
        raise SystemExit("Unknown portable entry point")
    try:
        if live or args == ["check", "web"]:
            # The executable can be launched from any working directory. Only load
            # the receiver next to this entry, not an installed copy.
            with redirect_stdout(sys.stderr):
                runpy.run_path(str(ROOT / "receive.py"))["integrity"]()
        # The provider can print diagnostics during initialization. Keep the
        # launcher's stdout strictly JSON for the receiver.
        with redirect_stdout(sys.stderr):
            bind_uia(probe)
    except Exception as exc:
        if probe:
            error = f"{type(exc).__name__}: {exc}"
            print(json.dumps({"ok": False, "imports": {
                "comtypes.gen.UIAutomationClient": {"ok": False, "error": error}}}))
        elif live:
            ctypes.windll.user32.MessageBoxW(None, "Startup check failed. Run Verify.cmd for details.",
                                            "FlowBlown", 0x10)
            raise SystemExit(2)
        else:
            raise
        raise SystemExit(1)
    sys.argv = [str(ROOT / entry), *args]
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
