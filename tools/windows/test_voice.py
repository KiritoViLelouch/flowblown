"""Run isolated draft, pack and WinMM tests. Requires the project runtime dependencies."""
from pathlib import Path
import os
import sys
import tempfile
import unittest


def main():
    root = Path(__file__).resolve().parents[2]
    if sys.platform != "win32" or not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit("Use Windows x64 Python with -I -B -X utf8")
    with tempfile.TemporaryDirectory() as local:
        os.environ.update(LOCALAPPDATA=local, APPDATA=local)
        sys.path[:0] = [str(root / "src"), str(root / "tests")]
        suites = unittest.defaultTestLoader.loadTestsFromNames(
            ["test_voice_winmm", "test_voice_pack", "test_voice", "test_manual_draft"])
        result = unittest.TextTestRunner().run(suites)
        return 0 if result.wasSuccessful() and not result.skipped else 1


if __name__ == "__main__":
    sys.exit(main())
