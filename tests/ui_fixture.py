"""Load the production Tk views with isolated state and inert platform/model calls."""

from contextlib import contextmanager
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


SAMPLE = {
    "en": ("Review the release notes before publishing. Flag any unclear changes.",
           "Review the release notes and identify unclear changes before publication.",
           "Group changes by impact and explain why each change matters to readers. "),
    "zh-CN": ("发布前审阅这份更新说明，标出表述含糊的变更。",
              "审阅更新说明，标出可能引起误解的变更，并在发布前修订。",
              "按影响范围归类变更，说明每项变更对读者的意义，并建议可以直接采用的改写。"),
}


class UIFixture:
    def __init__(self, source=None, config=None, mock_legacy_actions=True, *, portable_live=False):
        self.profile = TemporaryDirectory()
        location = Path(self.profile.name)
        if config is not None:
            (location / "config.json").write_text(json.dumps(config), encoding="utf-8")
        self.env = patch.dict(os.environ, {
            **{key: "" for key in os.environ if key.startswith("PROMPT_OPT_")},
            "PROMPT_OPT_CONFIG": str(location / "config.json"),
            "PROMPT_OPT_KEY_FILE": str(location / ".gokey"),
            "PROMPT_OPT_GEMINI_KEY_FILE": str(location / ".gemini_key"),
            "PROMPT_OPT_LOG": str(location / "runs.log"),
            "PROMPT_OPT_STATS": str(location / "model_stats.json"),
            "PROMPT_OPT_STYLE": str(location / "style_profile.md"),
            "PROMPT_OPT_HISTORY": str(location / "history.jsonl"),
            "PROMPT_OPT_CACHE": str(location / "result_cache.json"),
            "PROMPT_OPT_CHIP_IMAGE": str(ROOT / "assets/chip_icon.png"),
            "CODEX_SESSIONS": str(location / "codex"),
            "DSH_SESSIONS": str(location / "dsh"),
        })
        # Remove inherited knobs entirely. The program treats an empty value as
        # an override for some numeric settings.
        self.env.start()
        for key in list(os.environ):
            if key.startswith("PROMPT_OPT_") and not os.environ[key]:
                del os.environ[key]
        if portable_live:
            os.environ["PROMPT_OPT_PORTABLE_LIVE"] = "1"
        app_path = source or ROOT / "src/prompt_optimizer_clipboard.py"
        spec = importlib.util.spec_from_file_location("offline_prompt_optimizer", app_path)
        app = importlib.util.module_from_spec(spec)
        self.network = patch("urllib.request.urlopen", side_effect=AssertionError("Network is disabled"))
        self.network.start()
        with patch.object(ctypes, "WinDLL", side_effect=lambda *_a, **_kw: MagicMock(), create=True), \
                patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True):
            spec.loader.exec_module(app)
        self.app = app
        if hasattr(app, "credentials"):
            # No unit test should query the Windows Credential Manager.
            app.credentials.store = MagicMock()
            app.credentials.store.read.return_value = None
        if hasattr(app, "_model_client"):
            app._model_client.open_request = MagicMock(side_effect=AssertionError("Network is disabled"))
        # The baseline's warm-up is disabled for comparative runs.
        if mock_legacy_actions:
            app._warmup = MagicMock()
            app.benchmark_many = MagicMock(return_value={})
        app._make_noactivate = MagicMock()
        app._apply_round_region = MagicMock()
        app._proc_name_of = MagicMock(return_value="fixture-editor.exe")
        app.record_history = MagicMock()
        app._cursor_pos = MagicMock(return_value=(400, 280))
        app._paste = MagicMock()
        app.set_clipboard_text = MagicMock()
        # Outcome reports check the clipboard; tests never read the real one.
        app.get_clipboard_text = MagicMock(return_value="")

        # Generic/UIA paste is staged only after read-only validation. The real
        # format/ownership rollback is tested separately against synthetic handles.
        @contextmanager
        def stage(text, check):
            if not check():
                yield None
                return
            app.set_clipboard_text(text)
            yield MagicMock(**{"owned.return_value": True})

        app._paste_transaction = stage

    def close(self):
        self.network.stop()
        self.env.stop()
        self.profile.cleanup()
