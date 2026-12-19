#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Windows selection, draft, confirmation and lifecycle coordination for FlowBlown."""
import ctypes
from ctypes import wintypes
import json
import hashlib
import math
import os
import queue
import sqlite3
import sys
import threading
import tempfile
import time
from contextlib import contextmanager, nullcontext
from datetime import datetime
from dataclasses import dataclass, replace
from pathlib import Path

from aoi.adaptation import compile_snapshot, respect_feedback, valid_snapshot
from aoi.evidence import EvidenceService, Event, LIVE, PRIVATE, UNTRUSTED
from aoi.store import Store, now
from aoi.learning import learn
from aoi.manage import Memory
from aoi.portrait import OutgoingStyle, compile_style, valid_style

from dot_trigger import trigger_mode
from enhancement import (DEFAULT_SCENARIO, MIN_CHARS, PROMPT_VERSION, SCENARIOS,
                         ContinuationPerspectiveError, Session, Settings)
from enhancement import continuation_messages, continuation_suffix, preserve_units, rewrite_input, scenario, split_depth
from industrial import inventory as engineering_inventory
from product import DISPLAY
from model_client import (ADAPTERS, MODELS, Client, ModelError, Operation, admitted, configured_id,
                          model_failure_code, model_failure_log)
from provider_credentials import Credentials, WindowsCredentials
from professional import MODES as ENGINEERING_MODES, is_industrial
from prompt_profiles import PreferenceError, ProfileStore
from style_preferences import StylePreferences
from ui_tokens import CAPSULE_SIZE, SPACE, palette
from ui_strings import ANGLE_KEYS, DETAIL_KEYS, resolve_language, translate
from undo_replacement import Replacement, UndoState, fingerprint, utf16
from windows_edit import EditCapacityExceeded, edit_line_endings, native_edit_class
from windows_paste import CLIPBOARD_REFUSALS, ClipboardStageError, WindowsPaste
from windows_uia_edit import (
    PASTE_BACKENDS, UIA_BACKENDS, UIA_RANGE, UIA_RICH, UIA_VALUE, UIAEdit, matches_value_document, range_owned_by_edit,
)


def _load_tk():
    """Import the rollback presentation only when it is selected."""
    global tk, Capsule, ScrollPane, button, card, flow_buttons, heading
    global px, section, status_style, toolbar_rule, ui_scale
    import tkinter as tk
    from ui_design import (
        Capsule, ScrollPane, button, card, flow_buttons, heading, px,
        section, status_style, toolbar_rule, ui_scale,
    )


# UI Automation is optional: without it the in-box chip cannot track the caret.
try:
    import uiautomation as auto
    UIA_OK = True
except Exception:
    auto = None
    UIA_OK = False

# ---------------- configuration ----------------
# Portable profiles are selected by the launcher. Configure providers in Settings.
# Environment variables still override the config file.
CONFIG_PATH = os.environ.get("PROMPT_OPT_CONFIG", os.path.join(os.path.expanduser("~"), ".prompt-optimizer", "config.json"))
PROFILE_PATH = os.environ.get("PROMPT_OPT_PROFILES", os.path.join(
    os.path.dirname(os.path.abspath(CONFIG_PATH)), "prompt_profiles.json"))
prompt_profiles = ProfileStore(PROFILE_PATH)
# Same v1 store and atomic writer. Keep reusable drafts out of active project
# instructions, so a legacy client can still rewrite its own profiles safely.
prompt_templates = ProfileStore(Path(CONFIG_PATH).absolute().with_name("prompt_templates.json"),
                               preserve_body=True, capacity=100)
# Run-local by design. Professional modes do not inherit project or learned data.
engineering_mode = "off"
_engineering_epoch = 0
aoi_store = Store(os.environ.get("PROMPT_OPT_AOI", str(Path(CONFIG_PATH).absolute().with_name("aoi.db"))))
aoi_evidence = EvidenceService(aoi_store, lambda code: log(code))
def _aoi_after_evidence():
    """Runs on the evidence worker after a new event is stored."""
    learn(aoi_store)
    try:
        aoi_memory.discover_examples()
    except Exception as exc:  # discovery must never break evidence capture
        log(f"AOI discover_examples failed: {type(exc).__name__}")


aoi_evidence._after = _aoi_after_evidence
PORTABLE_LIVE = os.environ.get("PROMPT_OPT_PORTABLE_LIVE") == "1"
aoi_memory = Memory(aoi_store, aoi_evidence, lambda *args, **kw: _model_client.generate(*args, **kw),
                    idle_semantic=not PORTABLE_LIVE)
_aoi_undo = None


_cfg = {}
try:
    with open(CONFIG_PATH, "r", encoding="utf-8") as _f:
        data = json.load(_f)
        _cfg = data if isinstance(data, dict) else {}
except Exception:
    pass

MODEL = configured_id(os.environ.get("PROMPT_OPT_MODEL", str(_cfg.get("model") or "gpt-6-luna")))
SESSION_ID = os.environ.get("PROMPT_OPT_SESSION", _cfg.get("session"))
_config_lock = threading.RLock()
_legacy_candidates_default = 3 if _cfg and not PORTABLE_LIVE else 1


def _credential_state(provider):
    states = _cfg.get("provider_credential_state")
    return states.get(provider) if isinstance(states, dict) else None


def _save_credential_state(provider, value):
    with _config_lock:
        states = _cfg.get("provider_credential_state")
        states = dict(states) if isinstance(states, dict) else {}
        states[provider] = value
        return save_config({"provider_credential_state": states})


credentials = Credentials(
    WindowsCredentials(CONFIG_PATH), lambda: _cfg, managed_only=PORTABLE_LIVE,
    legacy_paths={
        "opencode": os.path.join(os.path.expanduser("~"), ".prompt-optimizer", ".gokey"),
        "gemini": os.path.join(os.path.expanduser("~"), ".prompt-optimizer", ".gemini_key"),
    },
    legacy_state=_credential_state, save_state=_save_credential_state,
)


def _provider_key(provider):
    overrides = {
        "opencode": ("PROMPT_OPT_GATEWAY", "gateway"),
        "gemini": ("PROMPT_OPT_GEMINI_URL", "gemini_gateway"),
    }
    if provider in overrides:
        variable, setting = overrides[provider]
        endpoint = os.environ.get(variable, _cfg.get(setting) or ADAPTERS[provider].endpoint)
        if endpoint != ADAPTERS[provider].endpoint and credentials.status(provider) != "managed":
            raise ModelError("legacy_endpoint_unverified")
    return credentials.get(provider)


_model_client = Client(_provider_key, session=SESSION_ID, retry=not PORTABLE_LIVE,
                       diagnostics=lambda line: log(line))


def test_provider_connection(provider, *, pending=None):
    """An explicit metadata probe using the chosen value, with no config changes."""
    return _model_client.connection(provider, pending=pending)


def verify_provider_generation(identity):
    _model_client.verify_generation(identity)


def model_route(name):
    """Return the admitted provider and API ID without including credentials."""
    model = admitted(name, "quick")
    return {"url": ADAPTERS[model.provider].endpoint, "provider": model.provider,
            "api_model_id": model.api_model_id, "effort": model.effort}


def get_scenario():
    return scenario(_cfg)


def set_scenario(value):
    return isinstance(value, str) and value in SCENARIOS and save_config({"scenario": value})


def save_config(updates: dict) -> bool:
    """Merge keys into config.json and keep the in-memory copy in sync.

    Writes atomically (temp file + replace) so a crash mid-write cannot leave a
    truncated config that fails to load on next start.
    """
    global _cfg
    with _config_lock:
        tmp = None
        try:
            merged = dict(_cfg)
            merged.update(updates)
            merged.setdefault("candidates", _legacy_candidates_default)
            model = merged.get("model")
            if isinstance(model, str):
                merged["model"] = configured_id(model)
            slots = merged.get("slot_models")
            if isinstance(slots, list):
                merged["slot_models"] = [configured_id(value) if isinstance(value, str)
                                           else value for value in slots]
            directory = os.path.dirname(os.path.abspath(CONFIG_PATH))
            os.makedirs(directory, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                             prefix=".prompt-opt-", delete=False) as f:
                tmp = f.name
                json.dump(merged, f, ensure_ascii=False, indent=2)
                f.write("\n")
            os.replace(tmp, CONFIG_PATH)
            _cfg = merged
            return True
        except (OSError, TypeError, ValueError) as exc:
            log(f"save_config failed: {type(exc).__name__}")
            return False
        finally:
            if tmp and os.path.exists(tmp):
                try:
                    os.unlink(tmp)
                except OSError:
                    pass


def set_model(name: str) -> bool:
    """Switch the model for subsequent operations after persisting the choice."""
    global MODEL
    name = configured_id(name)
    with _config_lock:
        if name not in MODELS or not save_config({"model": name}):
            return False
        MODEL = name
        return True


def get_model() -> str:
    return slot_model(0) if PORTABLE_LIVE else MODEL


# Per-slot overrides use the global model when left empty.
# Storage capacity for per-answer settings. The number actually used per trigger is
# CANDIDATES (1..6); arrays are kept this long so raising the count does not lose the
# settings already made for the slots above it.
SLOT_COUNT = 6
SLOT_LABELS = [f"回答 {i + 1}" for i in range(SLOT_COUNT)]


def _use_compact_single_default():
    return _cfg.get("overlay_mode") == "compact" and _cfg.get("compact_single_default", False)


def set_candidate_count(n: int) -> bool:
    """Change how many answers a trigger produces, persist it, and apply immediately."""
    global CANDIDATES
    try:
        n = int(n)
    except Exception:
        return False
    n = max(1, min(SLOT_COUNT, n))
    with _config_lock:
        updates = {"candidates": n}
        if _use_compact_single_default():
            updates["compact_single_default"] = False
        if not save_config(updates):
            return False
        CANDIDATES = n
        return True


def same_model_mode() -> bool:
    """True when the fixed "two answers, one model, one terse one detailed" mode is on."""
    return bool(_cfg.get("same_model_mode", False)) and not _use_compact_single_default()


def set_same_model_mode(on: bool) -> bool:
    """Turn the fixed two-answer mode on or off.

    Turning it on pins the trigger to two answers; the model stays whatever the picker
    gives 回答 1, and the pair is always one 简要 plus one 详细.
    """
    global CANDIDATES
    with _config_lock:
        if not on:
            return save_config({"same_model_mode": False})
        updates = {"same_model_mode": True, "candidates": 2}
        if _use_compact_single_default():
            updates["compact_single_default"] = False
        if not save_config(updates):
            return False
        CANDIDATES = 2
        return True


def active_slots() -> int:
    """Resolve the initial compact default before the configured candidate count."""
    if _use_compact_single_default():
        return 1
    if same_model_mode():
        return 2
    return max(1, min(SLOT_COUNT, CANDIDATES))


def slot_models() -> list:
    """Per-slot model names, padded/trimmed to SLOT_COUNT. '' means use the global model."""
    raw = _cfg.get("slot_models")
    if not isinstance(raw, list):
        raw = []
    out = [configured_id(str(x).strip()) if x else "" for x in raw][:SLOT_COUNT]
    while len(out) < SLOT_COUNT:
        out.append("")
    return out


def slot_model(i: int) -> str:
    """Effective model for slot i (falls back to the global model)."""
    # The fixed mode requires both answers on one model, so the second mirrors the first
    # instead of adding another model picker the user would have to keep in sync.
    if i > 0 and same_model_mode():
        i = 0
    names = slot_models()
    if 0 <= i < len(names) and names[i]:
        return names[i]
    return MODEL


def set_slot_model(i: int, name: str) -> bool:
    value = configured_id((name or "").strip())
    if not (0 <= i < SLOT_COUNT) or (value and value not in MODELS):
        return False
    with _config_lock:
        names = slot_models()
        names[i] = value
        return save_config({"slot_models": names})


# ---------------- model profiles ----------------
# Two kinds of information, deliberately kept apart:
#   strength_*  — curated judgement, a reference not a measurement
#   stats       — measured on this machine against the real task
MODEL_PROFILES = {
    "gpt-6-luna":            {"tier": "快", "strength": "最快，但缓存吃不到", "note": "默认"},
    "deepseek-v4.1-flash":   {"tier": "中", "strength": "中文表达好，缓存命中 95%", "note": "省钱首选"},
    "glm-5.3-flash":         {"tier": "中", "strength": "轻量档里结构最完整", "note": "质量7/9"},
    "gemini-3.1-flash-lite": {"tier": "快", "strength": "单价最低，短改写够用", "note": ""},
    "gemini-3.5-flash-lite": {"tier": "快", "strength": "实测最快，输出风格不稳", "note": "只要速度选它"},
    "gemini-3.8-flash":      {"tier": "中", "strength": "结构与完整性平衡", "note": "2027 起涨价"},
}


def model_profile(name: str) -> dict:
    """Profile for a model in the kept list; anything else is reported as not kept."""
    p = MODEL_PROFILES.get(MODELS[name].model_id) if name in MODELS else None
    if p:
        return p
    return {"tier": "未保留", "strength": "不在保留清单内", "note": ""}


# ---------------- measured stats ----------------
STATS_PATH = os.environ.get("PROMPT_OPT_STATS", os.path.join(os.path.expanduser("~"), ".prompt-optimizer", "model_stats.json"))
_stats_cache = {"data": None}


def load_model_stats(*, refresh=False) -> dict:
    if not refresh and _stats_cache["data"] is not None:
        return _stats_cache["data"]
    try:
        with open(STATS_PATH, "r", encoding="utf-8") as f:
            stats = json.load(f) or {}
            for key in list(stats):
                migrated = configured_id(key)
                if migrated != key and isinstance(stats[key], dict):
                    stats.setdefault(migrated, {**stats[key], "model": migrated})
            _stats_cache["data"] = stats
    except Exception:
        _stats_cache["data"] = {}
    return _stats_cache["data"]


def save_model_stats(data: dict) -> None:
    _stats_cache["data"] = data
    try:
        os.makedirs(os.path.dirname(STATS_PATH), exist_ok=True)
        tmp = STATS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, STATS_PATH)
    except Exception as e:
        log(f"save_model_stats failed: {e}")


def benchmark_many(_names, _on_progress=None):
    """The legacy settings action has no scoped live benchmark authorization."""
    log("benchmark not run: use the offline Benchmark 2.0 runner")
    return None


def fetch_models(force=False, ttl=300.0, probe=False):
    """Return the local registry without probing or generating."""
    return list(MODELS)


# ---------------- prediction module (optional, opt-in) ----------------
_predictor = None


def ensure_predictor():
    """Load predict.py on demand and return a configured Predictor, or None.

    Loaded lazily so a missing or broken predict.py never stops the optimizer itself.
    """
    global _predictor
    if _predictor is not None:
        return _predictor
    try:
        import importlib.util as _ilu
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(here, "predict.py")
        if not os.path.exists(path):
            log("predict: predict.py not found")
            return None
        spec = _ilu.spec_from_file_location("po_predict", path)
        mod = _ilu.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _predictor = mod.Predictor(config=_cfg, call_model=lambda *args, **kwargs: _call_model(*args, task="predict", **kwargs), log=log)
        if _cfg.get("predict_enabled"):
            _predictor.open_session()
            log("predict: restored ON from config")
        return _predictor
    except Exception as e:
        log(f"predict: load failed {type(e).__name__}: {e}")
        return None


def predict_is_on() -> bool:
    """Prediction state for the UI: the live session flag, or the saved preference."""
    if _predictor is not None:
        return bool(_predictor.active)
    return bool(_cfg.get("predict_enabled", False))


# Mouse side button to trigger optimization: "xbutton1" (back), "xbutton2" (forward), or "off".
MOUSE_SIDE_BUTTON = os.environ.get("PROMPT_OPT_MOUSE_BUTTON", _cfg.get("mouse_side_button", "xbutton2")).lower()
# When True, the configured side button is swallowed so the browser will not navigate back/forward.
SWALLOW_SIDE_BUTTON = str(_cfg.get("swallow_side_button", True)).lower() not in ("0", "false", "no")
# Style profile: injected into the optimizer so rewrites keep the user's own voice.
STYLE_PROFILE_PATH = os.environ.get("PROMPT_OPT_STYLE", os.path.join(os.path.expanduser("~"), ".prompt-optimizer", "style_profile.md"))
style_preferences = StylePreferences(STYLE_PROFILE_PATH)
# Input-history sampling: recent drafts are stored locally for later style mining.
HISTORY_PATH = os.environ.get("PROMPT_OPT_HISTORY", os.path.join(os.path.expanduser("~"), ".prompt-optimizer", "history.jsonl"))
# The last dismissed result stays in memory (never on disk) so it can be reopened without a model call.
REOPEN_SECONDS = 600
HISTORY_ENABLED = os.environ.get("PROMPT_OPT_HISTORY_ENABLED", str(_cfg.get("history_enabled", True))).lower() not in ("0", "false", "no")
# An existing profile with an implicit count keeps its old three-slot default.
CANDIDATES = max(1, min(SLOT_COUNT, int(os.environ.get(
    "PROMPT_OPT_CANDIDATES", str(_cfg.get("candidates", _legacy_candidates_default))))))
# Below this length, treat the text as a seed to predict/expand from instead of skipping it.
SEED_MIN_CHARS = max(1, int(os.environ.get("PROMPT_OPT_SEED_MIN_CHARS", str(_cfg.get("seed_min_chars", 2)))))
# Show the interactive picker. When false, the first candidate is pasted straight away.
PICKER_ENABLED = str(_cfg.get("picker_enabled", True)).lower() not in ("0", "false", "no")
# Open the panel once at startup so the user can see it is alive.
SHOW_ON_START = str(_cfg.get("show_on_start", True)).lower() not in ("0", "false", "no")
# Edge-style in-box chip: a small pill that follows the focused text field.
def _boolean_setting(key, default=True):
    return str(_cfg.get(key, default)).lower() not in ("0", "false", "no")


CHIP_ENABLED = _boolean_setting("chip_enabled") and UIA_OK
CHIP_POLL_SEC = float(os.environ.get("PROMPT_OPT_CHIP_POLL", str(_cfg.get("chip_poll_sec", 0.45))))
# Show the pill only while the pointer hovers the field (Edge-style), not permanently.
CHIP_HOVER_ONLY = str(_cfg.get("chip_hover_only", True)).lower() not in ("0", "false", "no")
# Hover-intent timings: dwell before showing, grace before hiding.
CHIP_DWELL_SEC = float(os.environ.get("PROMPT_OPT_CHIP_DWELL", str(_cfg.get("chip_dwell_sec", 0.28))))
CHIP_LEAVE_GRACE = float(os.environ.get("PROMPT_OPT_CHIP_GRACE", str(_cfg.get("chip_leave_grace", 0.55))))
CHIP_ALPHA = float(os.environ.get("PROMPT_OPT_CHIP_ALPHA", str(_cfg.get("chip_alpha", 0.98))))
# Stillness gate: the pointer must stay within this many px during the dwell window.
CHIP_MOVE_TOLERANCE = int(os.environ.get("PROMPT_OPT_CHIP_MOVE_TOL", str(_cfg.get("chip_move_tolerance", 6))))
# After hiding, ignore the same spot for this long so it does not re-fire immediately.
CHIP_REARM_SEC = float(os.environ.get("PROMPT_OPT_CHIP_REARM", str(_cfg.get("chip_rearm_sec", 1.6))))
# ...unless the pointer moved at least this far (Manhattan px) from where it hid.
CHIP_REARM_DISTANCE = int(os.environ.get("PROMPT_OPT_CHIP_REARM_DIST", str(_cfg.get("chip_rearm_distance", 120))))
# Reject controls larger than this: a real composer is never this big.
CHIP_FIELD_MAX_W = int(os.environ.get("PROMPT_OPT_CHIP_MAX_W", str(_cfg.get("chip_field_max_w", 1800))))
CHIP_FIELD_MAX_H = int(os.environ.get("PROMPT_OPT_CHIP_MAX_H", str(_cfg.get("chip_field_max_h", 700))))
# Self-drawn apps (Qt shells like WeChat) expose no edit control; fall back to the
# bottom strip of their window. Matched against the window class name, lowercased.
QT_FALLBACK_CLASSES = [c.lower() for c in _cfg.get("qt_fallback_classes", ["qt5", "mmuirendersubwindow"])]
# Preserve explicit exclusions. The verified editor gate also supports Edge.
CHIP_EXCLUDE = [p.lower() for p in _cfg.get("chip_exclude", ["msedgewebview2.exe"])]
# Preserve configured geometry. The larger default gives the action room for a label.
CHIP_W = max(108, int(_cfg.get("chip_width", CAPSULE_SIZE[0])))
CHIP_H = max(28, int(_cfg.get("chip_height", CAPSULE_SIZE[1])))
MAX_CHARS = int(os.environ.get("PROMPT_OPT_MAX_CHARS", "12000"))
TIMEOUT_SEC = int(os.environ.get("PROMPT_OPT_TIMEOUT", "45"))
LOG_PATH = os.environ.get("PROMPT_OPT_LOG", os.path.join(os.path.expanduser("~"), ".prompt-optimizer", "runs.log"))

# Hotkey: Ctrl + Shift + Alt + P
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_P = 0x50
VK_O = 0x4F
VK_I = 0x49
HOTKEY_ID = 1
HOTKEY_ID_SETTINGS = 2
HOTKEY_ID_PREDICT = 3
MODS = MOD_CONTROL | MOD_SHIFT | MOD_ALT | MOD_NOREPEAT

# Win32 constants
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_RESTORE_SETTINGS = 0x8000 + 82
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002
HC_ACTION = 0
WH_MOUSE_LL = 14
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_C = 0x43
VK_V = 0x56
VK_DELETE = 0x2E

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = wintypes.SHORT
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.LONG
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_size_t]
user32.keybd_event.restype = None
user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.OpenClipboard.restype = wintypes.BOOL
user32.CloseClipboard.argtypes = []
user32.CloseClipboard.restype = wintypes.BOOL
user32.EmptyClipboard.argtypes = []
user32.EmptyClipboard.restype = wintypes.BOOL
user32.GetClipboardData.argtypes = [wintypes.UINT]
user32.GetClipboardData.restype = wintypes.HANDLE
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE

kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = wintypes.LPVOID
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalUnlock.restype = wintypes.BOOL

# ---- low-level mouse hook plumbing ----
class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]

HOOKPROC = ctypes.WINFUNCTYPE(wintypes.LPARAM, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = wintypes.HHOOK
user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = wintypes.LPARAM
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.SetWindowLongW.restype = ctypes.c_long
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND
WINEVENTPROC = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
                                 wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
user32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC,
                                  wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
user32.SetWinEventHook.restype = wintypes.HANDLE
user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
user32.UnhookWinEvent.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.IsChild.argtypes = [wintypes.HWND, wintypes.HWND]
user32.IsChild.restype = wintypes.BOOL
user32.SetFocus.argtypes = [wintypes.HWND]
user32.SetFocus.restype = wintypes.HWND
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
user32.SetWindowRgn.restype = ctypes.c_int
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
_mouse_hook = wintypes.HHOOK()
_last_side_fire = 0.0

# ---------------- clipboard helpers ----------------
def get_clipboard_text() -> str:
    for attempt in range(8):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("OpenClipboard failed for read")
    try:
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(h)
    finally:
        user32.CloseClipboard()

def set_clipboard_text(text: str) -> None:
    for attempt in range(8):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        raise RuntimeError("OpenClipboard failed for write")
    try:
        user32.EmptyClipboard()
        data = text.encode("utf-16-le") + b"\x00\x00"
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            raise RuntimeError("GlobalAlloc failed")
        ptr = kernel32.GlobalLock(h)
        if not ptr:
            raise RuntimeError("GlobalLock failed")
        ctypes.memmove(ptr, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            raise RuntimeError("SetClipboardData failed")
    finally:
        user32.CloseClipboard()

# ---------------- keyboard helpers ----------------
def tap_ctrl(cvk):
    user32.keybd_event(VK_CONTROL, 0, 0, 0)
    user32.keybd_event(cvk, 0, 0, 0)
    user32.keybd_event(cvk, 0, KEYEVENTF_KEYUP, 0)
    user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def _shortcut_modifiers_held():
    return any(user32.GetAsyncKeyState(key) & 0x8000 for key in (VK_CONTROL, VK_SHIFT, VK_MENU, 0x5B, 0x5C))


# On Windows, independent append handles can race between seek and flush.
_LOG_WRITE_LOCK = threading.Lock()


def log(msg: str) -> None:
    try:
        os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
        with _LOG_WRITE_LOCK, open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().isoformat(timespec='seconds')}] {msg}\n")
    except Exception:
        pass


def show_toast(message: str, level: str = "info") -> None:
    """Non-blocking auto-dismiss toast; posted to the GUI thread's queue."""
    _ui_post(("toast", message, level))

# ---------------- GUI thread (single Tk root, queue driven) ----------------
UI_LANGUAGE = resolve_language(_cfg.get("language"))
UI = palette(_cfg.get("theme"), UI_LANGUAGE)


def tr(key, **values):
    return translate(UI_LANGUAGE, key, **values)


def _detail(level):
    return tr(DETAIL_KEYS.get(level, "inherit"))


POPOVER_W = 380              # legacy default, kept for callers that read it directly
POPOVER_MAX_H = 640

# Where the user last dragged the popover to. None means "place it near the cursor".
# Stored in config as popover_pos: [x, y] so the position survives a restart.
_popover_pos = {"loaded": False, "pos": None}


def load_popover_pos():
    """Read the remembered popover position once, then cache it."""
    if not _popover_pos["loaded"]:
        raw = _cfg.get("popover_pos")
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            try:
                _popover_pos["pos"] = (int(raw[0]), int(raw[1]))
            except Exception:
                _popover_pos["pos"] = None
        _popover_pos["loaded"] = True
    return _popover_pos["pos"]


def set_popover_pos(pos):
    """Remember (or clear) the user's chosen position and persist it."""
    _popover_pos["pos"] = tuple(pos) if pos else None
    _popover_pos["loaded"] = True
    save_config({"popover_pos": list(pos) if pos else None})


# ---- manual resize ---------------------------------------------------------
# The four corner grips let the user set width and height independently. A manual
# size wins over the content-derived sizing in _fit_popover until it is cleared.
RESIZE_MIN_W = 300           # narrower than this and the cards cannot wrap sensibly
RESIZE_MIN_H = 190           # header + one readable line + footer
RESIZE_GRIP = 12             # hit area of each corner, in px
_popover_size = {"loaded": False, "size": None}


def load_popover_size():
    """Read the remembered popover size once, then cache it."""
    if not _popover_size["loaded"]:
        raw = _cfg.get("popover_size")
        if isinstance(raw, (list, tuple)) and len(raw) == 2:
            try:
                _popover_size["size"] = (int(raw[0]), int(raw[1]))
            except Exception:
                _popover_size["size"] = None
        _popover_size["loaded"] = True
    return _popover_size["size"]


def set_popover_size(size):
    """Remember (or clear) the user's chosen size and persist it."""
    _popover_size["size"] = tuple(size) if size else None
    _popover_size["loaded"] = True
    save_config({"popover_size": list(size) if size else None})


def _clamp_size(w, h, sw, sh):
    """Keep a size usable and inside the screen."""
    w = max(RESIZE_MIN_W, min(int(w), max(RESIZE_MIN_W, sw - 16)))
    h = max(RESIZE_MIN_H, min(int(h), max(RESIZE_MIN_H, sh - 16)))
    return w, h


def _reset_popover_size(win):
    """Drop the manual size so the popover goes back to sizing itself from content."""
    set_popover_size(None)
    _picker_state["user_size"] = None
    _place_popover(win, _picker_state.get("anchor"))
    show_toast(tr("size_reset"), "ok")


def _wrap_label(label, width):
    width = max(24, int(width))
    if int(label.cget("wraplength")) != width:
        label.configure(wraplength=width)


def _reflow_width(w):
    """Re-wrap the cards for a new width.

    Card labels get their wraplength when the popover is built, from the count-derived
    width. Resizing the window afterwards would otherwise leave them wrapping at the old
    width, so text wider than the frame got clipped.
    """
    try:
        canvas = _picker_state.get("canvas")
        inner_win = _picker_state.get("inner_win")
        if canvas and inner_win:
            canvas.itemconfigure(inner_win, width=max(140, int(w) - 37))
        wrap = max(32, int(w) - 90)
        draft_label = _picker_state.get("draft_label")
        if draft_label is not None:
            _wrap_label(draft_label, min(wrap, draft_label.winfo_width()) if draft_label.winfo_width() > 1 else wrap)
        for card in _picker_state.get("cards") or []:
            try:
                _wrap_label(card["body"], min(wrap, card["body"].winfo_width()) if card["body"].winfo_width() > 1 else wrap)
            except Exception:
                pass
        _picker_state["reflow_w"] = int(w)
    except Exception as e:
        log(f"reflow error: {e}")


def _make_draggable(win, handles, *, persist=True):
    """Let the given widgets drag the window; persist the drop position."""
    st = {"dx": 0, "dy": 0, "dragging": False, "moved": False}

    def press(ev):
        st["dx"] = ev.x_root - win.winfo_x()
        st["dy"] = ev.y_root - win.winfo_y()
        st["dragging"] = True
        st["moved"] = False

    def motion(ev):
        if not st["dragging"]:
            return
        st["moved"] = True
        win.geometry(f"+{ev.x_root - st['dx']}+{ev.y_root - st['dy']}")

    def release(ev):
        if persist and st["dragging"] and st["moved"]:
            x, y = win.winfo_x(), win.winfo_y()
            area = _work_area(win, (ev.x_root, ev.y_root))
            _picker_state["area"] = area
            x, y = _clamp_position(area, win.winfo_width(), win.winfo_height(), x, y)
            win.geometry(f"+{x}+{y}")
            _picker_state["user_pos"] = (x, y)
            set_popover_pos((x, y))
            log(f"popover moved -> ({x},{y})")
        st["dragging"] = False

    for w in handles:
        try:
            w.configure(cursor="fleur")
            w.bind("<Button-1>", press, add="+")
            w.bind("<B1-Motion>", motion, add="+")
            w.bind("<ButtonRelease-1>", release, add="+")
        except Exception:
            pass


def _make_resizable(win, container):
    """Add four corner grips that resize the window freely (width and height apart).

    The grips are separate widgets placed over the container's corners, so the header's
    drag-to-move binding is untouched: a press that lands on a corner resizes, a press
    anywhere else on the header still moves.
    """
    st = {"corner": None, "px": 0, "py": 0,
          "x": 0, "y": 0, "w": 0, "h": 0}

    def press(ev, corner):
        st.update(corner=corner, px=ev.x_root, py=ev.y_root,
                  x=win.winfo_x(), y=win.winfo_y(),
                  w=win.winfo_width(), h=win.winfo_height(),
                  area=_picker_state["area"])
        return "break"

    def motion(ev):
        if not st["corner"]:
            return "break"
        dx = ev.x_root - st["px"]
        dy = ev.y_root - st["py"]
        x, y, w, h = st["x"], st["y"], st["w"], st["h"]

        # West/north edges move the origin as well as the size; east/south only resize.
        if "w" in st["corner"]:
            nw = max(RESIZE_MIN_W, w - dx)
            x = x + (w - nw)
        else:
            nw = max(RESIZE_MIN_W, w + dx)
        if "n" in st["corner"]:
            nh = max(RESIZE_MIN_H, h - dy)
            y = y + (h - nh)
        else:
            nh = max(RESIZE_MIN_H, h + dy)

        left, top, right, bottom = st["area"]
        nw, nh = _clamp_size(nw, nh, right-left, bottom-top)
        x, y = _clamp_position(st["area"], nw, nh, x, y)
        win.geometry(f"{nw}x{nh}+{x}+{y}")
        # Re-wrap only when the width moved enough to matter, so dragging stays smooth.
        if abs(nw - _picker_state.get("reflow_w", 0)) >= 8:
            _reflow_width(nw)
        return "break"

    def release(ev):
        if st["corner"]:
            w, h = win.winfo_width(), win.winfo_height()
            _reflow_width(w)
            _picker_state["user_size"] = (w, h)
            set_popover_size((w, h))
            log(f"popover resized -> {w}x{h}")
        st["corner"] = None
        return "break"

    # nw / ne / sw / se. The cursor names are the real Windows ones.
    specs = (
        ("nw", "nw", 0.0, 0.0, "size_nw_se"),
        ("ne", "ne", 1.0, 0.0, "size_ne_sw"),
        ("sw", "sw", 0.0, 1.0, "size_nw_se"),
        ("se", "se", 1.0, 1.0, "size_ne_sw"),
    )
    handles = []
    for corner, anchor, rx, ry, cursor in specs:
        grip = tk.Frame(container, bg=UI["surface"], width=RESIZE_GRIP, height=RESIZE_GRIP)
        try:
            grip.configure(cursor=cursor)
        except tk.TclError:
            grip.configure(cursor="sizing")
        grip.place(relx=rx, rely=ry, anchor=anchor,
                   width=RESIZE_GRIP, height=RESIZE_GRIP)
        grip.bind("<Button-1>", lambda e, c=corner: press(e, c), add="+")
        grip.bind("<B1-Motion>", motion, add="+")
        grip.bind("<ButtonRelease-1>", release, add="+")
        # Double-click mirrors the header's reset: forget the manual size and go back to
        # sizing from content.
        grip.bind("<Double-Button-1>", lambda e: _reset_popover_size(win), add="+")
        # A faint L-shaped bracket so the grip is visible without adding chrome.
        inset = 3
        arm = 7
        horizontal = tk.Frame(grip, bg=UI["border"], height=1, width=arm)
        vertical = tk.Frame(grip, bg=UI["border"], width=1, height=arm)
        if "n" in corner:
            horizontal.place(x=inset, y=inset)
        else:
            horizontal.place(x=inset, rely=1.0, y=-inset - 1)
        if "w" in corner:
            vertical.place(x=inset, y=inset)
        else:
            vertical.place(relx=1.0, x=-inset - 1, y=inset)
        handles.append(grip)
        grip.lift()

    return handles


def popover_metrics(n=None):
    """Width and height ceiling for the answer popover, scaled to the answer count.

    One card in a 380x520 box looked empty; six cards in the same box meant each got
    ~60px and the rest scrolled. Width grows for larger counts so each card wraps less,
    and the height ceiling rises with the count instead of staying fixed.
    """
    n = n or active_slots()
    if n <= 2:
        return 360, 560        # narrow; height still follows content, capped here
    if n <= 4:
        return 440, 720
    return 532, 960            # wide + tall so six cards need much less scrolling
_ui_queue: "queue.Queue[tuple]" = queue.Queue()
_ui_root = None
_ui_ready = threading.Event()
_picker_state = {"win": None, "anchor": None, "cards": []}


_ui_sink = None


def _ui_post(item: tuple) -> None:
    sink = _ui_sink
    if sink is None:
        _ui_queue.put(item)
    else:
        sink(item)


def _palette(level: str):
    """Edge-like neutral surfaces; accent used sparingly."""
    return {
        "ok":   (UI["surface2"], UI["success"]),
        "info": (UI["surface2"], UI["text"]),
        "warn": (UI["surface2"], UI["warning"]),
        "err":  (UI["surface2"], UI["error"]),
    }.get(level, (UI["surface2"], UI["text"]))


def _ui_loop() -> None:
    """Owns the Tk root for the whole process; all windows are Toplevels of it."""
    global _ui_root
    root = tk.Tk()
    root.withdraw()
    # The helper must never take focus away from the user's editor.
    root.after(50, lambda: _make_noactivate(root))
    _ui_root = root
    _ui_ready.set()

    def pump():
        try:
            while True:
                item = _ui_queue.get_nowait()
                _dispatch_ui(root, item)
        except queue.Empty:
            pass
        except Exception as e:
            log(f"ui pump error: {e}")
        try:
            root.after(60, pump)
        except Exception:
            pass

    root.after(40, pump)
    root.mainloop()


def _dispatch_ui(root, item):
    kind = item[0]
    if kind == "toast":
        _render_toast(root, item[1], item[2])
    elif kind == "picker":
        _picker_state["anchor"] = item[2]
        _skeleton(root, item[1], item[2], request=item[3])
        _picker_state["target"] = item[4] if len(item) > 4 else None
        _picker_state["validate_editor"] = item[5] if len(item) > 5 else None
    elif kind == "picker_applied":
        if _picker_state.get("applying") is item[1]:
            _picker_state.update(applying=None, target=None, validate_editor=None)
            if item[2]:
                _close_picker()
    elif kind == "progress":
        _render_progress(root, item[1])
    elif kind == "picker_update":
        if _picker_state.get("request") is item[1]:
            _update_picker(item[2], item[3], state=item[4])
    elif kind == "chip_busy":
        busy = _chip["busy"]
        (busy.add if item[2] else busy.discard)(item[1])
        chip = _chip.get("canvas")
        if chip and chip.optimizing != bool(busy):
            chip.optimizing = bool(busy)
            chip.paint()
    elif kind == "chip_track":
        _on_chip_track(root, item[1])
    elif kind == "settings":
        _render_settings(root)
    elif kind == "settings_bench_done":
        _on_bench_done(item[1])
    elif kind == "prediction":
        _render_prediction(item[1])
    elif kind == "close_picker":
        _close_picker()


def _render_toast(root, message: str, level: str) -> None:
    try:
        bg, fg = _palette(level)
        win = tk.Toplevel(root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        frame = tk.Frame(win, bg=bg, highlightthickness=1,
                         highlightbackground=UI["border"])
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=message, bg=bg, fg=fg,
                 font=(UI["font"], 9), padx=14, pady=8,
                 justify="left", anchor="w").pack()
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = win.winfo_width(), win.winfo_height()
        win.geometry(f"+{sw-ww-32}+{sh-wh-72}")
        _make_noactivate(win)
        win.after(2200, win.destroy)
    except Exception:
        pass


def _close_picker() -> None:
    win = _picker_state.get("win")
    if win is not None:
        pending = _picker_state.pop("resize_job", None)
        if pending is not None:
            win.after_cancel(pending)
        win.destroy()
        _picker_state["win"] = None
        _picker_state.update(request=None, target=None, validate_editor=None, applying=None)


def _cursor_pos():
    """Current mouse position, used to anchor the popover next to the text."""
    try:
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y
    except Exception:
        return None


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD)]


def _work_area(win, point):
    """Use the cursor or saved position's monitor, including negative origins."""
    if sys.platform == "win32":
        try:
            monitor_from_point = user32.MonitorFromPoint
            monitor_from_point.argtypes = [wintypes.POINT, wintypes.DWORD]
            monitor_from_point.restype = wintypes.HANDLE
            get_monitor_info = user32.GetMonitorInfoW
            get_monitor_info.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MonitorInfo)]
            get_monitor_info.restype = wintypes.BOOL
            monitor = monitor_from_point(wintypes.POINT(*point), 2)
            info = _MonitorInfo(size=ctypes.sizeof(_MonitorInfo))
            if monitor and get_monitor_info(monitor, ctypes.byref(info)):
                work = info.work
                if work.right > work.left and work.bottom > work.top:
                    return work.left, work.top, work.right, work.bottom
        except (AttributeError, OSError):
            pass
    return 0, 0, win.winfo_screenwidth(), win.winfo_screenheight()


def _clamp_position(area, width, height, x, y):
    left, top, right, bottom = area
    return (max(left+8, min(x, right-width-8)), max(top+8, min(y, bottom-height-8)))


def _skeleton(root, draft: str, anchor=None, *, request=None):
    """Build the non-activating picker. Only its scroll body contains long text."""
    _close_picker()
    count = active_slots()
    language = UI_LANGUAGE

    def local(key, **values):
        return translate(language, key, **values)

    pw, ph = popover_metrics(count)
    win = tk.Toplevel(root)
    win.withdraw()
    win.overrideredirect(True)
    win.configure(bg=UI["surface"])
    win.attributes("-topmost", True)
    area = _work_area(win, load_popover_pos() or anchor or (0, 0))
    _picker_state.update(win=win, request=request, cards=[], draft=draft, anchor=anchor, area=area,
                         target=None, validate_editor=None, applying=None,
                         pw=min(px(win, pw), area[2]-area[0]-16),
                         ph=min(px(win, ph), area[3]-area[1]-16),
                         chrome=None, user_size=None, user_pos=None, reflow_w=None,
                         text=local, theme=UI.copy())

    outer = tk.Frame(win, bg=UI["surface"], highlightthickness=1,
                     highlightbackground=UI["border"])
    outer.pack(fill="both", expand=True)
    head, handles = heading(outer, UI, DISPLAY)
    head.pack(fill="x", padx=SPACE["md"], pady=(SPACE["md"], SPACE["sm"]))
    button(head, UI, "", _close_picker, compact=True, icon="close").pack(side="right")
    toolbar_rule(outer, UI).pack(fill="x", padx=SPACE["md"], pady=(0, SPACE["sm"]))
    _make_draggable(win, handles)

    def reset_position(_event):
        set_popover_pos(None)
        _picker_state["user_pos"] = None
        _picker_state["area"] = _work_area(win, anchor or (0, 0))
        _place_popover(win, anchor)
        show_toast(local("position_reset"), "ok")

    for handle in handles:
        handle.bind("<Double-Button-1>", reset_position, add="+")

    foot = tk.Label(outer, text=local("keyboard", keys="1" if count == 1 else f"1–{count}"),
                    bg=UI["surface"], fg=UI["muted"], font=(UI["font"], 9), anchor="w")
    foot.pack(side="bottom", fill="x", padx=SPACE["lg"], pady=SPACE["sm"])
    pane = ScrollPane(outer, UI, height=60)
    pane.pack(fill="both", expand=True, padx=SPACE["sm"])
    pane.canvas.configure(width=_picker_state["pw"]-34)
    pane.canvas.itemconfigure(pane.item, width=_picker_state["pw"]-37)
    _picker_state.update(canvas=pane.canvas, inner=pane.body, wrap=pane, inner_win=pane.item)

    draft_card = card(pane.body, UI, padx=SPACE["xs"], pady=(0, SPACE["md"]))
    tk.Label(draft_card, text=local("original"), bg=UI["surface2"], fg=UI["accent"],
             font=(UI["font"], 9, "bold")).pack(anchor="w", padx=SPACE["md"], pady=(8, 2))
    excerpt = draft[:148].rstrip() + "…" if len(draft) > 148 else draft
    draft_label = tk.Label(draft_card, text=excerpt, bg=UI["surface2"], fg=UI["muted"],
                           justify="left", anchor="w", font=(UI["font"], 9),
                           wraplength=_picker_state["pw"]-70)
    draft_label.pack(fill="x", padx=SPACE["md"], pady=(0, SPACE["sm"]))
    draft_label.bind("<Configure>", lambda event: _wrap_label(draft_label, event.width))
    _picker_state["draft_label"] = draft_label
    if excerpt != draft:
        def toggle_draft():
            expanded = draft_label.cget("text") == draft
            draft_label.configure(text=excerpt if expanded else draft)
            expand.configure(text=local("expand" if expanded else "collapse"))
            _resize_popover()
        expand = button(draft_card, UI, local("expand"), toggle_draft, compact=True)
        expand.pack(anchor="w", padx=SPACE["sm"], pady=(0, SPACE["xs"]))

    tk.Label(pane.body, text=local("candidates", count=count), bg=UI["surface"], fg=UI["text"],
             font=(UI["font"], 10, "bold")).pack(anchor="w", padx=SPACE["xs"], pady=(0, SPACE["sm"]))
    for i in range(count):
        block = card(pane.body, UI, padx=SPACE["xs"])
        bar = tk.Frame(block, bg=UI["surface2"])
        bar.pack(fill="x", padx=SPACE["md"], pady=(SPACE["sm"], 0))
        bar.columnconfigure(0, weight=1)
        title = tk.Label(bar, text=f"{i+1:02d}  {local(ANGLE_KEYS[i])}", bg=UI["surface2"],
                         fg=UI["text"], font=(UI["font"], 10, "bold"), anchor="w", justify="left")
        title.grid(row=0, column=0, sticky="ew", padx=(0, SPACE["xs"]))
        state = tk.Label(bar, text=local("loading"), **status_style(UI, "loading"),
                         padx=px(win, 6), pady=px(win, 2), font=(UI["font"], 8))
        state.grid(row=0, column=1, sticky="ne")
        title.bind("<Configure>", lambda event, label=title: _wrap_label(label, event.width))
        model = slot_model(i)
        model_label = tk.Label(block, text=f"{model}  ·  {local(DETAIL_KEYS[slot_verbosity(i)])}",
                               bg=UI["surface2"], fg=UI["accent"], font=(UI["font"], 8),
                               anchor="w", justify="left")
        model_label.pack(fill="x", padx=SPACE["md"])
        model_label.bind("<Configure>", lambda e, label=model_label: _wrap_label(label, e.width))
        body = tk.Label(block, text="", bg=UI["surface2"], fg=UI["text"],
                        font=(UI["font"], 10), anchor="nw", justify="left",
                        wraplength=_picker_state["pw"]-70)
        body.pack(fill="x", padx=SPACE["md"], pady=(SPACE["xs"], SPACE["sm"]))
        body.bind("<Configure>", lambda event, label=body: _wrap_label(label, event.width))
        actions = tk.Frame(block, bg=UI["surface2"])
        actions.pack(fill="x", padx=SPACE["sm"], pady=(0, SPACE["sm"]))
        copy = button(actions, UI, local("copy"), lambda i=i: _copy_index(i), compact=True)
        replace = button(actions, UI, local("replace"), lambda i=i: _choose_index(i),
                         primary=True, compact=True)
        for action in (replace, copy):
            action.configure(state="disabled")
            action.pack(side="right", padx=(SPACE["xs"], 0))
        _picker_state["cards"].append(dict(body=body, state=state, copy=copy, replace=replace,
                                           filled=False, block=block))

    _picker_state["grips"] = _make_resizable(win, outer)

    def on_key(event):
        if event.keysym == "Escape":
            _close_picker()
            return "break"
        if event.char and event.char in "123456":
            _choose_index(int(event.char) - 1)
            return "break"

    win.bind("<Key>", on_key)
    _reflow_width(_picker_state["pw"])
    _place_popover(win, anchor)
    _protect_focus(win)
    win.deiconify()
    win.lift()


def _fit_popover(win=None):
    """Size the popover to its real content, bounded by the count-derived ceiling.

    The canvas used to request ~460px on its own, which forced every popover to the
    height ceiling regardless of how many cards there were. Setting the canvas height
    explicitly is what lets one card shrink and six cards grow.
    """
    win = win or _picker_state.get("win")
    canvas = _picker_state.get("canvas")
    inner = _picker_state.get("inner")
    if not win or not canvas or not inner:
        return None
    try:
        pw = _picker_state.get("pw", POPOVER_W)
        ph = _picker_state.get("ph", POPOVER_MAX_H)
        win.update_idletasks()
        content = max(int(inner.winfo_reqheight()), 1)
        chrome = _picker_state.get("chrome")
        if chrome is None:
            chrome = max(64, int(win.winfo_reqheight()) - int(canvas.winfo_reqheight()))
            _picker_state["chrome"] = chrome

        # Once the user has resized the frame, their size wins over the content-derived
        # one. The canvas still takes whatever vertical room is left, so the cards stay
        # scrollable instead of being clipped.
        manual = _picker_state.get("user_size") or load_popover_size()
        if manual:
            left, top, right, bottom = _picker_state["area"]
            w, h = _clamp_size(manual[0], manual[1], right-left, bottom-top)
            canvas.configure(height=max(44, h - chrome))
            # Cards were wrapped for the count-derived width; match them to this one.
            if int(w) != _picker_state.get("reflow_w"):
                _reflow_width(w)
            _picker_state["win_size"] = (w, h)
            return w, h

        avail = max(60, ph - chrome)
        ch = max(44, min(content, avail))
        canvas.configure(height=ch)
        h = chrome + ch
        _picker_state["win_size"] = (pw, h)
        return pw, h
    except Exception as e:
        log(f"fit popover error: {e}")
        return None


def _place_popover(win, anchor=None):
    """Place at the user's chosen spot if there is one, otherwise near the cursor."""
    try:
        size = _fit_popover(win) or (POPOVER_W, POPOVER_MAX_H)
        w, h = size
        win.update_idletasks()
        area = _picker_state["area"]
        left, top, right, bottom = area
        saved = _picker_state.get("user_pos") or load_popover_pos()
        if saved:
            x, y = saved
        else:
            ax, ay = anchor or ((left + right) // 2, top + (bottom - top) // 3)
            x, y = ax + 18, ay + 12
            if x + w > right - 12:
                x = ax - w - 18
            if y + h > bottom - 12:
                y = ay - h - 12
        x, y = _clamp_position(area, w, h, x, y)
        win.geometry(f"{w}x{h}+{x}+{y}")
    except Exception as e:
        log(f"place popover error: {e}")


def _resize_popover():
    """Coalesce streamed changes after Tk applies the initial placement."""
    win = _picker_state.get("win")
    if not win or _picker_state.get("resize_job") is not None:
        return

    def fit():
        try:
            size = _fit_popover(win)
            if size is None:
                return
            w, h = size
            x, y = _clamp_position(_picker_state["area"], w, h, win.winfo_x(), win.winfo_y())
            win.geometry(f"{w}x{h}+{x}+{y}")
        finally:
            _picker_state["resize_job"] = None

    _picker_state["resize_job"] = win.after_idle(fit)


def _update_picker(index: int, text: str, *, state="success") -> None:
    """Render one slot without affecting the remaining streams."""
    cards = _picker_state.get("cards") or []
    if not _picker_state.get("win") or not 0 <= index < len(cards):
        return
    card = cards[index]
    enabled = bool(text) and state in ("success", "cached")
    card["filled"] = enabled
    local = _picker_state["text"]
    theme = _picker_state["theme"]
    card["state"].configure(text=local(state), **status_style(theme, state))
    if state in ("error", "timeout"):
        text = local("candidate_" + state)
    card["body"].configure(text=text, fg=theme["text"] if enabled else theme["muted"])
    for action in (card["copy"], card["replace"]):
        action.configure(state="normal" if enabled else "disabled")
    _resize_popover()


def _choose_index(index: int) -> None:
    cards = _picker_state.get("cards") or []
    if not 0 <= index < len(cards) or not cards[index]["filled"]:
        return
    text = cards[index]["body"].cget("text")
    draft = _picker_state.get("draft", "")
    target = _picker_state.get("target")
    if _picker_state.get("applying"):
        return
    if not target:
        _report_outcome("copy_only", "", copied=False)
        return
    gate = _picker_state.get("validate_editor")
    token = _picker_state["applying"] = object()

    def current():
        return _picker_state.get("applying") is token and (gate is None or gate())

    def apply():
        sent = _apply_choice(draft, text, target, validate_editor=current, selection_guard=gate)
        _ui_post(("picker_applied", token, sent))

    threading.Thread(target=apply, daemon=True).start()


def _copy_index(index: int) -> None:
    cards = _picker_state.get("cards") or []
    if not 0 <= index < len(cards) or not cards[index]["filled"]:
        return
    card = cards[index]
    try:
        set_clipboard_text(card["body"].cget("text"))
        card["state"].configure(text=_picker_state["text"]("copied"), **status_style(_picker_state["theme"], "copied"))
    except Exception as e:
        log(f"copy error: {e}")
        show_toast(tr("clipboard_error"), "err")


# ---------------- settings panel ----------------
_settings = {"win": None, "page": "generation", "target": "global", "bench_running": False}


def _open_settings():
    _ui_post(("settings",))


def _close_settings() -> None:
    win = _settings.get("win")
    if win is not None:
        win.destroy()
    _settings["win"] = None
    _settings["refresh_benchmark"] = None


def _model_metric(stats):
    if not stats:
        return tr("unmeasured")
    if not stats.get("ok"):
        return tr("benchmark_failed")
    return f"{stats.get('total_sec', '?')} s  ·  {tr('quality', score=stats.get('quality_score', 0))}"


def _preference(updates):
    ok = save_config(updates)
    if not ok:
        show_toast(tr("save_error"), "warn")
    return ok


def get_overlay_mode():
    return "adjust" if _cfg.get("overlay_mode") == "adjust" else "compact"


def set_overlay_mode(mode):
    if mode not in ("compact", "adjust"):
        return False
    with _config_lock:
        previous = _cfg.get("overlay_mode")
        if previous == mode:
            return True
        updates = {"overlay_mode": mode}
        if "compact_single_default" not in _cfg and "compact" in (previous, mode):
            # A saved compact mode predating this preference has an established count.
            updates["compact_single_default"] = previous != "compact"
        return _preference(updates)


def set_first_run_preferences(scene, mode):
    """Commit the two explicit choices together, leaving established profiles alone."""
    if scene not in SCENARIOS or mode not in ("compact", "adjust"):
        return False
    with _config_lock:
        updates = {"scenario": scene, "overlay_mode": mode}
        if mode == "compact":
            if "candidates" not in _cfg:
                updates["candidates"] = CANDIDATES
            updates["compact_single_default"] = True
        return save_config(updates)


def diversify_slots():
    """Spread duplicates using eligible routes, preserving any unfilled slots."""
    n = active_slots()
    if n < 2 or same_model_mode():
        return
    overrides = {"opencode": ("PROMPT_OPT_GATEWAY", "gateway"),
                 "gemini": ("PROMPT_OPT_GEMINI_URL", "gemini_gateway")}
    statuses = {}

    def usable(identity):
        model = MODELS.get(identity)
        if model is None or model.provider not in ADAPTERS:
            return False
        try:
            for mode in ("quick", "deep"):
                admitted(identity, mode)
        except ModelError:
            return False
        provider = model.provider
        if provider not in statuses:
            try:
                statuses[provider] = credentials.status(provider)
            except (ModelError, OSError):
                statuses[provider] = None
        if statuses[provider] == "managed":
            return True
        if statuses[provider] != "legacy" or PORTABLE_LIVE:
            return False
        if provider in overrides:
            variable, setting = overrides[provider]
            default = ADAPTERS[provider].endpoint
            if os.environ.get(variable, _cfg.get(setting) or default) != default:
                return False
        return True

    demo = os.environ.get("PROMPT_OPT_OFFLINE_DEMO") == "1"
    pool = [] if demo else [m for m in dict.fromkeys(fetch_models()) if usable(m)]
    with _config_lock:
        raw_models, raw_levels = slot_models(), slot_verbosity_levels()
        models, levels = list(raw_models), list(raw_levels)
        current = [slot_model(i) for i in range(n)]
        used, kept = set(), set()
        for i, name in enumerate(raw_models[:n]):
            # A distinct route in an older profile can reference a provider no longer configured.
            if name and name in pool and name not in used:
                used.add(name)
                kept.add(i)
        for i, name in enumerate(raw_models[:n]):
            if not name and i not in kept and current[i] in pool and current[i] not in used:
                used.add(current[i])
                kept.add(i)
        available = [name for name in pool if name not in used]
        shortage = False
        invalid, duplicates = [], []
        for i, name in enumerate(raw_models[:n]):
            if i in kept:
                continue
            if current[i] not in pool:
                if available:
                    models[i] = available.pop(0)
                else:
                    shortage = True
                    invalid.append(i + 1)
        for i, name in enumerate(raw_models[:n]):
            if i in kept or current[i] not in pool:
                continue
            if available:
                models[i] = available.pop(0)
            else:
                shortage = True
                duplicates.append(i + 1)
        levels[:n] = [("简要", "详细")[i % 2] for i in range(n)]
        changed_models = sum(a != b for a, b in zip(models, raw_models))
        changed_levels = sum(a != b for a, b in zip(levels, raw_levels))
        updates = {}
        if models != raw_models:
            updates["slot_models"] = models
        if levels != raw_levels:
            updates["slot_verbosity"] = levels
        saved = save_config(updates) if updates else True
    if not saved:
        show_toast(tr("save_error"), "err")
    elif shortage:
        invalid_text = ", ".join(str(pos) for pos in invalid)
        duplicates_text = ", ".join(str(pos) for pos in duplicates)
        if invalid_text and duplicates_text:
            message = tr("diversify_shortage", available=len(pool), slots=n,
                         invalid=invalid_text, duplicates=duplicates_text)
        elif invalid_text:
            message = tr("diversify_shortage_invalid", available=len(pool), slots=n,
                         invalid=invalid_text)
        else:
            message = tr("diversify_shortage_duplicates", available=len(pool), slots=n,
                         duplicates=duplicates_text)
        show_toast(message, "warn")
    else:
        show_toast(tr("diversified", models=changed_models, details=changed_levels), "ok")


def _render_settings(root) -> None:
    """One settings window. The three pages preserve the existing config operations."""
    if _settings["win"] is not None:
        _settings["win"].lift()
        return
    win = tk.Toplevel(root)
    _settings["win"] = win
    win.withdraw()
    win.title(tr("settings"))
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.bind("<Escape>", lambda _event: _close_settings())
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    width, height = min(px(win, 570), sw - 20), min(px(win, 810), sh - 32)
    win.geometry(f"{width}x{height}+{(sw-width)//2}+{(sh-height)//2}")
    outer = tk.Frame(win, bg=UI["surface"], highlightthickness=1,
                     highlightbackground=UI["border"])
    outer.pack(fill="both", expand=True)

    head, handles = heading(outer, UI, tr("settings"), subtitle=tr("settings_subtitle"))
    head.pack(fill="x", padx=SPACE["lg"], pady=SPACE["md"])
    button(head, UI, "", _close_settings, compact=True, icon="close").pack(side="right")
    _make_draggable(win, handles, persist=False)
    toolbar_rule(outer, UI).pack(fill="x", padx=SPACE["lg"], pady=(0, SPACE["sm"]))
    nav = tk.Frame(outer, bg=UI["surface"])
    nav.pack(fill="x", padx=SPACE["lg"], pady=(0, SPACE["sm"]))
    flow_buttons(nav, [button(nav, UI, tr(name), lambda name=name: rebuild(name),
                              primary=name == _settings["page"], compact=True)
                       for name in ("generation", "workflow", "appearance")])

    pane = ScrollPane(outer, UI)
    pane.pack(fill="both", expand=True, padx=SPACE["sm"], pady=(0, SPACE["sm"]))
    _settings["scroll"] = pane.canvas

    def rebuild(page=None):
        x, y = win.winfo_x(), win.winfo_y()
        scroll = pane.canvas.yview()[0] if not page else 0.0
        if page:
            _settings["page"] = page
        _close_settings()
        _render_settings(root)
        _settings["win"].geometry(f"+{x}+{y}")
        canvas = _settings["scroll"]
        canvas.update_idletasks()
        canvas.yview_moveto(scroll)

    def note(parent, text, *, fg=None, gap=6):
        tk.Label(parent, text=text, bg=UI["surface2"], fg=fg or UI["muted"],
                 font=(UI["font"], 9), wraplength=width-86, justify="left",
                 anchor="w").pack(fill="x", pady=(0, gap))

    def choose(parent, options, current, callback):
        row = tk.Frame(parent, bg=UI["surface2"])
        row.pack(fill="x", pady=(0, SPACE["sm"]))
        flow_buttons(row, [button(row, UI, title, lambda key=value: callback(key),
                                  primary=value == current, compact=True) for value, title in options])
        return row

    def toggle(parent, title, selected, callback, *, enabled=True):
        def update():
            callback(bool(var.get()))
            rebuild()
        var = tk.BooleanVar(parent, value=selected)
        field = tk.Checkbutton(parent, text=title, variable=var, command=update,
                               bg=UI["surface2"], fg=UI["text"], selectcolor=UI["surface"],
                               activebackground=UI["hover"], activeforeground=UI["text"],
                               disabledforeground=UI["muted"], font=(UI["font"], 10),
                               highlightbackground=UI["surface2"], highlightcolor=UI["accent"],
                               anchor="w", state="normal" if enabled else "disabled")
        field.pack(fill="x", pady=(0, SPACE["xs"]))

    def pref_and_refresh(key, value):
        _preference({key: value})
        rebuild()

    def diversify_and_rebuild():
        diversify_slots()
        rebuild()

    if _settings["page"] == "generation":
        general = section(pane.body, UI, tr("candidate_count"))
        n = active_slots()
        locked = same_model_mode()

        def count(value):
            if set_candidate_count(value):
                _settings["target"] = "global"
            else:
                show_toast(tr("save_error"), "warn")
            rebuild()

        count_row = choose(general, [(i, str(i)) for i in range(1, SLOT_COUNT+1)], n, count)
        if locked:
            for control in count_row.winfo_children():
                control.configure(state="disabled")

        def fixed_mode(value):
            _settings["target"] = "global"
            if not set_same_model_mode(value):
                show_toast(tr("save_error"), "warn")

        toggle(general, tr("same_model"), locked, fixed_mode)
        note(general, tr("same_model_hint"))

        models = section(pane.body, UI, tr("models"))
        current = _settings.get("target", "global")
        if current != "global" and not 0 <= int(current) < n:
            current = "global"
        _settings["target"] = current
        note(models, tr("assign_to"))
        targets = [("global", tr("global"))] + [(i, str(i+1)) for i in range(n)]

        def target(value):
            _settings["target"] = value
            rebuild()

        choose(models, targets, current, target)
        note(models, tr("detail"))
        effective = get_verbosity() if current == "global" else slot_verbosity_levels()[int(current)]
        detail_options = [(value, _detail(value)) for value in (("简要", "详细") if current == "global"
                                                               else ("", "简要", "详细"))]

        def detail(value):
            ok = set_verbosity(value) if current == "global" else set_slot_verbosity(int(current), value)
            if not ok:
                show_toast(tr("save_error"), "warn")
            rebuild()

        choose(models, detail_options, effective, detail)

        def assign(name):
            slot = 0 if locked and current != "global" else current
            if slot == "global":
                ok = set_model(name)
            else:
                ok = set_slot_model(int(slot), name)
            if not ok:
                show_toast(tr("save_error"), "warn")
            # Keep the existing explicit model-selection prewarm. Opening Settings
            # only reads the curated catalog and local metrics.
            if name:
                threading.Thread(target=_warmup, daemon=True).start()
            rebuild()

        names = list(fetch_models())
        current_model = get_model() if current == "global" else slot_models()[0 if locked else int(current)]
        if current != "global":
            names.insert(0, "")
        if current_model not in names:
            names.insert(0, current_model)
        stats = load_model_stats()
        metric = {}
        for name in names:
            selected = current_model == name
            surface = UI["active"] if selected else UI["surface2"]
            row = tk.Frame(models, bg=surface, highlightthickness=1,
                           highlightbackground=UI["active_edge"] if selected else UI["border"])
            row.pack(fill="x", pady=2)
            row.columnconfigure(0, weight=1)
            action = lambda name=name: assign(name)
            label = tk.Button(row, text=name or tr("inherit"), command=action, cursor="hand2",
                              relief="flat", borderwidth=0, highlightthickness=1,
                              highlightbackground=surface, highlightcolor=UI["accent"], anchor="w",
                              font=(UI["font"], 9), bg=surface,
                              fg=UI["accent"] if selected else UI["text"], activeforeground=UI["text"],
                              activebackground=UI["hover"], padx=px(win, 8), pady=px(win, 4))
            label.grid(row=0, column=0, sticky="nsew")
            if name:
                meta = tk.Label(row, text=_model_metric(stats.get(name)), bg=surface, fg=UI["muted"],
                                font=(UI["font"], 8), anchor="e", padx=px(win, 8))
                meta.grid(row=0, column=1, sticky="nsew")
                meta.bind("<Button-1>", lambda _event, action=action: action())
                metric[name] = meta
            label.bind("<Configure>", lambda e, label=label:
                       _wrap_label(label, e.width - px(win, 16)))

        summary = section(pane.body, UI, tr("candidates", count=n))
        resolved = [(slot_model(i), slot_verbosity(i)) for i in range(n)]
        for i, (model, level) in enumerate(resolved):
            note(summary, f"{tr('candidate', number=i+1)}   ·   {model}   ·   {_detail(level)}",
                 fg=UI["text"], gap=3)
        duplicates = {pair for pair in resolved if resolved.count(pair) > 1}
        for model, level in sorted(duplicates):
            slots = "/".join(str(i+1) for i, pair in enumerate(resolved) if pair == (model, level))
            note(summary, tr("duplicates", slots=slots, model=model, detail=_detail(level)), fg=UI["warning"])
        if duplicates:
            button(summary, UI, tr("diversify"), diversify_and_rebuild, compact=True).pack(anchor="w")

        bench = section(pane.body, UI, tr("benchmark"))
        note(bench, tr("benchmark_note"))

        def run_benchmark():
            if _settings["bench_running"]:
                return
            active = list(dict.fromkeys(slot_model(i) for i in range(active_slots())))
            _settings["bench_running"] = True
            trigger.configure(text=tr("benchmark_busy"), state="disabled")

            def job():
                try:
                    data = benchmark_many(active)
                except Exception as exc:
                    log(f"benchmark error: {exc}")
                    data = None
                _ui_post(("settings_bench_done", data))

            threading.Thread(target=job, daemon=True).start()

        busy = _settings["bench_running"]
        trigger = button(bench, UI, tr("benchmark_busy" if busy else "benchmark"), run_benchmark)
        trigger.configure(state="disabled" if busy else "normal")
        trigger.pack(anchor="w")

        def refresh_benchmark(data):
            trigger.configure(text=tr("benchmark"), state="normal")
            for name, label in metric.items():
                label.configure(text=_model_metric((data or {}).get(name)))
        _settings["refresh_benchmark"] = refresh_benchmark

    elif _settings["page"] == "workflow":
        shortcuts = section(pane.body, UI, tr("shortcuts"))
        for key in ("shortcut_optimize", "shortcut_settings", "shortcut_predict"):
            note(shortcuts, tr(key), fg=UI["text"])
        note(shortcuts, tr("side_button"))
        side_options = [("xbutton2", tr("mouse_forward")), ("xbutton1", tr("mouse_back")), ("off", tr("off"))]
        choose(shortcuts, side_options, str(_cfg.get("mouse_side_button", "xbutton2")).lower(),
               lambda value: pref_and_refresh("mouse_side_button", value))
        toggle(shortcuts, tr("consume_side"),
               str(_cfg.get("swallow_side_button", True)).lower() not in ("0", "false", "no"),
               lambda value: _preference({"swallow_side_button": value}))
        note(shortcuts, tr("restart_shortcuts"))

        capsule = section(pane.body, UI, tr("capsule"))
        note(capsule, tr("capsule_hint"))
        toggle(capsule, tr("capsule"), _boolean_setting("chip_enabled"), _set_capsule_enabled, enabled=UIA_OK)
        toggle(capsule, tr("hover_only"), CHIP_HOVER_ONLY, _set_capsule_hover, enabled=UIA_OK)
        note(capsule, tr("voice_unavailable"))

        prediction = section(pane.body, UI, tr("prediction"))
        note(prediction, tr("prediction_hint"))
        toggle(prediction, tr("prediction"), predict_is_on(), _toggle_predict)

    else:
        language = section(pane.body, UI, tr("language"))
        note(language, tr("language_note"))
        choose(language, [(key, tr(label)) for key, label in
                          (("en", "english"), ("zh-CN", "chinese"), ("system", "system"))],
               _cfg.get("language", "zh-CN"), lambda value: apply_appearance("language", value, rebuild))
        theme = section(pane.body, UI, tr("theme"))
        choose(theme, [(key, tr(key)) for key in ("light", "dark")],
               _cfg.get("theme", "light"), lambda value: apply_appearance("theme", value, rebuild))

    win.deiconify()
    win.lift()


def set_appearance(key, value):
    global UI_LANGUAGE
    if not _preference({key: value}):
        return False
    UI_LANGUAGE = resolve_language(_cfg.get("language"))
    UI.update(palette(_cfg.get("theme"), UI_LANGUAGE))
    return True


def apply_appearance(key, value, rebuild):
    if not set_appearance(key, value):
        return
    # Keep any in-flight picker and its model text. Desktop preferences change in
    # Settings immediately and on the next picker or prediction window.
    capsule = _chip.get("canvas")
    if capsule:
        capsule.family = UI["font"]
        capsule._leave()
    rebuild()


def _on_bench_done(data) -> None:
    _settings["bench_running"] = False
    refresh = _settings.get("refresh_benchmark")
    if refresh:
        refresh(data)
    show_toast(tr("benchmark_done" if data is not None else "benchmark_failed"),
               "ok" if data is not None else "err")


def _toggle_predict(want: bool) -> None:
    """Use the existing prediction session and persist the toggle."""
    if not _preference({"predict_enabled": want}):
        return
    predictor = ensure_predictor() if want else _predictor
    if predictor is None:
        if want:
            show_toast(tr("prediction_unavailable"), "warn")
    elif want:
        predictor.open_session()
    else:
        predictor.close_session()


# ---------------- prediction trigger ----------------
# Nothing fires automatically: prediction costs a model call per request, so it runs
# only when the user asks for it (Ctrl+Shift+Alt+I), and only while the toggle is on.
_pred_state = {"win": None}


def _run_prediction() -> None:
    """One prediction on demand. This is the only entry point that spends tokens."""
    if not predict_is_on():
        show_toast(tr("prediction_off"), "warn")
        return
    p = ensure_predictor()
    if p is None:
        show_toast(tr("prediction_unavailable"), "err")
        return

    target = _selection_target() if _web_shell_pid else None
    show_toast(tr("predicting"), "info")

    def job():
        try:
            text = p.predict()
        except Exception as e:
            log(f"predict run failed: {type(e).__name__}")
            text = ""
        _ui_post(("prediction", text, target) if target else ("prediction", text))

    threading.Thread(target=job, daemon=True).start()


def _close_prediction() -> None:
    win = _pred_state.get("win")
    if win is not None:
        try:
            win.destroy()
        except Exception:
            pass
    _pred_state["win"] = None


def _render_prediction(text: str) -> None:
    """Show the predicted next prompt with copy / insert actions."""
    _close_prediction()
    root = _ui_root
    if root is None:
        return
    win = tk.Toplevel(root)
    _pred_state["win"] = win
    win.overrideredirect(True)
    win.configure(bg=UI["surface"])
    win.attributes("-topmost", True)

    outer = tk.Frame(win, bg=UI["surface"], highlightthickness=1,
                     highlightbackground=UI["border"])
    outer.pack(fill="both", expand=True)

    head, _handles = heading(outer, UI, tr("next_message"))
    head.pack(fill="x", padx=SPACE["md"], pady=SPACE["sm"])
    button(head, UI, "", _close_prediction, compact=True, icon="close").pack(side="right")

    if not text:
        tk.Label(outer, text=tr("no_prediction"),
                 bg=UI["surface"], fg=UI["muted"], font=(UI["font"], 9),
                 wraplength=POPOVER_W - 40, justify="left", anchor="w").pack(
            fill="x", padx=12, pady=(2, 10))
    else:
        tk.Label(outer, text=text, bg=UI["surface"], fg=UI["text"],
                 font=(UI["font"], 9), wraplength=POPOVER_W - 40,
                 justify="left", anchor="w").pack(fill="x", padx=12, pady=(2, 8))
        btns = tk.Frame(outer, bg=UI["surface"])
        btns.pack(fill="x", padx=12, pady=(0, 10))

        def copy_it():
            try:
                set_clipboard_text(text)
                show_toast(tr("copied"), "ok")
            except Exception as e:
                log(f"prediction copy failed: {e}")

        def insert_it():
            try:
                set_clipboard_text(text)
                time.sleep(0.05)
                tap_ctrl(VK_V)
                _close_prediction()
            except Exception as e:
                log(f"prediction insert failed: {e}")

        button(btns, UI, tr("insert"), insert_it, primary=True).pack(side="right")
        button(btns, UI, tr("copy"), copy_it).pack(side="right", padx=(0, SPACE["sm"]))

    win.update_idletasks()
    w = POPOVER_W
    h = max(90, win.winfo_reqheight())
    sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
    pos = _cursor_pos() or (sw // 2, sh // 3)
    x = min(max(8, pos[0] - w // 2), sw - w - 8)
    y = min(max(8, pos[1] + 24), sh - h - 8)
    win.geometry(f"{w}x{h}+{x}+{y}")
    _make_noactivate(win)
    win.lift()


def _set_capsule_enabled(value, *, hide=None):
    global CHIP_ENABLED
    if not _preference({"chip_enabled": value}):
        return
    CHIP_ENABLED = value and UIA_OK
    if CHIP_ENABLED:
        _start_chip_watcher()
    else:
        (hide or _chip_hide)()


def _set_capsule_hover(value):
    global CHIP_HOVER_ONLY
    if _preference({"chip_hover_only": value}):
        CHIP_HOVER_ONLY = value


def _on_chip_track(root, found) -> None:
    def cool(cooling):
        canvas = _chip.get("canvas")
        if canvas and canvas.cooldown != cooling:
            canvas.cooldown = cooling
            canvas.paint()
    _track_capsule(found, ensure=lambda: _render_chip(root), show=_chip_show, hide=_chip_hide,
                   cool=cool, picker_open=lambda: _picker_state.get("win") is not None)


def _web_hover_active(x, y, *, anchor, pill_rect, entered, move_since, now, over_pill):
    """Return in/hold/move/out for the Web capsule hover gate."""
    try:
        hit = over_pill(x, y)
    except Exception:
        hit = None
    if hit is True:
        return "in"
    if hit is None:
        if _point_in_rect(x, y, pill_rect, pad=24):
            return "in"
        if entered:
            return "out"
    elif entered:
        return "out"
    if not anchor:
        return "out"
    ax, ay = anchor
    if abs(x - ax) + abs(y - ay) <= CHIP_MOVE_TOLERANCE:
        return "hold"
    if not pill_rect:
        return "out"
    l, t, r, b = pill_rect
    if ay <= t:
        if y < ay - CHIP_MOVE_TOLERANCE or y > b + CHIP_MOVE_TOLERANCE:
            return "out"
    elif ay >= b:
        if y > ay + CHIP_MOVE_TOLERANCE or y < t - CHIP_MOVE_TOLERANCE:
            return "out"
    else:
        return "out"
    if abs(x - ax) > CHIP_MOVE_TOLERANCE + abs(y - ay) * 1.6:
        return "out"
    if move_since is None:
        return "move"
    if now - move_since > 0.22:
        return "out"
    return "hold"


def _track_capsule(found, *, ensure, show, hide, cool, picker_open, web_over_pill=None) -> None:
    """Hover-intent gate. Four conditions must all hold before the pill appears.

    Diagnosed from the run log: 40 rapid re-shows at 1-4s intervals, each at a new
    position. The cause was that hiding cleared the dwell timer, so a pointer still
    resting in the field re-armed and re-fired 0.28s later, forever.

    Conditions (all required, in this order):
      1. Stillness — the pointer must not have moved more than CHIP_MOVE_TOLERANCE px
         during the dwell window. Sweeping across the field never triggers.
      2. Dwell — that stillness must last CHIP_DWELL_SEC.
      3. Cooldown — after a hide, the pointer must leave the field and stay out for
         CHIP_REARM_SEC, or move to a clearly different spot, before re-arming.
      4. Target validity — an editable field must be focused, not excluded, no popover.
    """
    if not CHIP_ENABLED:
        hide()
        return
    if _chip.get("win") is None:
        ensure()
    if not found:
        hide()
        _chip["in_field"] = False
        _chip["web_entered"] = False
        _chip["web_move_since"] = None
        return
    rect, hwnd = found
    if picker_open():
        hide()
        return
    proc = _proc_name_of(hwnd)
    if _is_excluded(proc):
        hide()
        _chip["excluded"] = proc
        return
    _chip["excluded"] = None
    _chip["hwnd"] = hwnd

    if not CHIP_HOVER_ONLY:
        show(rect)
        return

    now = time.time()
    cool(now < _chip["cooldown_until"])
    pos = _cursor_pos()
    if not pos:
        hide()
        return
    x, y = pos

    # ---- visible Web capsule: actual hit-test first, never the old sticky field
    if _chip["visible"] and web_over_pill is not None:
        state = _web_hover_active(
            x, y, anchor=_chip.get("anchor_point"), pill_rect=_chip.get("pill_rect"),
            entered=bool(_chip.get("web_entered")), move_since=_chip.get("web_move_since"),
            now=now, over_pill=web_over_pill)
        if state == "move":
            _chip["web_move_since"] = now
            state = "hold"
        if state != "out":
            if state == "in":
                _chip["web_entered"] = True
            _chip["leave_at"] = None
            _chip["rect"] = rect
            return
        _chip["cooldown_until"] = now + CHIP_REARM_SEC
        _chip["leave_at"] = None
        hide()
        _chip["in_field"] = False
        _chip["dwell_since"] = None
        _chip["dwell_origin"] = None
        _chip["web_entered"] = False
        _chip["web_move_since"] = None
        return

    inside_field = _point_in_rect(x, y, rect, pad=4)
    inside_pill = _point_in_rect(x, y, _chip.get("pill_rect"), pad=10)

    # ---- visible: sticky logic with safe-triangle corridor
    if _chip["visible"]:
        if inside_field or inside_pill or _point_in_safe_triangle(x, y, rect):
            _chip["leave_at"] = None
            _chip["rect"] = rect
            return
        if _chip.get("leave_at") is None:
            _chip["leave_at"] = now + CHIP_LEAVE_GRACE
            return
        if now < _chip["leave_at"]:
            return
        _chip["cooldown_until"] = now + CHIP_REARM_SEC
        hide()
        _chip["in_field"] = False
        _chip["dwell_since"] = None
        _chip["dwell_origin"] = None
        return

    # ---- not visible
    if not inside_field:
        _chip["in_field"] = False
        _chip["dwell_since"] = None
        _chip["dwell_origin"] = None
        return

    _chip["in_field"] = True

    # Cooldown: after a hide, the same spot stays quiet for a while. Leaving the field
    # does NOT clear it — only genuine distance from where it hid does, so re-entering
    # at the same place cannot re-fire immediately.
    cd = _chip.get("cooldown_until") or 0.0
    if now < cd:
        last = _chip.get("last_hide_point")
        moved_far = last and (abs(x - last[0]) + abs(y - last[1])) >= CHIP_REARM_DISTANCE
        if not moved_far:
            _chip["dwell_since"] = None
            _chip["dwell_origin"] = (x, y)
            return
        # Moved far enough: this is a fresh, deliberate hover.
        _chip["cooldown_until"] = 0.0

    # Stillness: reset the dwell timer whenever the pointer moves beyond tolerance.
    origin = _chip.get("dwell_origin")
    if origin is None or (abs(x - origin[0]) + abs(y - origin[1])) > CHIP_MOVE_TOLERANCE:
        _chip["dwell_origin"] = (x, y)
        _chip["dwell_since"] = now
        return
    if _chip.get("dwell_since") is None:
        _chip["dwell_since"] = now
        return
    if now - _chip["dwell_since"] < CHIP_DWELL_SEC:
        return
    _chip["web_entered"] = False
    _chip["web_move_since"] = None
    show(rect)


def _point_in_rect(x, y, rect, pad: int = 0) -> bool:
    if not rect:
        return False
    try:
        l, t, r, b = rect
        return (l - pad) <= x <= (r + pad) and (t - pad) <= y <= (b + pad)
    except Exception:
        return False


def _point_in_safe_triangle(x, y, rect) -> bool:
    """Safe-triangle test between the pointer's entry point and the pill.

    When the pointer heads from the field toward the pill, the shortest path can clip
    outside both boxes and kill the pill mid-reach. Menus solve this by treating the
    triangle spanned by the pointer and the target's near edge as "still inside"
    (Smashing Magazine, "Better Context Menus With Safe Triangles"). The reference
    implementation found a curved path works even better than a straight triangle, so
    the corridor here is the triangle inflated by a few pixels.
    """
    pr = _chip.get("pill_rect")
    anchor = _chip.get("anchor_point")
    if not pr or not anchor:
        return False
    ax, ay = anchor
    # Target edge facing the anchor.
    tx = pr[0] if ax < pr[0] else (pr[2] if ax > pr[2] else ax)
    ty = pr[1] if ay < pr[1] else (pr[3] if ay > pr[3] else ay)
    # Triangle: anchor, and the target edge's two corners.
    p1 = (ax, ay)
    p2 = (pr[0], pr[1])
    p3 = (pr[2], pr[1]) if abs(ty - pr[1]) < abs(ty - pr[3]) else (pr[2], pr[3])
    p4 = (pr[0], pr[3]) if p3 == (pr[2], pr[3]) else (pr[0], pr[1])

    def sign(ax_, ay_, bx, by, cx, cy):
        return (ax_ - cx) * (by - cy) - (bx - cx) * (ay_ - cy)

    def in_tri(px, py, a, b, c):
        d1 = sign(px, py, a[0], a[1], b[0], b[1])
        d2 = sign(px, py, b[0], b[1], c[0], c[1])
        d3 = sign(px, py, c[0], c[1], a[0], a[1])
        has_neg = (d1 < 0) or (d2 < 0) or (d3 < 0)
        has_pos = (d1 > 0) or (d2 > 0) or (d3 > 0)
        return not (has_neg and has_pos)

    # Inflate by treating the two halves of the target edge separately.
    return (in_tri(x, y, p1, p2, p3) or in_tri(x, y, p1, p3, p4)
            or _point_in_rect(x, y, pr, pad=12))


def _cursor_in_rect(rect) -> bool:
    try:
        pos = _cursor_pos()
        if not pos:
            return False
        x, y = pos
        # Keep showing while the pointer is on the pill itself, so it does not vanish
        # the moment the user moves toward it.
        pr = _chip.get("pill_rect")
        if pr and (pr[0] - 6) <= x <= (pr[2] + 6) and (pr[1] - 6) <= y <= (pr[3] + 6):
            return True
        l, t, r, b = rect
        return (l - 4) <= x <= (r + 4) and (t - 4) <= y <= (b + 4)
    except Exception:
        return False


_proc_cache = {}


def _proc_name_of(hwnd) -> str:
    """Executable name owning a window, lowercased (cached per hwnd)."""
    if not hwnd:
        return ""
    if hwnd in _proc_cache:
        return _proc_cache[hwnd]
    name = ""
    try:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value:
            import subprocess
            out = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid.value}", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=3,
                creationflags=0x08000000)
            line = (out.stdout or "").strip().splitlines()
            if line:
                name = line[0].split(",")[0].strip('"').lower()
    except Exception:
        name = ""
    _proc_cache[hwnd] = name
    return name


PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
version_info = ctypes.WinDLL("version", use_last_error=True)
version_info.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
version_info.GetFileVersionInfoSizeW.restype = wintypes.DWORD
version_info.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID]
version_info.GetFileVersionInfoW.restype = wintypes.BOOL
version_info.VerQueryValueW.argtypes = [wintypes.LPCVOID, wintypes.LPCWSTR, ctypes.POINTER(wintypes.LPVOID),
                                        ctypes.POINTER(wintypes.UINT)]
version_info.VerQueryValueW.restype = wintypes.BOOL
_app_descriptions = {}
_captured_apps = {}


def _process_image(hwnd) -> str:
    """Full path of the executable that owns a window (process identity only)."""
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(32768)
        path = ctypes.create_unicode_buffer(size.value)
        if not kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(size)):
            return ""
        return path.value
    finally:
        kernel32.CloseHandle(handle)


def _file_description(path) -> str:
    size = version_info.GetFileVersionInfoSizeW(path, None)
    if not isinstance(size, int) or size <= 0:
        return ""
    data = ctypes.create_string_buffer(size)
    if not version_info.GetFileVersionInfoW(path, 0, size, data):
        return ""
    pointer, length = wintypes.LPVOID(), wintypes.UINT()
    languages = []
    if version_info.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(pointer),
                                   ctypes.byref(length)) and pointer.value and length.value >= 4:
        words = ctypes.cast(pointer, ctypes.POINTER(wintypes.WORD))
        languages = [(words[i], words[i + 1]) for i in range(0, length.value // 2 - 1, 2)]
    for language, codepage in languages + [(0x0409, 0x04B0), (0x0409, 0x04E4), (0x0000, 0x04B0)]:
        key = f"\\StringFileInfo\\{language:04x}{codepage:04x}\\FileDescription"
        if (version_info.VerQueryValueW(data, key, ctypes.byref(pointer), ctypes.byref(length))
                and pointer.value and length.value):
            text = ctypes.wstring_at(pointer.value, length.value).split("\0", 1)[0].strip()
            if text:
                return text
    return ""


def _app_name_of(hwnd) -> str:
    """Friendly executable name: its FileDescription, else the exe base name. Never a window title."""
    if not hwnd:
        return ""
    try:
        path = _process_image(hwnd)
    except Exception:
        return ""
    if not path:
        return ""
    if path not in _app_descriptions:
        try:
            description = _file_description(path)
        except Exception:
            description = ""
        _app_descriptions[path] = description or os.path.splitext(os.path.basename(path))[0]
    return _app_descriptions[path]


def _capture_app(target) -> str:
    """Resolve the target's app name at capture time and remember it for later display."""
    if not target:
        return ""
    if len(_captured_apps) > 64:
        _captured_apps.clear()
    _captured_apps[target] = name = _app_name_of(target[0])
    return name


def _target_app(target) -> str:
    if not target:
        return ""
    return _captured_apps[target] if target in _captured_apps else _app_name_of(target[0])


def _is_excluded(proc: str) -> bool:
    """True when this process must not show the chip."""
    if not proc:
        return False
    for pat in CHIP_EXCLUDE:
        if pat and pat in proc:
            return True
    return False


def _render_progress(root, message: str) -> None:
    """Small persistent status chip shown right after startup/trigger."""
    _ui_post(("toast", message, "info"))

# ---------------- Edge-style in-box chip ----------------
# Three independent controls share the existing focused-field tracking and fade lifecycle.
_chip = {"win": None, "visible": False, "rect": None, "hwnd": None,
         "last_text": "", "pill_rect": None, "excluded": None,
         "enter_at": None, "leave_at": None, "anchor_point": None,
         "in_field": False, "dwell_since": None, "dwell_origin": None,
         "cooldown_until": 0.0, "last_hide_point": None, "busy": set()}


def _is_editable(ctrl) -> bool:
    """True when the focused control looks like a text input we can assist."""
    try:
        ct = ctrl.ControlTypeName
        if ct not in ("EditControl", "DocumentControl"):
            return False
        r = ctrl.BoundingRectangle
        # skip tiny/hidden fields; require a usable writing area
        return r.width() > 120 and r.height() > 18
    except Exception:
        return False


def _read_focus(diag: dict = None):
    """Locate the caret in the focused text field.

    Returns (rect, hwnd) where rect is the editable field's box, or None.
    Chromium browsers expose no child focus hwnd, so the caret is taken from the
    TextPattern selection rect instead of GetGUIThreadInfo.
    """
    if not UIA_OK:
        return None
    try:
        ctrl = auto.GetFocusedControl()
        own_focus = False
        if ctrl is not None:
            try:
                own_focus = _is_own_hwnd(ctrl.NativeWindowHandle)
            except Exception:
                own_focus = False
        if ctrl is None or own_focus:
            if diag is not None:
                diag["last_reason"] = "own-window" if own_focus else "no-focus"
                if ctrl is not None:
                    diag["last_type"] = ctrl.ControlTypeName
            # Our own pill can hold focus (it is NOACTIVATE, but UIA may still report it),
            # and self-drawn apps report no editable node at all. Either way, try the
            # foreground window's composer fallback before giving up.
            fg = user32.GetForegroundWindow()
            approx = _qt_fallback_rect(fg)
            if approx:
                if diag is not None:
                    diag["last_reason"] = "qt-fallback"
                return approx, fg
            return None
        if diag is not None:
            diag["last_type"] = ctrl.ControlTypeName

        # Walk up a few levels: Chromium often focuses a leaf inside the real editor.
        node = ctrl
        for depth in range(5):
            if node is None:
                break
            try:
                if _is_own_hwnd(node.NativeWindowHandle):
                    # Skip our own windows and keep climbing to the app underneath.
                    node = node.GetParentControl()
                    continue
            except Exception:
                pass
            rect = _editor_rect(node)
            if rect:
                if diag is not None:
                    diag["last_reason"] = f"hit(d{depth})"
                return rect, node.NativeWindowHandle
            try:
                node = node.GetParentControl()
            except Exception:
                break
        if diag is not None:
            diag["last_reason"] = "no-caret"
        # Self-drawn apps (Qt shells such as WeChat) expose no editable node at all.
        # Fall back to the window's composer strip so the app stays usable.
        fg = user32.GetForegroundWindow()
        approx = _qt_fallback_rect(fg)
        if approx:
            if diag is not None:
                diag["last_reason"] = "qt-fallback"
            return approx, fg
        return None
    except Exception as e:
        log(f"read_focus error: {type(e).__name__}: {e}")
        if diag is not None:
            diag["last_reason"] = "error"
        return None


def _editor_rect(node):
    """Return the field box for a node that exposes an editable text area, else None.

    A page-level DocumentControl also reports TextPattern and a huge bounding box
    (measured here: 2547x1371, i.e. the whole viewport). Accepting that made every
    point on the page count as "inside the field", which is why the pill fired
    outside the composer. Such containers are rejected below.
    """
    try:
        ct = node.ControlTypeName
        if ct not in ("EditControl", "DocumentControl", "PaneControl", "GroupControl"):
            return None
        box = node.BoundingRectangle
        bw, bh = box.width(), box.height()
        if bw <= 120 or bh <= 18:
            return None

        # Reject containers that swallow the page or most of the screen.
        if _is_oversized_box(box):
            return None

        # Prefer the caret rect from TextPattern: it proves the node is really editable.
        try:
            tp = node.GetPattern(auto.PatternId.TextPattern)
        except Exception:
            tp = None
        if tp:
            try:
                sel = tp.GetSelection()
                if sel:
                    rects = sel[0].GetBoundingRectangles()
                    if rects:
                        r = rects[0]
                        if r.width() >= 0 and r.height() > 8:
                            return (box.left, box.top, box.right, box.bottom)
            except Exception:
                pass
        # Fallback: a plainly editable control with a sane box.
        if ct in ("EditControl", "DocumentControl"):
            return (box.left, box.top, box.right, box.bottom)
    except Exception:
        pass
    return None


def _is_oversized_box(box) -> bool:
    """True when a control's box is too large to be a real text field.

    Guards against page-level DocumentControls and similar containers.
    """
    try:
        bw, bh = box.width(), box.height()
        # Absolute limits: a composer is never 1800px wide AND 900px tall.
        if bw > CHIP_FIELD_MAX_W or bh > CHIP_FIELD_MAX_H:
            return True
        # Relative limit: more than ~40% of the screen area is a page, not a field.
        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        if sw > 0 and sh > 0 and (bw * bh) > (sw * sh * 0.40):
            return True
    except Exception:
        pass
    return False


# Set only while the web shell is running. Its top-level windows are ours too.
_web_shell_pid = None


def _is_visible_shell_window(hwnd, pid):
    owner = wintypes.DWORD()
    return bool(hwnd and pid and pid == _web_shell_pid
                and user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
                and owner.value == pid and user32.IsWindowVisible(hwnd))


def _is_own_hwnd(hwnd) -> bool:
    """True when the hwnd belongs to this process (our chip or popover)."""
    try:
        if not hwnd:
            return False
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value == os.getpid() or (bool(_web_shell_pid) and pid.value == _web_shell_pid)
    except Exception:
        return False


def _qt_fallback_rect(hwnd):
    """Approximate composer box for self-drawn apps that expose no edit control.

    WeChat renders everything inside one MMUIRenderSubWindowHW pane, so UI Automation
    reports no EditControl and no TextPattern anywhere in the window. Rather than leave
    the app unusable, fall back to the region where the composer actually sits.

    Measured on WeChat 4.x (window 1405x878 at 1040,213): the chat composer occupies the
    lower-left of the message pane — roughly 18%-62% across and 73%-92% down. The right
    side at that height is the article/notification pane, not a text field.
    """
    try:
        if not hwnd or not _is_selfdrawn_app(hwnd):
            return None
        r = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        if w < 300 or h < 300:
            return None
        left = r.left + int(w * 0.13)
        right = r.left + int(w * 0.55)
        top = r.top + int(h * 0.73)
        bottom = r.top + int(h * 0.92)
        if right - left < 200 or bottom - top < 40:
            return None
        return (left, top, right, bottom)
    except Exception:
        return None


def _is_selfdrawn_app(hwnd) -> bool:
    """True for apps that draw their own UI (Qt / custom shells) with no edit control."""
    try:
        cls = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls, 256)
        name = (cls.value or "").lower()
        for pat in QT_FALLBACK_CLASSES:
            if pat and pat in name:
                return True
    except Exception:
        pass
    return False


_com_tls = threading.local()


def _ensure_com() -> None:
    """Initialise COM (apartment threaded) once per worker thread."""
    if getattr(_com_tls, "done", False):
        return
    try:
        ctypes.windll.ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED
    except Exception:
        pass
    _com_tls.done = True


_chip_watch_thread = None
_chip_watch_stop = threading.Event()


def _start_chip_watcher():
    global _chip_watch_thread
    # WebDotController already polls the verified, text-free editor context.
    # A second watcher would race it and often report the child HWND (or zero)
    # instead of the verified foreground+child pair for the same edit control.
    if _web_hotkeys is not None or (_ui_sink is not None and trigger_mode(_cfg) != "legacy"):
        return
    if UIA_OK and (_chip_watch_thread is None or not _chip_watch_thread.is_alive()):
        _chip_watch_stop.clear()
        _chip_watch_thread = threading.Thread(target=_chip_watch_loop, daemon=True)
        _chip_watch_thread.start()


def _chip_watch_loop() -> None:
    """Poll the focused control and tell the UI thread where to park the chip."""
    if not UIA_OK:
        return
    stats = {"polls": 0, "hits": 0, "errs": 0}
    last_report = time.time()
    # The library's initialiser must wrap the whole loop (context manager), not be entered
    # by hand: COM has to stay initialised for the life of the thread.
    with auto.UIAutomationInitializerInThread(debug=False):
        while not _chip_watch_stop.is_set():
            if not CHIP_ENABLED or (_ui_sink is not None and trigger_mode(_cfg) != "legacy"):
                _chip_watch_stop.wait(0.45)
                continue
            try:
                stats["polls"] += 1
                found = _read_focus(stats)
                if found:
                    stats["hits"] += 1
                _ui_post(("chip_track", found))
            except Exception as e:
                stats["errs"] += 1
                log(f"chip watch error: {type(e).__name__}: {e}")
            if time.time() - last_report > 60:
                log(f"chip watch: polls={stats['polls']} hits={stats['hits']} errs={stats['errs']} "
                    f"last={stats.get('last_type','-')}/{stats.get('last_reason','-')} "
                    f"excluded={_chip.get('excluded')}")
                stats = {"polls": 0, "hits": 0, "errs": 0}
                last_report = time.time()
            # Hover-only mode needs a faster tick so the pill appears/disappears promptly.
            _chip_watch_stop.wait(CHIP_POLL_SEC if not CHIP_HOVER_ONLY else min(CHIP_POLL_SEC, 0.08))


def _render_chip(root) -> None:
    """Keep the Win32-owned window and draw its controls as one compact canvas."""
    win = tk.Toplevel(root)
    win.withdraw()
    win.overrideredirect(True)
    win.attributes("-topmost", True)

    def hide_hint():
        hint = _chip.pop("hint", None)
        if hint is not None:
            hint.destroy()

    def show_hint(message):
        if not _chip["visible"] or _chip.get("hiding"):
            return
        hint = tk.Toplevel(win)
        hint.withdraw()
        hint.overrideredirect(True)
        hint.attributes("-topmost", True)
        hint.configure(bg=UI["surface"])
        body = card(hint, UI, padx=0, pady=0)
        label = tk.Label(body, text=message, bg=UI["surface2"], fg=UI["text"],
                         font=(UI["font"], 9), padx=px(win, 3), pady=px(win, 2),
                         wraplength=px(win, 240), justify="left")
        label.pack()
        hint.update_idletasks()
        area = _work_area(win, (win.winfo_x(), win.winfo_y()))
        x, y = _clamp_position(area, hint.winfo_reqwidth(), hint.winfo_reqheight(),
                               win.winfo_x(), win.winfo_y()-hint.winfo_reqheight()-px(win, 4))
        hint.geometry(f"+{x}+{y}")
        _make_noactivate(hint)
        _chip["hint"] = hint
        hint.deiconify()

    canvas = Capsule(win, tr, {"voice_unavailable": _chip_dictate, "optimize": _chip_rewrite,
                               "settings": _open_settings},
                     width=px(win, CHIP_W), height=px(win, CHIP_H), show_hint=show_hint, hide_hint=hide_hint,
                     family=UI["font"])
    canvas.optimizing = bool(_chip["busy"])
    canvas.pack()
    _chip.update(win=win, canvas=canvas)
    _protect_focus(win)
    _apply_round_region(win, canvas.w, canvas.h)
    win.bind("<Map>", lambda event: _apply_round_region(win, canvas.w, canvas.h)
             if event.widget is win else None, add="+")


def _apply_round_region(win, w: int, h: int) -> None:
    """Clip the window to a capsule shape so its corners are truly transparent."""
    try:
        win.update_idletasks()
        hwnd = int(win.wm_frame(), 16)
        rgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, h, h)
        if rgn:
            user32.SetWindowRgn(hwnd, rgn, True)
            # SetWindowRgn takes ownership of the region; do not delete it.
    except Exception as e:
        log(f"round region failed: {e}")


def protect_native_window(hwnd):
    """Apply the same non-activation policy to either frontend's HWND."""
    GWL_EXSTYLE = -20
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOOLWINDOW = 0x00000080
    cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, cur | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)


def _make_noactivate(win) -> None:
    try:
        win.update_idletasks()
        protect_native_window(int(win.wm_frame(), 16))
    except Exception as e:
        log(f"noactivate failed: {e}")


def _protect_focus(win):
    _make_noactivate(win)
    win.bind("<Map>", lambda event: _make_noactivate(win) if event.widget is win else None, add="+")


def _chip_show(rect) -> None:
    """Park the pill above the pointer the first time, then keep it still so it can be clicked.

    Re-parking on every poll would make the pill flee the cursor — the user could never
    reach it. So the position is chosen once per appearance and only re-chosen after the
    pill has been hidden.
    """
    win = _chip.get("win")
    if not win or not rect:
        return
    try:
        if _chip["visible"] and _chip.get("pill_rect"):
            # Already shown: hold position, just remember the field for hover checks.
            _chip["rect"] = rect
            return

        pos = _cursor_pos() or ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)
        mx, my = pos
        area = _work_area(win, pos)
        left, top, right, bottom = area
        canvas = _chip["canvas"]
        unit = min(ui_scale(win), (right-left-16)/CHIP_W, (bottom-top-16)/CHIP_H)
        cw, ch = round(CHIP_W * unit), round(CHIP_H * unit)
        changed_size = (canvas.w, canvas.h) != (cw, ch)
        canvas.set_size(cw, ch)
        y = my - ch - px(win, 12)
        if y < top + 8:
            y = my + px(win, 20)
        x, y = _clamp_position(area, cw, ch, mx - cw // 2, y)
        win.geometry(f"{cw}x{ch}+{x}+{y}")
        if changed_size:
            _apply_round_region(win, cw, ch)
        canvas.cooldown = False
        canvas.paint()
        _make_noactivate(win)
        win.deiconify()
        win.lift()
        _chip["visible"] = True
        _chip["rect"] = rect
        _chip["pill_rect"] = (x, y, x + cw, y + ch)
        # Anchor for the safe-triangle corridor: where the pointer was when it appeared.
        _chip["anchor_point"] = (mx, my)
        _fade_in(win)
        log(f"chip shown at ({x},{y})")
    except Exception as e:
        log(f"chip show error: {e}")


def _fade_in(win, step: float = 0.12) -> None:
    """Short opacity ramp — Edge's bubble fades in rather than popping."""
    try:
        target = CHIP_ALPHA
        def run(a=0.0):
            try:
                if _chip.get("hiding"):
                    return
                a2 = min(target, a + step)
                win.attributes("-alpha", a2)
                if a2 < target:
                    win.after(16, lambda: run(a2))
            except Exception:
                pass
        run(0.0)
    except Exception:
        pass


def _fade_out_then_hide(win) -> None:
    """Fade out, then withdraw."""
    try:
        def run(a=CHIP_ALPHA):
            try:
                a2 = max(0.0, a - 0.15)
                win.attributes("-alpha", a2)
                if a2 > 0.01:
                    win.after(16, lambda: run(a2))
                else:
                    win.withdraw()
                    _chip.update(visible=False, hiding=False)
                    _chip["enter_at"] = None
                    _chip["leave_at"] = None
            except Exception:
                try:
                    win.withdraw()
                    _chip.update(visible=False, hiding=False)
                except Exception:
                    pass
        run()
    except Exception:
        pass


def _chip_hide() -> None:
    win = _chip.get("win")
    if not win or not _chip["visible"] or _chip.get("hiding"):
        return
    try:
        _chip["hiding"] = True
        _chip["canvas"]._leave()
        # Remember the spot the pill occupied, so hovering there again stays quiet.
        # Using the pill's own anchor (not the pointer's exit point) is what makes the
        # cooldown meaningful: the user returns to the same place, not the same exit path.
        _chip["last_hide_point"] = _chip.get("anchor_point")
        _fade_out_then_hide(win)
    except Exception:
        pass


def _chip_dictate() -> None:
    """Describe the disabled Voice control without initiating capture."""
    show_toast(tr("voice_unavailable"), "info")


def _begin_capsule_rewrite(hide, defer) -> None:
    """Open optimization from the legacy Tk capsule."""
    if _chip.get("hiding") or _chip["busy"]:
        return
    try:
        hide()
        defer(150, lambda: threading.Thread(
            target=process_selection, daemon=True,
        ).start())
    except Exception as e:
        log(f"chip rewrite error: {e}")


def _chip_rewrite() -> None:
    _begin_capsule_rewrite(_chip_hide, _chip["win"].after)


# ---------------- mouse side-button hook ----------------
def _mouse_proc(nCode, wParam, lParam):
    """Low-level mouse hook: fire on configured side button, and swallow it so no navigation happens."""
    global _last_side_fire
    handled = False
    try:
        if nCode == HC_ACTION and wParam in (0x0201, 0x0204) and (_chip.get("dot_expanded") or _chip.get("dot_guide")):
            point = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents.pt
            _ui_post(("dot_outside_press", (point.x, point.y)))
        if nCode == HC_ACTION and wParam in (WM_XBUTTONDOWN, WM_XBUTTONUP) and MOUSE_SIDE_BUTTON != "off":
            info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            which = (info.mouseData >> 16) & 0xFFFF
            want = XBUTTON1 if MOUSE_SIDE_BUTTON == "xbutton1" else XBUTTON2
            if which == want:
                handled = True  # swallow both DOWN and UP -> browser never navigates
                if wParam == WM_XBUTTONDOWN:
                    now = time.time()
                    if now - _last_side_fire > 0.8:  # debounce: ignore double-fire
                        _last_side_fire = now
                        # Same single retry as the shortcut: slow editors may miss the first Ctrl+C.
                        threading.Thread(target=process_selection, kwargs={"retry_copy": True},
                                         daemon=True).start()
    except Exception as e:
        log(f"mouse hook error: {e}")
    if handled and SWALLOW_SIDE_BUTTON:
        # Returning non-zero stops the event from reaching the app -> no forward/back navigation.
        return 1
    return user32.CallNextHookEx(_mouse_hook, nCode, wParam, lParam)

_mouse_proc_c = HOOKPROC(_mouse_proc)

def start_mouse_hook() -> bool:
    global _mouse_hook
    if MOUSE_SIDE_BUTTON == "off":
        return False
    # GetModuleHandleW(NULL) -> the process module, needed for WH_MOUSE_LL.
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    hmod = kernel32.GetModuleHandleW(None)
    _mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, _mouse_proc_c, hmod, 0)
    if not _mouse_hook:
        log(f"SetWindowsHookExW failed: {ctypes.get_last_error()}")
        return False
    log(f"mouse hook armed on {MOUSE_SIDE_BUTTON}")
    return True

def stop_mouse_hook() -> None:
    global _mouse_hook
    if _mouse_hook:
        user32.UnhookWindowsHookEx(_mouse_hook)
        _mouse_hook = wintypes.HHOOK()

# ---------------- optimizer prompt ----------------
def legacy_style_profile() -> str:
    try:
        with open(STYLE_PROFILE_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except (OSError, UnicodeError):
        return ""


def load_style_profile() -> str:
    legacy = legacy_style_profile()
    try:
        return style_preferences.read().applied_to(legacy)
    except PreferenceError:
        log("confirmed style preferences unavailable")
        _ui_post(("toast", tr("style_unreadable"), "warn"))
        return legacy


_history_lock = threading.RLock()


def record_history(draft: str, optimized: str, outcome: str | None = None) -> None:
    with _history_lock:
        _append_history(draft, optimized, outcome)


def _append_history(draft: str, optimized: str, outcome: str | None = None) -> None:
    """Sample recent drafts + results locally so style habits can be mined later.

    outcome tells a verified replacement apart from one that was not replaced or could not be
    confirmed ("verified" / "not_replaced" / "unconfirmed"). Only "verified" counts as a success.
    """
    if not HISTORY_ENABLED:
        return
    try:
        os.makedirs(os.path.dirname(HISTORY_PATH), exist_ok=True)
        entry = {"ts": datetime.now().isoformat(timespec="seconds"),
                 "draft": draft[:2000], "result": optimized[:2000]}
        if outcome:
            entry["outcome"] = outcome
        with open(HISTORY_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        # cap the file to the most recent 500 entries
        try:
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                lines = f.readlines()
            if len(lines) > 500:
                with open(HISTORY_PATH, "w", encoding="utf-8") as f:
                    f.writelines(lines[-500:])
        except Exception:
            pass
    except Exception:
        pass


# ---------------- result cache ----------------
# Without this, re-running the same draft with the same settings paid for the same
# generation again. The key covers everything that shapes the answer, so a cache hit can
# only ever return text the model would have produced for this exact request:
#   draft text + rewrite angle + verbosity + model + style profile + request shape.
CACHE_PATH = os.environ.get(
    "PROMPT_OPT_CACHE",
    os.path.join(os.path.expanduser("~"), ".prompt-optimizer", "result_cache.json"))
CACHE_ENABLED = os.environ.get(
    "PROMPT_OPT_CACHE_ENABLED",
    str(_cfg.get("cache_enabled", True))).lower() not in ("0", "false", "no")
CACHE_TTL_DAYS = int(_cfg.get("cache_ttl_days", 14))
CACHE_MAX = int(_cfg.get("cache_max_entries", 300))

_result_cache = {"loaded": False, "entries": {}}
_cache_lock = threading.Lock()
_cache_stats = {"hit": 0, "miss": 0, "stored": 0}


def result_cache_key(draft, angle, verbosity, model, style="", shape="",
                     scenario_id=DEFAULT_SCENARIO, prompt_version=PROMPT_VERSION, profile=None, aoi=None):
    identity = [prompt_version, draft, model, scenario_id, verbosity, angle, shape, style]
    if profile:
        identity.append([profile.id, profile.content_hash, profile.instructions])
    if aoi:
        identity.append(["aoi", aoi.identity])
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode("utf-8")).hexdigest()


def _cache_load():
    if not _result_cache["loaded"]:
        entries = {}
        try:
            with open(CACHE_PATH, "r", encoding="utf-8") as f:
                obj = json.load(f)
            if isinstance(obj, dict) and isinstance(obj.get("entries"), dict):
                entries = obj["entries"]
        except FileNotFoundError:
            pass
        except Exception as exc:
            log(model_failure_log("candidate_cache_read", exc))
        _result_cache["entries"] = entries
        _result_cache["loaded"] = True
    return _result_cache["entries"]


def cache_get(key: str):
    """Return the cached text for this key, or None. Expired entries are ignored."""
    if not CACHE_ENABLED:
        return None
    with _cache_lock:
        entry = _cache_load().get(key)
        ts = entry.get("ts") if isinstance(entry, dict) else None
        if type(ts) not in (int, float) or not math.isfinite(ts) or ts <= 0:
            _cache_stats["miss"] += 1
            return None
        if CACHE_TTL_DAYS > 0 and (time.time() - ts) > CACHE_TTL_DAYS * 86400:
            _result_cache["entries"].pop(key, None)
            _cache_stats["miss"] += 1
            return None
        value = entry.get("text")
        text = value.strip() if isinstance(value, str) else ""
        if not text:
            _cache_stats["miss"] += 1
            return None
        _cache_stats["hit"] += 1
        return text


def cache_put(key: str, text: str, meta: dict = None) -> None:
    """Store one result and persist, pruning the oldest entries past CACHE_MAX."""
    if not CACHE_ENABLED or not (text or "").strip():
        return
    with _cache_lock:
        entries = _cache_load()
        entry = {"text": text, "ts": time.time()}
        if meta:
            entry.update({key: meta[key] for key in (
                "angle", "verbosity", "model", "scenario", "prompt_version"
            ) if key in meta})
        entries[key] = entry
        if len(entries) > CACHE_MAX:
            def timestamp(item):
                entry = item[1]
                value = entry.get("ts") if isinstance(entry, dict) else None
                return value if isinstance(value, (int, float)) else 0
            ordered = sorted(entries.items(), key=timestamp)
            for old_key, _ in ordered[:len(entries) - CACHE_MAX]:
                entries.pop(old_key, None)
        try:
            os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
            tmp = CACHE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 2, "entries": entries}, f, ensure_ascii=False)
            os.replace(tmp, CACHE_PATH)
            _cache_stats["stored"] += 1
        except Exception as exc:
            log(model_failure_log("candidate_cache_write", exc))


def cache_clear() -> int:
    """Drop every cached result. Returns how many entries were removed."""
    with _cache_lock:
        entries = _cache_load()
        n = len(entries)
        entries.clear()
        try:
            os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
            with open(CACHE_PATH, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "entries": {}}, f)
        except Exception:
            pass
    log(f"cache cleared ({n} entries)")
    return n


def cache_stats() -> dict:
    with _cache_lock:
        n = len(_cache_load())
    return {"entries": n, "hit": _cache_stats["hit"],
            "miss": _cache_stats["miss"], "stored": _cache_stats["stored"],
            "enabled": CACHE_ENABLED}


def _call_model_stream(system_prompt, user_msg, *, on_delta=None, model=None,
                       task="quick", depth="quick", operation=None, cancelled=None,
                       request_id=None, route_session=None):
    return _model_client.generate(
        get_model() if model is None else model, task, system_prompt, user_msg, depth=depth, on_delta=on_delta,
        operation=operation if operation is not None else Operation(TIMEOUT_SEC, 2),
        cancelled=cancelled, request_id=request_id, route_session=route_session,
    )


def _call_model(system_prompt, user_msg, max_tokens, temperature=0.3, model=None, *, task):
    return _model_client.generate(
        get_model() if model is None else model, task, system_prompt, user_msg, stream=False,
        output_limit=max_tokens, temperature=temperature, operation=Operation(TIMEOUT_SEC, 2),
    ).text


VARIANT_ANGLES = [
    ("精简", "Minimal repair: keep the user's own wording, delete filler, sharpen the ask. "
             "Closest to what they typed."),
    ("预测", "Predictive: read between the lines and write the prompt they most likely meant, "
             "completing what was left unsaid."),
    ("完整", "Complete coverage: include the background the agent needs, what 'done' looks like, "
             "and the limits to respect — expressed as continuous prose, not as sections."),
    ("口语", "Casual: phrase it the way someone would say it out loud to a colleague — plain "
             "words, no jargon that the draft did not already use."),
    ("审慎", "Cautious: hedge the parts the draft is unsure about, state explicit assumptions, and ask "
             "the agent to flag anything it had to guess."),
    ("行动", "Action-first: lead with the single next action, then the constraint that action must "
             "respect. Shortest path from request to a usable answer."),
]

VERBOSITY_RULES = {"简要": "quick", "详细": "deep"}


def get_verbosity() -> str:
    v = str(_cfg.get("verbosity", "简要"))
    return v if v in VERBOSITY_RULES else "简要"


def set_verbosity(level: str) -> bool:
    if level not in VERBOSITY_RULES:
        return False
    ok = save_config({"verbosity": level})
    log(f"verbosity -> {level} (persisted={ok})")
    return ok


def slot_verbosity_levels() -> list:
    """Per-slot verbosity overrides. '' means follow the global setting."""
    raw = _cfg.get("slot_verbosity")
    if not isinstance(raw, list):
        raw = []
    out = [str(x).strip() if x else "" for x in raw][:SLOT_COUNT]
    while len(out) < SLOT_COUNT:
        out.append("")
    return out


def slot_verbosity(i: int) -> str:
    """Effective verbosity for slot i.

    Two answers on the same model would otherwise come back at the same length, paying
    twice for near-identical text. In that case the pair is split into one terse and one
    detailed answer; the split only overrides when the two sides are set the same, so an
    allocation the user chose explicitly is kept.
    """
    levels = slot_verbosity_levels()
    eff = levels[i] if 0 <= i < len(levels) and levels[i] in VERBOSITY_RULES else get_verbosity()

    if i < 2 and active_slots() == 2 and slot_model(0) == slot_model(1):
        v0 = levels[0] if levels[0] in VERBOSITY_RULES else get_verbosity()
        v1 = levels[1] if levels[1] in VERBOSITY_RULES else get_verbosity()
        if v0 == v1:
            return "简要" if i == 0 else "详细"
    return eff


def set_slot_verbosity(i: int, level: str) -> bool:
    """Assign a verbosity to one slot, or clear it with '' to follow the global setting."""
    levels = slot_verbosity_levels()
    if not (0 <= i < SLOT_COUNT) or (level and level not in VERBOSITY_RULES):
        return False
    levels[i] = level or ""
    # In a two-answer / one-model pair the split has to stay one terse and one detailed,
    # so picking a side flips the other instead of leaving both the same. Only the
    # allocation changes; the user is choosing which answer is short.
    if level and i < 2 and active_slots() == 2 and slot_model(0) == slot_model(1):
        levels[1 - i] = "详细" if level == "简要" else "简要"
    ok = save_config({"slot_verbosity": levels})
    log(f"slot {i + 1} verbosity -> {levels[i] or '(global)'} (persisted={ok})")
    return ok


def aoi_event(session, candidate_id, source_id, *, settings=None, **values):
    if not aoi_evidence.collecting or session is None:
        return None
    item = settings or session.settings(candidate_id)
    if getattr(item, "engineering", "off") != "off":
        return None
    if not aoi_evidence.active:
        if values.get("signal") not in {"user_edited", "regen_feedback"} and values.get("provenance") != "portrait_attested_draft":
            return None
    project = item.profile.id if item.profile else None
    portrait_source = (values.get("signal") in {"user_edited", "regen_feedback"}
                       or values.get("provenance") == "portrait_attested_draft")
    in_scope = (aoi_evidence.portrait_learning and portrait_source
                and _matching_portrait_project(project)[0])
    return Event(session.id, LIVE, f"{session.id}:{source_id}", occurred=datetime.now().astimezone().isoformat(),
                 scenario=item.scenario, depth=item.depth, project=project, target=getattr(item, "target", None),
                 portrait_scope_verified=in_scope,
                 **values)


def aoi_post(session, candidate_id, source_id, **values):
    event = aoi_event(session, candidate_id, source_id, **values)
    if event is not None:
        aoi_evidence.submit(event)


def aoi_learns_selected():
    """True once the user allowed their own selected drafts to be learned from."""
    try:
        return bool(aoi_store.policy().get("learn_selected"))
    except Exception:
        return False


def active_prompt_profile():
    try:
        return prompt_profiles.read().active
    except PreferenceError:
        log("prompt profiles unavailable")
        _ui_post(("toast", tr("profiles_unreadable"), "warn"))
        return None


def set_engineering_mode(mode):
    global engineering_mode, _engineering_epoch
    if mode not in ENGINEERING_MODES:
        return False
    with _config_lock:
        if engineering_mode != mode:
            engineering_mode = mode
            _engineering_epoch += 1
    return True


@dataclass(frozen=True, repr=False)
class ContinuationSettings:
    model: str
    scenario: str
    project: str | None
    engineering: str
    profile_available: bool


@dataclass(frozen=True)
class ContinuationMemory:
    legacy: object
    portrait: OutgoingStyle


def continuation_settings():
    with _config_lock:
        model, selected_scenario = get_model(), get_scenario() or DEFAULT_SCENARIO
        mode = engineering_mode
    try:
        profile = prompt_profiles.read().active
    except PreferenceError:
        return ContinuationSettings(model, selected_scenario, None, mode, False)
    return ContinuationSettings(model, selected_scenario, profile.id if profile else None, mode, True)


def continuation_preferences(prefix, settings):
    """Reuse only the AOI rules the user explicitly entered or edited."""
    if (not settings.profile_available or settings.engineering != "off"
            or PRIVATE.search(prefix) or UNTRUSTED.search(prefix) or engineering_inventory(prefix)):
        return None
    legacy = compile_snapshot(aoi_store, prefix, settings.scenario, settings.project, confirmed_style=True)
    portrait = _approved_expression(prefix, settings.scenario, settings.project)
    return ContinuationMemory(legacy, portrait) if portrait else legacy


def _matching_portrait_project(project):
    try:
        current = prompt_profiles.read().active
    except PreferenceError:
        return False, None
    return project == (current.id if current else None), current


def _approved_expression(draft, scenario, project, *, feedback=""):
    scope_matches, current = _matching_portrait_project(project)
    if scope_matches:
        return compile_style(aoi_store, draft, scenario, project, feedback=feedback,
                             project_instructions=current.instructions if current else "")


def _approved_expression_revision():
    return aoi_evidence.portrait_revision if aoi_evidence.portrait_apply else None


def continuation_preferences_enabled(settings):
    if not settings.profile_available or settings.engineering != "off":
        return False
    try:
        policy = aoi_store.policy()
    except (OSError, sqlite3.Error):
        return False
    return (all(policy.get(name) for name in ("enabled", "learn", "apply"))
            or aoi_evidence.portrait_apply)


def continuation_current(settings, memory):
    legacy = memory.legacy if isinstance(memory, ContinuationMemory) else memory
    portrait = memory.portrait if isinstance(memory, ContinuationMemory) else None
    return (settings == continuation_settings()
            and (legacy is None or valid_snapshot(aoi_store, legacy, confirmed_style=True))
            and (portrait is None or valid_style(aoi_store, portrait)))


def run_continuation(prefix, settings, memory, cancelled):
    """A single user-triggered request, with no candidate history, cache or learning."""
    if cancelled() or not continuation_current(settings, memory):
        raise ModelError("preferences_changed")
    legacy = memory.legacy if isinstance(memory, ContinuationMemory) else memory
    preferences = tuple(item.text for item in legacy.rules) if legacy else ()
    if isinstance(memory, ContinuationMemory):
        preferences = (*preferences, *memory.portrait.preferences)
    system, message = continuation_messages(prefix, preferences)
    result = _model_client.generate(settings.model, "continuation", system, message, stream=False,
                                    operation=Operation(TIMEOUT_SEC, max_attempts=1), output_limit=400,
                                    cancelled=lambda: cancelled() or not continuation_current(settings, memory))
    if cancelled() or not continuation_current(settings, memory):
        raise ModelError("preferences_changed")
    try:
        return continuation_suffix(prefix, result.text)
    except ContinuationPerspectiveError:
        raise ModelError("continuation_perspective") from None
    except ValueError:
        raise ModelError("invalid_response") from None


def new_enhancement_session(original_draft, *, single=False):
    """Freeze the effective slot settings and style before dispatching work."""
    with _config_lock:
        mode, epoch = engineering_mode, _engineering_epoch
    isolated = mode != "off"
    style = "" if isolated else load_style_profile()
    profile = None if isolated else active_prompt_profile()
    with _config_lock:
        selected_scenario = get_scenario() or DEFAULT_SCENARIO
        # Frozen from the AOI policy the user already sets in Memory Center; not derived
        # from whether a snapshot exists, and not the rewriting model.
        selected_target = None if isolated else aoi_store.policy().get("target_ai") or None
        slots = []
        count = 1 if single else active_slots()
        for index in range(count):
            verbosity = get_verbosity() if single else slot_verbosity(index)
            model = get_model() if single else slot_model(index)
            depth, _ = split_depth(original_draft, VERBOSITY_RULES[verbosity])
            # A single answer uses the predictive angle without opening more slots.
            direction = VARIANT_ANGLES[index if count > 1 else 1][1] if not isolated else ""
            slots.append(Settings(model, selected_scenario, depth, direction, style, profile=profile,
                                  target=selected_target, engineering=mode, engineering_epoch=epoch))
    if not isolated and aoi_evidence.active:
        snapshot = compile_snapshot(aoi_store, original_draft, selected_scenario, profile.id if profile else None)
        if snapshot:
            slots = [replace(settings, aoi=snapshot) for settings in slots]
    return Session(original_draft, slots, portrait_revision=_approved_expression_revision)


def _notify_candidate(on_event, pending, state, text=""):
    if state in {"started", "cached", "success"}:
        log(f"candidate_event request_id={pending.ids.request_id} state={state}")
    if on_event is None:
        return
    try:
        on_event(pending.ids, state, text)
    except Exception as exc:
        log(model_failure_log("candidate_callback", exc, task=pending.task))


def fail_enhancement(session, pending, stage, exc, *, on_event=None):
    code = model_failure_code(exc)
    if session.fail(pending.ids, code):
        state = "cancelled" if code in {"cancelled", "preferences_changed"} else "failed"
        log(f"candidate_event request_id={pending.ids.request_id} state={state} reason={code}")
        if state == "failed":
            log(model_failure_log(stage, exc, task=pending.task))
        _notify_candidate(on_event, pending, code)


def cancel_enhancements(session, reason):
    for ids in session.cancel_all():
        log(f"candidate_event request_id={ids.request_id} state=cancelled reason={reason}")


def run_enhancement_worker(session, pending, *, stage, on_event=None):
    """Settle a failed attempt before the worker releases its slot."""
    with session.generation_slot(pending.settings.model):
        if not session.is_active(pending.ids):
            return None
        try:
            return run_enhancement(session, pending, Operation(TIMEOUT_SEC), on_event=on_event)
        except Exception as exc:
            fail_enhancement(session, pending, stage, exc, on_event=on_event)
            return None


def run_enhancement(session, pending, operation, *, on_event=None):
    """Commit a full valid result and send identity-bearing candidate events."""
    settings, ids = pending.settings, pending.ids
    draft = session.original_draft
    key = None

    def emit(state, text=""):
        _notify_candidate(on_event, pending, state, text)

    def mode_current():
        with _config_lock:
            return (settings.engineering == engineering_mode and settings.engineering_epoch == _engineering_epoch)

    def finish(text):
        with _config_lock:
            if not mode_current():
                raise ModelError("preferences_changed")
            return session.finish(ids, text)

    aoi_memory.activity(1)
    try:
        if not session.claim(pending):
            return None
        emit("started")
        if not mode_current():
            raise ModelError("preferences_changed")
        model_spec = admitted(settings.model, pending.task)
        if settings.profile is not None:
            current = active_prompt_profile()
            if (current is None or current.id != settings.profile.id
                    or current.content_hash != settings.profile.content_hash):
                show_toast(tr("preferences_changed"), "warn")
                raise ModelError("preferences_changed")
        if settings.style and settings.style != load_style_profile():
            show_toast(tr("preferences_changed"), "warn")
            raise ModelError("preferences_changed")
        memory = respect_feedback(settings.aoi,pending.feedback)
        if memory and memory.scenario != settings.scenario:
            memory = None
        if memory is not settings.aoi:
            settings = replace(settings, aoi=memory)
        if memory and not valid_snapshot(aoi_store, memory):
            raise ModelError("preferences_changed")
        project = settings.profile.id if settings.profile else None
        portrait = (_approved_expression(draft, settings.scenario, project, feedback=pending.feedback)
                    if (settings.engineering == "off" and not settings.style and pending.portrait_revision is not None)
                    else None)
        if portrait is not None and portrait.revision != pending.portrait_revision:
            portrait = None
        system, message = rewrite_input(draft, settings, pending.action, previous=pending.previous,
                                        feedback=pending.feedback,
                                        approved_preferences=portrait.preferences if portrait else ())
        input_limit = model_spec.inputs[int(settings.depth == "deep" or pending.task in ("deep", "more_complete"))]
        if ((memory or portrait or settings.engineering != "off")
                and len(system.encode("utf-8")) + len(message.encode("utf-8")) + 128 > input_limit):
            memory = None
            portrait = None
            settings = replace(settings, aoi=None)
            system, message = rewrite_input(draft, settings, pending.action, previous=pending.previous,
                                            feedback=pending.feedback, professional_hints=False)

        def memory_valid():
            return (mode_current()
                    and (memory is None or valid_snapshot(aoi_store, memory))
                    and (portrait is None or (_matching_portrait_project(project)[0] and valid_style(aoi_store, portrait))))

        # A new explicit optimization in the daily app must use the selected model.
        # Keep the legacy cache path available to callers outside the daily app.
        if not PORTABLE_LIVE and portrait is None and pending.action == "initial" and settings.engineering == "off":
            cache_args = (draft, settings.direction, settings.depth, settings.model,
                          settings.style, "initial", settings.scenario, settings.prompt_version)
            if memory:
                key = result_cache_key(*cache_args, settings.profile, memory)
            else:
                key = result_cache_key(*cache_args, settings.profile) if settings.profile else result_cache_key(*cache_args)
            cached = cache_get(key)
            if cached:
                if not memory_valid():
                    raise ModelError("preferences_changed")
                cached = preserve_units(draft, cached, pending.feedback)
                if finish(cached):
                    emit("cached", cached)
                    return cached
                return None

        last = 0.0

        def delta(chunk):
            nonlocal last
            with _config_lock:
                if not mode_current():
                    return
                partial = session.progress(ids, chunk)
            now = time.monotonic()
            if partial is not None and now - last > 0.12:
                last = now
                emit("streaming", partial)

        if not session.is_active(ids):
            return None
        try:
            result = _call_model_stream(system, message, model=settings.model, task=pending.task,
                                        depth=settings.depth, operation=operation, on_delta=delta,
                                        cancelled=lambda: not session.is_active(ids) or not memory_valid(),
                                        request_id=ids.request_id, route_session=session.route_session)
        except ModelError as exc:
            if exc.code == "cancelled" and session.is_active(ids) and not memory_valid():
                raise ModelError("preferences_changed") from None
            raise
        if not memory_valid():
            raise ModelError("preferences_changed")
        text = result.text
        if not text:
            raise ModelError("empty_response")
        if not is_industrial(settings.engineering):
            text = preserve_units(draft, text, pending.feedback)
        if not text.strip():
            raise ModelError("empty_response")
        if finish(text):
            emit("success", text)
            try:
                if key:
                    cache_put(key, text, {"angle": settings.direction, "verbosity": settings.depth,
                                         "model": settings.model, "scenario": settings.scenario,
                                         "prompt_version": settings.prompt_version})
                log(f"generation {settings.model} {pending.task}: attempts={result.attempts} "
                    f"first_token_sec={result.first_token_sec} total_sec={result.total_sec:.3f} "
                    f"actual_usage={result.usage} estimated_input={result.estimated_input_tokens}")
                if memory:
                    aoi_evidence.injection(memory)
            except Exception as exc:
                log(model_failure_log("candidate_finalize", exc, task=pending.task))
            return text
    finally:
        try:
            aoi_memory.activity(-1)
        except Exception as exc:
            log(model_failure_log("candidate_finalize", exc, task=pending.task))
    return None


def optimize_text(text):
    """Single-result optimization for the existing direct flow."""
    session = new_enhancement_session(text, single=True)
    pending = session.start_initial(session.candidate_ids[0])
    result = run_enhancement_worker(session, pending, stage="candidate_initial")
    if result is None:
        raise ModelError(session.status(pending.ids.candidate_id)[2] or "rewrite_error")
    return result


def generate_candidates_streaming(text, on_ready, on_progress=None, *, on_failure=None,
                                  session=None, on_event=None, pending=None):
    """Bridge the frozen sessions to the migration baseline's callbacks."""
    from concurrent.futures import ThreadPoolExecutor

    session = session if session is not None else new_enhancement_session(text)
    ids = session.candidate_ids
    slots = {candidate_id: index for index, candidate_id in enumerate(ids)}
    pending = session.start_initial_batch() if pending is None else pending
    if not pending:
        return []

    def event(request_id, state, value):
        if on_event is not None:
            on_event(request_id, state, value)
            return
        index = slots[request_id.candidate_id]
        if state in ("cached", "success"):
            if on_ready:
                on_ready(index, value, state == "cached")
        elif state == "streaming":
            if on_progress:
                on_progress(index, value)
        elif state == "started":
            return
        elif on_failure:
            on_failure(index, "timeout" if state == "timeout" else "error")
        elif on_ready:
            on_ready(index, "", False)

    def generate(job):
        return run_enhancement_worker(session, job, stage="candidate_initial", on_event=event)

    with ThreadPoolExecutor(max_workers=2) as opencode_pool, ThreadPoolExecutor(max_workers=len(pending)) as pool:
        futures = [
            (opencode_pool if job.settings.model.partition(":")[0] == "opencode" else pool).submit(generate, job)
            for job in pending
        ]
        results = [future.result() for future in futures]
    return [result for result in results if result]


def _paste(text: str) -> None:
    set_clipboard_text(text)
    time.sleep(0.1)
    tap_ctrl(VK_V)


class _GuiThreadInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("flags", wintypes.DWORD)] + [
        (name, wintypes.HWND) for name in ("active", "focus", "capture", "menu", "move", "caret")
    ] + [("rect", wintypes.RECT)]


user32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GuiThreadInfo)]
user32.GetGUIThreadInfo.restype = wintypes.BOOL
user32.GetClipboardSequenceNumber.argtypes = []
user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.ClientToScreen.restype = wintypes.BOOL


_selection_lock = threading.Lock()
undo_state = UndoState()
_undo_editor = None if sys.platform != "win32" else False


def _selection_target():
    info = _GuiThreadInfo(size=ctypes.sizeof(_GuiThreadInfo))
    foreground = user32.GetForegroundWindow()
    if not foreground or _is_own_hwnd(foreground) or not user32.GetGUIThreadInfo(0, ctypes.byref(info)):
        return None
    if info.active == foreground and info.focus and user32.GetForegroundWindow() == foreground:
        return foreground, info.focus
    return None


class _VoiceEditorWatch:
    """Observe focus only while a candidate transcript can be appended."""

    def __init__(self, foreground, editor):
        self.foreground, self.editor = foreground, editor
        self.lost = False
        self.hooks = []
        self.callback = WINEVENTPROC(self._event)
        # Out-of-context events arrive through the owning Qt thread's queue.
        events = (0x0003, 0x8005) if editor else (0x0003,)  # foreground, object focus
        for event in events:
            hook = user32.SetWinEventHook(event, event, None, self.callback, 0, 0, 0)
            if not hook:
                self.close()
                break
            self.hooks.append(hook)

    def _event(self, _hook, event, hwnd, _object, _child, _thread, _time):
        if event == 0x0003:
            self.lost |= hwnd != self.foreground
        elif self.editor and hwnd and (hwnd in self.editor or user32.IsChild(self.editor[0], hwnd)):
            # Browser fields can share the HWND. A focus event in the origin
            # invalidates the attachment even if focus later returns to it.
            self.lost = True

    def valid(self):
        return (bool(self.hooks) and not self.lost and user32.GetForegroundWindow() == self.foreground
                and (self.editor is None or _selection_target() == self.editor))

    def close(self):
        for hook in self.hooks:
            user32.UnhookWinEvent(hook)
        self.hooks.clear()


def _watch_voice_editor(source, target=None):
    return _VoiceEditorWatch(source, target)


def _return_to_editor(target, *, source=None):
    """Return focus from our own UI only. A focused frame is not a focused editor."""
    if not target:
        return False
    try:
        origin = {"source": source} if source is not None else {}
        if _is_own_hwnd(user32.GetForegroundWindow()) and _restore_focus(target[0], own_only=True, **origin):
            _restore_editor_input(target)
        return _selection_target() == target
    except Exception as exc:
        log(f"web restore editor: {type(exc).__name__}")
        return False


def _restore_editor_input(target):
    """Restore the captured child only when its editor frame has reclaimed focus."""
    if not target:
        return
    editor, control = target
    frame_focus = (editor, editor)
    if control == editor or _selection_target() != frame_focus or not user32.IsChild(editor, control):
        return
    thread = user32.GetWindowThreadProcessId(editor, None)
    if not thread or user32.GetWindowThreadProcessId(control, None) != thread:
        return
    caller = threading.get_native_id()
    if not user32.AttachThreadInput(caller, thread, True):
        return
    try:
        if _selection_target() == frame_focus and user32.IsChild(editor, control):
            user32.SetFocus(control)
    finally:
        user32.AttachThreadInput(caller, thread, False)


def _selection_anchor(target):
    if target:
        info = _GuiThreadInfo(size=ctypes.sizeof(_GuiThreadInfo))
        if (user32.GetGUIThreadInfo(0, ctypes.byref(info)) and (info.active, info.focus) == target
                and info.caret):
            point = wintypes.POINT(info.rect.left, info.rect.bottom)
            if user32.ClientToScreen(info.caret, ctypes.byref(point)):
                return point.x, point.y
    return _cursor_pos()


# Chromium/Electron editors (Codex, browsers) write the clipboard from their browser process; under
# load that took longer than the former fixed 0.28 s. Wait for the change, return as soon as it lands.
COPY_WAIT_SECONDS = 0.9
COPY_POLL_SECONDS = 0.02
_copy_now = time.monotonic
_copy_pause = time.sleep
# Text-free description of the last selection read, for the log when a read fails.
_last_read = {}


def _await_copy(sequence):
    deadline = _copy_now() + COPY_WAIT_SECONDS
    while True:
        _copy_pause(COPY_POLL_SECONDS)
        current = user32.GetClipboardSequenceNumber()
        if current != sequence or _copy_now() >= deadline:
            return current


def _copy_current_selection(target, *, retry=False):
    _last_read.clear()
    if target is None or _selection_target() != target:
        _last_read["copy"] = "target changed before copy"
        return None
    started = _copy_now()
    sequence = user32.GetClipboardSequenceNumber()
    tap_ctrl(VK_C)
    copied = _await_copy(sequence)
    attempts = 1
    if retry and copied == sequence and _selection_target() == target and not _shortcut_modifiers_held():
        # The editor can still be processing the trigger's queued input.
        tap_ctrl(VK_C)
        copied = _await_copy(sequence)
        attempts = 2
    _last_read["copy_ms"] = round((_copy_now() - started) * 1000)
    _last_read["attempts"] = attempts
    if copied == sequence:
        _last_read["copy"] = "clipboard unchanged"
        return None
    if _selection_target() != target:
        _last_read["copy"] = "focus moved during copy"
        return None
    value = get_clipboard_text()
    if user32.GetClipboardSequenceNumber() != copied:
        _last_read["copy"] = "clipboard changed again"
        return None
    _last_read["copy"] = "ok" if value and value.strip() else "copied nothing"
    return value


def _uia_selected_text(target, *, single=False, stamp_only=False, snapshot=False,
                       editor=None, select_all=None, is_live=None):
    """Read the selection of the focused field through UI Automation, never via the clipboard.

    Used for capture fallback and for read-only Replace checks. The field must have focus in the
    target's own process and must not be a password field. Returns None on any doubt.
    """
    if not UIA_OK or target is None:
        _last_read["uia"] = "unavailable"
        return None
    try:
        with auto.UIAutomationInitializerInThread(debug=False):
            node = auto.GetFocusedControl()
            if node is None:
                _last_read["uia"] = "no focused element"
                return None
            # The element must belong to the target window's process or, for hosted web content
            # (WebView2), to the process of the focused child window inside it.
            pids = set()
            for hwnd in target[:2]:
                pid = wintypes.DWORD()
                if user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
                    pids.add(pid.value)
            if node.ProcessId not in pids:
                _last_read["uia"] = "focus in another process"
                return None
            if node.IsPassword is not False or node.HasKeyboardFocus is not True:
                _last_read["uia"] = "unverified field"
                return None
            if snapshot and (node.ControlTypeName not in ("EditControl", "DocumentControl")
                             or node.IsEnabled is not True or node.IsOffscreen is not False):
                _last_read["uia"] = "unverified editor"
                return None
            identity = tuple(node.GetRuntimeId() or ()) if snapshot else ()
            if snapshot and (not identity or (editor is not None and identity != editor)):
                _last_read["uia"] = "editor changed"
                return None
            value = node.GetPattern(auto.PatternId.ValuePattern)
            if value is not None and value.IsReadOnly is not False:
                _last_read["uia"] = "read-only field"
                return None
            pattern = node.GetPattern(auto.PatternId.TextPattern)
            if not pattern:
                _last_read["uia"] = "no text pattern"
                return None
            ranges = pattern.GetSelection() or []
            if (single or stamp_only or snapshot) and len(ranges) != 1:
                _last_read["uia"] = "ambiguous selection"
                return None
            if value is None and (not 1 <= len(ranges) <= 8 or not all(
                    r.GetAttributeValue(auto.TextAttributeId.IsReadOnlyAttribute) is False for r in ranges)):
                _last_read["uia"] = "unverified text range"
                return None
            if (node.IsPassword is not False or (value is not None and value.IsReadOnly is not False)
                    or node.HasKeyboardFocus is not True or _selection_target() != target):
                _last_read["uia"] = "field changed"
                return None
            if snapshot:
                return _uia_selection_snapshot(node, pattern, ranges[0], value, identity, target,
                                               select_all=select_all, is_live=is_live)
            if stamp_only:
                # Match the element and visible range without reading surrounding text.
                identity = tuple(node.GetRuntimeId() or ())
                bounds = _uia_selection_bounds(ranges[0])
                if (not identity or not bounds or node.IsPassword is not False
                        or node.HasKeyboardFocus is not True or _selection_target() != target):
                    return None
                return node.ProcessId, identity, bounds
            text = "".join(r.GetText(MAX_CHARS + 1) for r in ranges)
            if node.HasKeyboardFocus is not True:
                _last_read["uia"] = "focus moved"
                return None
    except Exception as exc:
        _last_read["uia"] = type(exc).__name__
        return None
    if _selection_target() != target:
        _last_read["uia"] = "focus moved"
        return None
    _last_read["uia"] = "ok" if text.strip() else "empty selection"
    return text if text.strip() else None


def _uia_selection_bounds(text_range):
    return tuple((r.left, r.top, r.right, r.bottom) for r in text_range.GetBoundingRectangles()
                 if r.right > r.left and r.bottom > r.top)


def _uia_compare_ranges(left, right):
    return bool(left.textRange.Compare(right.textRange))


def _uia_compare_endpoints(left, start, right, end):
    # The bundled uiautomation wrapper passes a Python TextRange in this COM slot.
    return left.textRange.CompareEndpoints(start, right.textRange, end)


def _uia_select_edit_range(node, pattern, value, caret, identity, is_current):
    """Select once, then verify the exact field when its provider publishes the selection."""
    start, end = auto.TextPatternRangeEndpoint.Start, auto.TextPatternRangeEndpoint.End
    pid = node.ProcessId

    def owned_by_edit(text_range):
        # Some browser textboxes expose their ranges through a direct TextControl child.
        return range_owned_by_edit(text_range, pid, identity, allow_direct_text=True)

    if not is_current():
        return None
    whole = pattern.DocumentRange
    if (not owned_by_edit(whole) or _uia_compare_endpoints(whole, start, whole, end) >= 0
            or not is_current()):
        return None
    original_text = value.Value
    if (not isinstance(original_text, str) or not original_text.strip() or "\0" in original_text
            or len(utf16(original_text)) > MAX_CHARS * 2):
        return None
    # Leave room for the virtual LF and a truncation sentinel, measured in UTF-16 units.
    limit = MAX_CHARS + 2
    document = whole.GetText(limit)
    current = pattern.GetSelection() or []
    if (not matches_value_document(document, original_text) or len(current) != 1
            or not _uia_compare_ranges(current[0], caret) or value.Value != original_text
            or not is_current() or not whole.Select(waitTime=0)):
        return None

    deadline = time.monotonic() + 0.10
    while time.monotonic() < deadline and is_current():
        selected = pattern.GetSelection() or []
        if len(selected) != 1 or time.monotonic() >= deadline or not is_current():
            return None
        chosen = selected[0]
        if not _uia_compare_ranges(chosen, caret):
            # Chromium can place the selection endpoint on either side of the
            # document endpoint. A shorter range may only omit a virtual LF.
            fresh_whole = pattern.DocumentRange
            if (not owned_by_edit(chosen) or not owned_by_edit(fresh_whole)
                    or _uia_compare_endpoints(chosen, start, fresh_whole, start) != 0
                    or _uia_compare_endpoints(chosen, start, chosen, end) >= 0
                    or (document == original_text and _uia_compare_endpoints(chosen, end, fresh_whole, end) < 0)
                    or not is_current() or fresh_whole.GetText(limit) != document
                    or chosen.GetText(limit) != original_text or value.Value != original_text or not is_current()):
                return None
            return chosen, original_text
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        time.sleep(min(.01, remaining))
    return None


def _uia_selection_snapshot(node, pattern, text_range, value, identity, target, *,
                            select_all=None, is_live=None):
    """Distinguish a proven caret from a nonempty or unverified UIA selection."""
    pid = node.ProcessId

    def same_editor():
        if _selection_target() != target:
            return False
        focused = auto.GetFocusedControl()
        return (focused is not None and focused.ProcessId == pid
                and tuple(focused.GetRuntimeId() or ()) == identity
                and focused.ControlTypeName == node.ControlTypeName
                and focused.HasKeyboardFocus is True and focused.IsPassword is False
                and focused.IsEnabled is True and focused.IsOffscreen is False
                and (value is None or value.IsReadOnly is False)
                and _selection_target() == target)

    start, end = auto.TextPatternRangeEndpoint.Start, auto.TextPatternRangeEndpoint.End
    span = _uia_compare_endpoints(text_range, start, text_range, end)
    if span > 0:
        return None
    collapsed = span == 0
    bounds = _uia_selection_bounds(text_range)
    selected_field_text = None
    if select_all is not None:
        # The desktop or browser document also has a DocumentRange. Only use
        # the range owned by this exact, writable Edit element.
        if (not collapsed or (pid, identity, bounds) != select_all
                or node.ControlTypeName != "EditControl" or value is None
                or not pattern.SupportedTextSelection):
            return None
        selected = _uia_select_edit_range(node, pattern, value, text_range, identity,
                                          lambda: is_live() and same_editor())
        if selected is None:
            return None
        text_range, selected_field_text = selected
        collapsed = False
        bounds = _uia_selection_bounds(text_range)

    if not collapsed and not bounds:
        return None
    text = "" if collapsed else text_range.GetText(MAX_CHARS + 1)
    if not collapsed and not text:
        # A provider can publish the range before its text is available. Retry
        # only that exact range, in the same focused editor, without simulating input.
        current = pattern.GetSelection() or []
        if len(current) != 1 or not _uia_compare_ranges(current[0], text_range) or not same_editor():
            return None
        text = current[0].GetText(MAX_CHARS + 1)
        if not text:
            return None
    current = pattern.GetSelection() or []
    if (len(current) != 1 or not _uia_compare_ranges(current[0], text_range) or not same_editor()
            or (selected_field_text is not None and text != selected_field_text)):
        return None
    return text, (pid, identity, bounds)


def _read_selection(target, *, retry=False, validate_editor=None):
    """Read supported Win32 text controls directly."""
    if _native_edit(target):
        _last_read.clear()
        try:
            state = _replacement_editor().read(target)
            if state is not None:
                _last_read["edit"] = "direct selection"
                return state.selected_text()
        except Exception as exc:
            _last_read["edit"] = type(exc).__name__
        # Never send a shortcut to a field which failed native verification.
        _last_read.setdefault("edit", "unverified field")
        return None
    captured = _copy_current_selection(target, retry=True) if retry else _copy_current_selection(target)
    if captured and captured.strip():
        return captured
    # The copy can wait up to 900 ms. An unchanged HWND says nothing about
    # which DOM element has focus by the time we reach the UIA fallback.
    if validate_editor is not None and not validate_editor():
        _last_read["uia"] = "editor changed during copy"
        return None
    uia = _uia_selected_text(target)
    if uia:
        log(f"selection read through UI Automation ({_proc_name_of(target[0])}; copy: {_last_read.get('copy')})")
    return uia or captured


def _log_read_failure(target):
    scope = _last_read.get("scope")
    if scope:
        log(f"selection read failed: {scope}")
        return
    app = _proc_name_of(target[0]) if target else "?"
    details = ", ".join(f"{key}={value}" for key, value in _last_read.items())
    log(f"selection read failed: app={app} | {details}")


def _replacement_editor():
    global _undo_editor
    if _undo_editor is False:
        from windows_edit import WindowsEdit
        _undo_editor = WindowsEdit(user32, kernel32, _selection_target)
    return _undo_editor


def _uia_replacement_editor():
    return UIAEdit(auto, user32, _selection_target, restore_rich=_restore_rich_range) if UIA_OK else None


def _replacement_reader(plan):
    return _uia_replacement_editor() if plan.identity[0] in UIA_BACKENDS else _replacement_editor()


def _rich_capsule_selection(target, editor, *, caret=None, is_live=None):
    reader = _uia_replacement_editor()
    if reader is None:
        return False, None
    try:
        handled, result = reader.capsule_selection(target, editor, caret=caret, is_live=is_live)
    except Exception:
        family, _ = reader.failure
        log(f"writeback stage=capsule family={family} code=local_error")
        return True, None
    if handled and result is None:
        family, reason = reader.failure
        log(f"writeback stage=capsule family={family} code={reason}")
    return handled, (*result, False) if result is not None else None


def continuation_selection(target, *, editor=None):
    """Read a verified writable selection without simulated input or clipboard fallback."""
    if target is None or _selection_target() != target:
        return None
    if _native_edit(target):
        state = _replacement_editor().read(target, selection_only=True)
        if state is None:
            return None
        text = state.selected_text()
        if text is None and state.selection[0] != state.selection[1]:
            return None
        return (text or "", state.stamp(), True)
    handled, result = _rich_capsule_selection(target, editor)
    if handled:
        return result
    result = _uia_selected_text(target, snapshot=True, editor=editor)
    return (*result, False) if result is not None else None


def continuation_field(target, *, editor=None):
    """Read the current writable field only for the explicit Continue action."""
    if target is None or _selection_target() != target:
        return None
    if _native_edit(target):
        return _replacement_editor().read(target)
    reader = _uia_replacement_editor()
    if reader is None:
        return None
    try:
        state = reader.read_continuation(target, editor)
    except Exception:
        family, _ = reader.failure
        log(f"continuation_selection family={family} code=local_error")
        return None
    if state is None:
        family, reason = reader.failure
        log(f"continuation_selection family={family} code={reason}")
    return state


def select_current_field(target, editor, caret, *, is_live):
    """Select only the explicitly authorized field. A failed operation is never retried."""
    if caret is None or caret[0] != "" or _selection_target() != target:
        return None
    if caret[2]:
        if not _native_edit(target):
            return None
        state = _replacement_editor().select_all(target, caret[1], is_live=is_live)
        if state is not None:
            text = state.selected_text()
            if text:
                return text, state.stamp(), True
        return None
    if _native_edit(target):
        return None
    handled, result = _rich_capsule_selection(target, editor, caret=caret[1], is_live=is_live)
    if handled:
        return result
    result = _uia_selected_text(target, snapshot=True, editor=editor, select_all=caret[1], is_live=is_live)
    return (*result, False) if result is not None else None


def _prepare_undo(target, draft, chosen):
    try:
        editor = _replacement_editor() if _native_edit(target) else None
        return Replacement.prepare(editor.read(target), draft, edit_line_endings(chosen)) if editor else None
    except Exception:
        log("writeback stage=prepare code=local_error")
        return None


# After the single write, read the same editor back for a bounded window. Retries stay manual.
PASTE_READBACK_SECONDS = 1.0
PASTE_READBACK_POLL = 0.05
_readback_now = time.monotonic
_readback_pause = time.sleep


def _confirm_undo(target, plan, *, unchanged_selection=None):
    """Classify the write by independent readback and provide a safe failure reason.

    verified: the readback matches the replacement (returns as soon as it does).
    unchanged: every read succeeded, the same control kept focus, and at the end of the window
    the text and selection are exactly as they were before the paste.
    inconclusive: no readback (plan is None), a read failed, the target changed, or the final
    state is neither the replacement nor the original.
    """
    if plan is None:
        return "inconclusive", None, "readback_unavailable"
    try:
        editor = _replacement_reader(plan)
        scoped_uia = plan.identity[0] in UIA_BACKENDS
        deadline = _readback_now() + PASTE_READBACK_SECONDS
        while True:
            _readback_pause(max(0.0, min(PASTE_READBACK_POLL, deadline - _readback_now())))
            actual, state = (editor.read_after(target, plan.identity) if scoped_uia else
                             (target, editor.read(target, identity=plan.identity)))
            if state is None or _selection_target() != actual:
                return "inconclusive", None, "readback_unavailable"
            if plan.identity[0] == UIA_RANGE and plan.matches_after(state):
                # Text readback proves the replacement, but a plain-text
                # operation cannot undo it while preserving any inline markup.
                return "verified", None, None
            token = undo_state.confirm(actual, plan, state)
            if token:
                return "verified", token, None
            if _readback_now() >= deadline:
                if (plan.matches_before(state)
                        or (unchanged_selection is not None and state.selection == unchanged_selection
                            and fingerprint(state.text) == plan.original_hash)):
                    return "unchanged", None, "unchanged"
                return "inconclusive", None, "readback_mismatch"
    except Exception:
        log("writeback stage=readback code=local_error")
    return "inconclusive", None, "readback_unavailable"


def undo_optimization(token):
    global _aoi_undo
    with _selection_lock:
        try:
            result = undo_state.undo(token, _replacement_reader)
        except Exception:
            log("writeback stage=undo code=local_error")
            result = "undo_refused"
        log(f"writeback stage=undo code={result}")
        evidence = _aoi_undo if _aoi_undo and _aoi_undo[0] == token else None
        if evidence:
            _aoi_undo = None
    if evidence:
        aoi_evidence.submit(replace(evidence[1], source_id=evidence[1].source_id+":undo", occurred=now(),
                                    selected=None, candidates=(), signal="rejected", action="undo", outcome=result))
    _ui_post(("undo_result", token, result))


def copy_undo_original(token):
    try:
        with _selection_lock:
            copied = undo_state.copy_original(token, set_clipboard_text)
        show_toast(tr("undo_original_copied" if copied else "undo_expired"), "ok" if copied else "warn")
    except Exception:
        show_toast(tr("clipboard_error"), "warn")


# kind: (string when the clipboard check confirmed the result, string otherwise, tone)
OUTCOME_TOASTS = {
    "verified": ("outcome_verified", "outcome_verified", "ok"),
    "not_replaced": ("outcome_not_replaced_copied", "outcome_not_replaced", "warn"),
    "unconfirmed": ("outcome_unconfirmed", "outcome_unconfirmed", "info"),
    "copy_only": ("outcome_copy_only", "outcome_copy_only_not_copied", "warn"),
    "paste_error": ("outcome_paste_error_copied", "outcome_paste_error", "err"),
}


def outcome_level(kind):
    return OUTCOME_TOASTS[kind][2]


def outcome_message(kind, app, copied=False, reason=None):
    """Say "Result copied" only when the clipboard check returned True at report time."""
    if reason is not None:
        action = "writeback_clipboard_retained" if copied else "writeback_copy_recovery"
        return f"{tr('writeback_' + reason)} {tr(action)}"
    copied_key, other_key, _ = OUTCOME_TOASTS[kind]
    return tr(copied_key if copied else other_key, app=app or tr("app_unknown"))


def _clipboard_holds(text) -> bool:
    try:
        return get_clipboard_text() == text
    except Exception:
        return False


def _report_outcome(kind, app, token=None, copied=False, *, choice=None, reason=None) -> None:
    """Post a Replace outcome. Offer Undo only with its independent readback token."""
    if _ui_sink is not None:
        event = ("replace_outcome", kind, app, token, copied)
        if reason is not None:
            _ui_post((*event, choice, reason))
        else:
            _ui_post(event if choice is None else (*event, choice))
    else:
        show_toast(outcome_message(kind, app, copied, reason), outcome_level(kind))


# Readback classification -> the outcome stored with the History entry.
HISTORY_OUTCOMES = {"verified": "verified", "unchanged": "not_replaced", "inconclusive": "unconfirmed"}

# Readback classification -> the action outcome AOI records on the evidence event (PO 2.4 baseline).
# Only "verified_paste" means the user's text was replaced. "not_replaced" (the paste was sent but
# the editor still holds the original) is new with the replace-recovery work and must never be read
# as adoption. Refused replacements and interrupted operations both finalize as "error".
AOI_OUTCOMES = {"verified": "verified_paste", "unchanged": "not_replaced", "inconclusive": "paste_unconfirmed"}


def _native_edit(target):
    return bool(target and native_edit_class(user32, target[1]))


def _writeback_focus_reason(target):
    current = _selection_target()
    return ("editor_changed" if current and target and current != target and current[0] == target[0]
            else "window_unavailable")


def _writeback_backend(identity):
    return identity[0] if identity[0] in UIA_BACKENDS else "win32"


class _SelectionGuard:
    """Bind a choice to one occurrence without retaining the surrounding text."""

    def __init__(self, target, gate, state):
        self.target = target
        self.gate = gate.gate if isinstance(gate, _SelectionGuard) else gate
        self.original = state.stamp() if state and state.selection[0] < state.selection[1] else None

    def __call__(self):
        return self.failure_reason() is None

    @property
    def editor_limits_unknown(self):
        return self.original is not None and self.original[0][0] in (UIA_VALUE, UIA_RICH)

    def failure_reason(self):
        if _selection_target() != self.target:
            return _writeback_focus_reason(self.target)
        if self.original is None:
            return "scope_unverified"
        state = _writeback_state(self.target, identity=self.original[0])
        if state is None:
            if _selection_target() != self.target:
                return _writeback_focus_reason(self.target)
            if self.original[0][0] in UIA_BACKENDS:
                editor = _uia_replacement_editor()
                if editor is None or not editor.has_focus(self.target, self.original[0]):
                    return "editor_changed"
            return "selection_changed"
        _, span, digest = state.stamp()
        if digest != self.original[2]:
            return "content_changed"
        if span != self.original[1] or (self.gate is not None and not self.gate()):
            return "selection_changed"
        return None


def _writeback_state(target, *, identity=None, capture=False):
    if not target or _selection_target() != target:
        return None
    native = _native_edit(target)
    editor = None
    try:
        editor = _replacement_editor() if native else _uia_replacement_editor()
        state = editor.read(target, identity=identity) if editor else None
    except Exception:
        log("writeback stage=bind code=local_error")
        state = None
    if capture and editor and not native and state is None:
        family, reason = editor.failure
        detail = f"family={family} code={reason}"
        log(f"writeback stage=capture {detail}")
        if family == "group" or reason in ("protected", "unavailable", "composition", "range_unverified"):
            _last_read["scope"] = detail
    return state


def _bind_selection(target, gate, *, draft=None):
    if not target or (isinstance(gate, _SelectionGuard) and gate.target == target):
        return gate
    state = _writeback_state(target)
    if draft is not None and state and state.selected_text() != draft:
        state = None
    _log_writeback_capture(state)
    return _SelectionGuard(target, gate, state)


def _capture_selection(target, *, retry=False, validate_editor=None, before_fallback=None):
    _last_read.clear()
    state = _writeback_state(target, capture=True)
    if target:
        _log_writeback_capture(state)
    if state is not None:
        return state.selected_text(), _SelectionGuard(target, validate_editor, state)
    if _last_read.get("scope"):
        return None, _SelectionGuard(target, validate_editor, None)
    if before_fallback is not None:
        before_fallback()
    text = _read_selection(target, retry=retry, validate_editor=validate_editor)
    # A generic capture can still generate a candidate. It cannot establish a
    # writeback binding retrospectively after focus or selection may have moved.
    return text, _SelectionGuard(target, validate_editor, None) if target else validate_editor


def _log_writeback_capture(state):
    if state is None:
        log("writeback stage=capture code=scope_unverified")
    else:
        log(f"writeback stage=capture editor={_writeback_backend(state.identity)} code=bound")


@contextmanager
def _paste_transaction(text, check):
    transaction = WindowsPaste(user32, kernel32, log=log)
    with transaction.stage(text, check) as staged:
        if staged is None and transaction.failure:
            raise ClipboardStageError(transaction.failure)
        yield staged


def _restore_rich_range(editor, target, plan, is_live):
    """Undo only the previously verified change, using one exact inverse edit."""
    def permitted():
        return is_live() and not _shortcut_modifiers_held()

    def restored():
        end = plan.replacement_span[0] if plan.append else plan.original_selection[1]
        deadline = _readback_now() + PASTE_READBACK_SECONDS
        while is_live():
            _readback_pause(max(0.0, min(PASTE_READBACK_POLL, deadline - _readback_now())))
            actual, state = editor.read_after(target, plan.identity)
            if actual != _selection_target() or state is None:
                return False
            if plan.matches_restored(state, end):
                return True
            if (fingerprint(state.text) != plan.result_hash or state.selection != plan.replacement_span
                    or _readback_now() >= deadline):
                return False
        return False

    with editor.position_rich(target, plan, is_live=permitted, inverse=True) as position:
        if position is None or not position.check():
            return False
        if plan.append:
            if not editor.has_focus(target, plan.identity) or _selection_target() != target or not permitted():
                return False
            position.sent = True
            try:
                user32.keybd_event(VK_DELETE, 0, 0, 0)
                user32.keybd_event(VK_DELETE, 0, KEYEVENTF_KEYUP, 0)
            except Exception:
                log("writeback stage=undo code=delivery_uncertain")
            return restored()
        with _paste_transaction(plan.original, position.check) as staged:
            if (staged is None or not position.check() or not editor.has_focus(target, plan.identity)
                    or not staged.owned() or _selection_target() != target or not permitted()):
                return False
            staged.commit()
            position.sent = True
            try:
                tap_ctrl(VK_V)
            except Exception:
                log("writeback stage=undo code=delivery_uncertain")
            if restored():
                staged.restore_on_exit()
                return True
            return False


def _apply_choice(draft: str, chosen: str, target=None, *, aoi=None, validate_editor=None,
                  report_outcome=None, continuation=None, selection_guard=None, selection_append=False) -> bool:
    """Replace at most once. Failure to confirm never authorizes a copy."""
    global _aoi_undo
    app = _target_app(target)
    outcome = "error"
    report = report_outcome or _report_outcome
    stage, backend = "validate", "unresolved"
    insertion = selection_append or continuation is not None
    sent = False
    bound = selection_guard or validate_editor
    stamp = bound.original if isinstance(bound, _SelectionGuard) and target == bound.target else None
    if stamp:
        backend = _writeback_backend(stamp[0])

    def current():
        return (target is not None and _selection_target() == target
                and (validate_editor is None or validate_editor()) and _selection_target() == target)

    def notify(kind, token=None, *, copied=False, reason=None):
        if kind == "verified":
            report(kind, app, token)
        elif continuation is not None and reason not in CLIPBOARD_REFUSALS:
            report(kind, app, copied=copied)
        else:
            report(kind, app, copied=copied, reason=reason)

    def selection_failure():
        if target != _selection_target():
            return _writeback_focus_reason(target)
        if isinstance(bound, _SelectionGuard):
            return bound.failure_reason() or "selection_changed"
        return "selection_changed" if continuation is not None else "scope_unverified"

    def refuse(kind="copy_only", *, reason=None):
        reason = reason or selection_failure()
        log(f"writeback stage={stage} editor={backend} code={reason}")
        notify(kind, reason=reason)
        return False

    try:
        with _selection_lock:
            if not target or not draft or not chosen or "\0" in chosen or not current():
                return refuse()
            native = _native_edit(target)
            backend = "win32" if native else "uia"
            stage = "prepare"
            if continuation is not None:
                if (not native and continuation.identity[0] not in (UIA_VALUE, UIA_RICH)
                        or draft != continuation.text or not chosen.startswith(draft)):
                    return refuse()
                state = _writeback_state(target, identity=continuation.identity)
                if state != continuation:
                    return refuse()
                suffix = chosen[len(draft):]
                if native:
                    suffix = edit_line_endings(suffix)
                if len(draft) + len(suffix) > min(MAX_CHARS, 12000):
                    return refuse("append_blocked", reason="capacity")
                plan = Replacement.prepare_append(state, suffix)
            elif selection_append:
                if not stamp or stamp[0][0] == UIA_RANGE or not bound():
                    return refuse()
                state = _writeback_state(target, identity=stamp[0])
                suffix = edit_line_endings(chosen) if native else chosen
                if state is not None and len(state.text) + len(suffix) > min(MAX_CHARS, 12000):
                    return refuse("append_blocked", reason="capacity")
                plan = Replacement.prepare_selection_append(state, draft, suffix,
                    caret_at_field_end=bool(state and state.identity[0] == UIA_VALUE))
            elif native:
                plan = _prepare_undo(target, draft, chosen)
            else:
                state = _writeback_state(target, identity=stamp[0]) if stamp else None
                plan = Replacement.prepare(state, draft, chosen,
                                           caret_at_field_end=bool(state and state.identity[0] == UIA_VALUE))
            if (plan is None or (stamp and stamp != (plan.identity, plan.original_selection, plan.original_hash))
                    or not current()):
                return refuse()
            backend = _writeback_backend(plan.identity)
            log(f"writeback stage=prepare editor={backend} code=bound")
            if backend not in PASTE_BACKENDS:
                log(f"writeback stage=clipboard editor={backend} code=unused")
            stage = "write"
            copied = False
            if native:
                try:
                    if not _replacement_editor().apply(target, plan, is_live=current):
                        return refuse()
                except EditCapacityExceeded:
                    return refuse("append_blocked" if insertion and report_outcome is not None else "copy_only",
                                  reason="capacity")
            elif plan.identity[0] == UIA_VALUE:
                try:
                    sent = _uia_replacement_editor().apply(target, plan, is_live=current)
                except EditCapacityExceeded:
                    return refuse("append_blocked" if insertion else "copy_only", reason="capacity")
                if not sent:
                    return refuse()
                if sent == "uncertain":
                    log("writeback stage=write editor=uia code=provider_uncertain")
            else:
                stage = "clipboard"
                editor = _uia_replacement_editor()
                rich = backend == UIA_RICH
                clipboard_failure = None
                position = (editor.position_rich(target, plan, is_live=lambda: current() and not _shortcut_modifiers_held())
                            if rich else nullcontext())
                with position as placed:
                    if rich and placed is None:
                        return refuse()

                    def still_bound():
                        if placed is not None:
                            return placed.check()
                        return current() and plan.matches_before(_writeback_state(target, identity=plan.identity))

                    with _paste_transaction(plan.replacement, still_bound) as staged:
                        eligible = (staged is not None and editor.has_focus(target, plan.identity)
                                    and still_bound())
                        if eligible and not staged.owned():
                            clipboard_failure = staged.failure or "clipboard_changed"
                        elif (eligible and _selection_target() == target
                              and (not rich or not _shortcut_modifiers_held())):
                            # The paste may be queued even if input delivery throws.
                            # Restoring while it is queued could paste unrelated text.
                            staged.commit()
                            sent = True
                            if placed is not None:
                                placed.sent = True
                            delivery_uncertain = False
                            try:
                                tap_ctrl(VK_V)
                            except Exception:
                                delivery_uncertain = True
                                log("writeback stage=write editor=uia code=delivery_uncertain")
                            log(f"writeback stage=write editor={backend} code=sent")
                            undo_state.clear()
                            stage = "readback"
                            unchanged = (plan.replacement_span[0],) * 2 if rich and plan.append else None
                            readback, token, reason = _confirm_undo(target, plan, unchanged_selection=unchanged)
                            if rich and delivery_uncertain and readback == "unchanged":
                                readback, reason = "inconclusive", "readback_unavailable"
                            if selection_append and readback == "inconclusive" and staged.owned():
                                reason = "clipboard_staged"
                            if rich and (readback == "verified" or (selection_append and readback == "unchanged")):
                                staged.restore_on_exit()
                            # Export only a still-owned committed candidate on a proven unchanged editor.
                            elif readback == "unchanged" and not selection_append and still_bound() and staged.committed:
                                copied = staged.owned()
                                if not copied and staged.failure:
                                    reason = staged.failure
                                    log(f"writeback stage=clipboard editor={backend} code={reason}")
                if not sent:
                    return refuse(reason=clipboard_failure)
            if backend not in PASTE_BACKENDS:
                log(f"writeback stage=write editor={backend} code=sent")
                undo_state.clear()
                stage = "readback"
                if native and selection_append:
                    readback, token, reason = _confirm_undo(target, plan, unchanged_selection=(plan.replacement_span[0],) * 2)
                else:
                    readback, token, reason = _confirm_undo(target, plan)
            outcome = AOI_OUTCOMES.get(readback, "paste_unconfirmed")
            _aoi_undo = (token, aoi) if aoi and token else None
            if token:
                log(f"writeback stage=undo editor={backend} code=prepared")
                expiry = threading.Timer(undo_state.lifetime, undo_state.clear, args=(token,))
                expiry.daemon = True
                expiry.start()
        # Unsuccessful and unconfirmed results stay in History, marked so they never count as successes.
        stage = "finish"
        if not insertion:
            record_history(draft, chosen, outcome=HISTORY_OUTCOMES.get(readback, "unconfirmed"))
        if readback == "verified":
            log(f"writeback stage=readback editor={backend} code=verified")
            notify("verified", token)
        elif readback == "unchanged":
            log(f"writeback stage=readback editor={backend} code=unchanged")
            notify("not_replaced", copied=copied, reason=reason)
        else:
            log(f"writeback stage=readback editor={backend} code={reason}")
            notify("unconfirmed", reason=reason)
        return True
    except ClipboardStageError as exc:
        if sent:
            return refuse("unconfirmed", reason="readback_unavailable")
        return refuse(reason=exc.reason)
    except Exception:
        outcome = "error"
        log(f"writeback stage={stage} editor={backend} code=local_error")
        notify("paste_error", reason="write_error")
        return False
    finally:
        if aoi is not None:
            # The event was written before the paste happened, so its outcome has to be
            # completed here: a verified paste and a failed one are different facts.
            aoi_evidence.finalize(aoi.namespace, aoi.source_id, outcome)


def _admit_draft(draft) -> bool:
    """Reject empty, too short and oversized drafts with the existing toasts."""
    if not draft.strip():
        log("no selection / empty clipboard")
        show_toast(tr("nothing_selected"), "warn")
        return False
    if len(draft.strip()) < SEED_MIN_CHARS:
        log(f"draft too short even as a seed ({len(draft)})")
        show_toast(tr("too_short", count=SEED_MIN_CHARS), "warn")
        return False
    if len(draft) > MAX_CHARS:
        log(f"skipped oversized draft ({len(draft)} chars)")
        show_toast(tr("too_long", count=MAX_CHARS), "warn")
        return False
    return True


def _run_request(draft, anchor, request, target, *, source=None, t_start=None, validate_editor=None, portrait_author=False):
    """Open the picker and generate candidates for a draft the user has committed to."""
    t_start = time.time() if t_start is None else t_start
    qt = _ui_sink is not None
    validate_editor = _bind_selection(target, validate_editor, draft=draft)
    if not PICKER_ENABLED and not qt:
        _apply_choice(draft, optimize_text(draft), target, validate_editor=validate_editor)
        return

    session = new_enhancement_session(draft)
    first = session.candidate_ids[0]
    settings = session.settings(first)
    if (source == "manual" and portrait_author and aoi_evidence.portrait_drafts and settings.engineering == "off"
            and _matching_portrait_project(settings.profile.id if settings.profile else None)[0]):
        aoi_post(session, first, "portrait_draft", signal="raw_only", raw=draft,
                 provenance="portrait_attested_draft", action="draft", outcome="submitted")
    if target and aoi_evidence.active and session.settings(session.candidate_ids[0]).engineering == "off":
        # The user handed this selection to the optimizer themselves. That is real
        # evidence of how they write, but nobody confirmed it, so it is attributed as
        # user_selected_draft — never as human_verified. It only travels once the user
        # has switched personal learning on. Gated clipboard text has no target and is never posted.
        aoi_post(session, session.candidate_ids[0], "draft", signal="raw_only", raw=draft,
                 draft_author="user_selected_draft" if aoi_learns_selected() else None)
    pending = session.start_initial_batch()

    def on_ready(i, text, cached=False):
        _ui_post(("picker_update", request, i, text, "cached" if cached else "success"))

    def on_progress(i, partial):
        _ui_post(("picker_update", request, i, partial, "streaming"))

    def on_failure(i, state):
        _ui_post(("picker_update", request, i, "", state))

    def on_event(ids, state, value):
        _ui_post(("session_event", ids, state))

    def launch():
        if not any(session.is_active(job.ids) for job in pending):
            return
        try:
            candidates = generate_candidates_streaming(
                draft, on_ready, on_progress, on_failure=on_failure,
                session=session, on_event=on_event if qt else None, pending=pending,
            )
        except Exception as exc:
            for job in pending:
                fail_enhancement(session, job, "candidate_initial", exc, on_event=on_event if qt else None)
            if not qt:
                show_toast(tr("no_candidates"), "warn")
            return
        log(f"candidates ready in {time.time()-t_start:.2f}s total ({len(candidates)} good)")
        if not candidates and not qt:
            show_toast(tr("no_candidates"), "warn")

    if qt:
        _ui_post(("picker", draft, anchor, request, target, session, source, validate_editor, launch))
    else:
        _ui_post(("picker", draft, anchor, request, target, validate_editor))
        launch()


def _guarded_request(request, operation):
    _ui_post(("chip_busy", request, True))
    try:
        operation()
    except Exception as exc:
        log(model_failure_log("request_guard", exc))
        show_toast(tr("rewrite_error"), "err")
    finally:
        _ui_post(("chip_busy", request, False))


def optimize_clipboard_text(draft, anchor, request) -> None:
    """The user confirmed gated clipboard text: run it with no target, so Replace stays off."""
    _guarded_request(request, lambda: _run_request(draft, anchor, request, None, source="clipboard"))


def optimize_manual_text(draft, anchor, request, *, portrait_author=False) -> None:
    """Run text explicitly submitted from the manual draft page; never read a selection."""
    _guarded_request(request, lambda: _run_request(draft, anchor, request, None, source="manual",
                                                  portrait_author=portrait_author))


def read_gated_selection(anchor, request, gate_target) -> None:
    """Read the gated selection again. Success continues as a normal selection; nothing else is sent."""
    def read():
        with _selection_lock:
            captured, bound = _capture_selection(gate_target, retry=True)
        if not (captured and captured.strip()):
            _ui_post(("picker_gate_failed", request))
            return
        if _admit_draft(captured):
            _run_request(captured, anchor, request, gate_target, validate_editor=bound)
    _guarded_request(request, read)


def process_selection(*, retry_copy=False, expected_target=None, validate_editor=None) -> None:
    """Capture the draft and deliver only this request's updates to its picker."""
    if _ui_sink is not None and not get_scenario():
        _ui_post(("onboarding",))
        return
    request = object()

    def capture():
        t_start = time.time()
        before = None

        def remember_clipboard():
            nonlocal before
            if expected_target is None:
                before = get_clipboard_text()

        with _selection_lock:
            target = _selection_target()
            if expected_target is not None and (target != expected_target or
                                                (validate_editor is not None and not validate_editor())):
                show_toast(tr("dot_no_text"), "warn")
                return
            # A dot must never use old clipboard content as the source of a new request.
            captured, bound = _capture_selection(target, retry=retry_copy, validate_editor=validate_editor,
                                                 before_fallback=remember_clipboard)
            if expected_target is not None and (not captured or _selection_target() != expected_target or
                                                (validate_editor is not None and not validate_editor())):
                # Dot-first entries never fall back to the clipboard, so they never reach the gate.
                if not captured:
                    _log_read_failure(target)
                show_toast(tr("dot_no_text"), "warn")
                return
        _capture_app(target)
        if captured and captured.strip():
            if _admit_draft(captured):
                _run_request(captured, _selection_anchor(target), request, target, t_start=t_start,
                             validate_editor=bound)
            return
        # The selection could not be read. The clipboard may hold unrelated text, so nothing is
        # sent (no session, cache lookup, model call or prediction) until the user confirms it.
        _log_read_failure(target)
        draft, gate_target = before or "", target
        if not _admit_draft(draft):
            return
        if _ui_sink is None:
            log("selection unreadable; clipboard text was not sent")
            show_toast(tr("selection_unreadable"), "warn")
            return
        _ui_post(("picker_gate", draft, _selection_anchor(gate_target), request, gate_target))
        log("clipboard gate opened; nothing sent")

    _guarded_request(request, capture)

# ---------------- main loop ----------------
def _warmup() -> None:
    """Compatibility hook for the migration UI. Startup and model selection are local."""
    return None


def _restore_focus(prev_fg, *, own_only=False, source=None, check=None) -> bool:
    """Return True only when our activation actually transferred the foreground.

    Windows blocks a background process from calling SetForegroundWindow directly, so this
    attaches to the target's input queue first (the documented workaround).
    """
    if not prev_fg:
        return False
    try:
        if source is None:
            time.sleep(0.4)
        cur = user32.GetForegroundWindow()
        if source is not None and cur != source:
            return False
        if cur == prev_fg:
            log("focus already on target")
            return False
        if own_only and not _is_own_hwnd(cur):
            return False
        # AttachThreadInput lets us legally set the foreground window.
        fg_thread = user32.GetWindowThreadProcessId(cur, None)
        tgt_thread = user32.GetWindowThreadProcessId(prev_fg, None)
        if not fg_thread or not tgt_thread:
            return False
        attachments = []
        try:
            if source is None:
                pairs = [(fg_thread, tgt_thread)]
            else:
                # A continuation handoff is initiated on Qt's GUI thread. Join
                # the calling thread to the current and destination input queues.
                caller = threading.get_native_id()
                pairs = [(caller, thread) for thread in dict.fromkeys((fg_thread, tgt_thread))]
            for first, second in pairs:
                if first != second and user32.AttachThreadInput(first, second, True):
                    attachments.append((first, second))
            if ((own_only or source is not None) and user32.GetForegroundWindow() != cur
                    or (check is not None and not check())):
                return False
            ok = user32.SetForegroundWindow(prev_fg)
        finally:
            for first, second in reversed(attachments):
                user32.AttachThreadInput(first, second, False)
        log(f"focus restore -> {prev_fg} ok={bool(ok)}")
        return bool(ok and user32.GetForegroundWindow() == prev_fg)
    except Exception as e:
        log(f"focus restore failed: {type(e).__name__}")
        return False


_web_hotkeys = None


def optimize_shortcut():
    if _web_hotkeys is not None:
        return _web_hotkeys.active("optimize") or tr("shortcut_unavailable")
    key = f"F{VK_P - 0x6F}" if 0x70 <= VK_P <= 0x87 else chr(VK_P)
    return f"Ctrl+Shift+Alt+{key}"


def _register_input():
    if _web_hotkeys is not None:
        return _web_hotkeys.install()
    # Hidden message-only window is enough for RegisterHotKey(NULL).
    if not user32.RegisterHotKey(None, HOTKEY_ID, MODS, VK_P):
        err = ctypes.get_last_error()
        log(f"RegisterHotKey failed: {err}")
        return False
    # Secondary hotkey for the settings panel; harmless if another app owns it.
    if not user32.RegisterHotKey(None, HOTKEY_ID_SETTINGS, MODS, VK_O):
        log(f"settings hotkey unavailable (err {ctypes.get_last_error()})")
    # On-demand prediction. Only spends tokens when pressed and the toggle is on.
    if not user32.RegisterHotKey(None, HOTKEY_ID_PREDICT, MODS, VK_I):
        log(f"prediction hotkey unavailable (err {ctypes.get_last_error()})")
    return True


def _start_services(prev_fg, mouse_on):
    aoi_memory.startup()
    if _ui_sink is None or get_scenario() is not None:
        threading.Thread(target=_restore_focus, args=(prev_fg,), daemon=True).start()
    if CHIP_ENABLED:
        _start_chip_watcher()
    # Prediction is a separate opt-in module (predict.py). It is never imported here, so it
    # cannot run or spend tokens. State the fact in the startup log every time.
    # Prediction is opt-in and persisted: restore it from config if it was left on.
    if _cfg.get("predict_enabled"):
        threading.Thread(target=ensure_predictor, daemon=True).start()
    bindings = (_web_hotkeys.view()["shortcuts"] if _web_hotkeys is not None else
                {"optimize": optimize_shortcut(), "settings": "Ctrl+Shift+Alt+O", "predict": "Ctrl+Shift+Alt+I"})
    log(f"started | hotkey={bindings['optimize']} | settings={bindings['settings']} | predict={bindings['predict']} | side_button={MOUSE_SIDE_BUTTON if mouse_on else 'off'} | picker={'on' if PICKER_ENABLED else 'off'} | chip={'on' if CHIP_ENABLED else 'off'} | candidates={active_slots()} | predict_toggle={'on' if _cfg.get('predict_enabled') else 'off'} | trigger={trigger_mode(_cfg)} | uia={'on' if UIA_OK else 'OFF (Dot-first limited to classic edit fields)'}")
    # Show a short toast once local services have started.
    if SHOW_ON_START:
        show_toast(tr("startup"), "ok")


def _web_shortcut(action):
    guide = _chip.get("dot_guide")
    if guide and action in {"optimize", "capsule", "reopen", "settings"}:
        _ui_post(("guide_shortcut", action, guide, user32.GetForegroundWindow() or 0))
        return
    if action == "settings":
        _ui_post(("restore_settings", user32.GetForegroundWindow() or 0, "shortcut"))
        return
    # A shortcut pressed inside a PO field (including the recorder or a
    # password input) must never start copy, paste or model activity.
    if not action or _is_own_hwnd(user32.GetForegroundWindow()):
        return
    if action == "optimize":
        threading.Thread(target=_optimize_hotkey, daemon=True).start()
    elif action == "predict":
        threading.Thread(target=_run_prediction, daemon=True).start()
    elif action in {"capsule", "reopen"}:
        _ui_post(("web_shortcut", action, _selection_target()))


def _pump_input():
    msg = wintypes.MSG()
    while True:
        ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if ret <= 0:
            break
        if _web_hotkeys is not None and msg.message == WM_RESTORE_SETTINGS:
            _ui_post(("restore_settings", user32.GetForegroundWindow() or 0))
            continue
        if _web_hotkeys is not None and msg.message == _web_hotkeys.message:
            _web_hotkeys.native_step()
            continue
        if _web_hotkeys is not None and msg.message == WM_HOTKEY:
            _web_shortcut(_web_hotkeys.action(msg.wParam, msg.lParam))
        elif msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
            threading.Thread(target=_optimize_hotkey, daemon=True).start()
        elif msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID_SETTINGS:
            _open_settings()
        elif msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID_PREDICT:
            threading.Thread(target=_run_prediction, daemon=True).start()
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def _optimize_hotkey():
    """Wait for Windows to release the shortcut before sending Ctrl+C to the editor."""
    target = _selection_target()
    foreground = user32.GetForegroundWindow()
    deadline = time.monotonic() + 2.0
    released = None
    while (now := time.monotonic()) < deadline:
        if _shortcut_modifiers_held():
            released = None
        elif released is None:
            released = now
        elif now - released >= .045:
            if user32.GetForegroundWindow() == foreground and _selection_target() == target:
                process_selection(retry_copy=True)
            return
        time.sleep(.015)
    show_toast(tr("release_optimize_shortcut"), "warn")


def _release_input():
    _chip_watch_stop.set()
    aoi_memory.stop()
    stop_mouse_hook()
    if _web_hotkeys is not None:
        _web_hotkeys.close()
    else:
        user32.UnregisterHotKey(None, HOTKEY_ID)
        user32.UnregisterHotKey(None, HOTKEY_ID_SETTINGS)
        user32.UnregisterHotKey(None, HOTKEY_ID_PREDICT)
    log("stopped")


def _tk_main() -> int:
    _load_tk()
    if not _register_input():
        return 1
    prev_fg = user32.GetForegroundWindow()
    try:
        mouse_on = start_mouse_hook()
        threading.Thread(target=_ui_loop, daemon=True).start()
        _ui_ready.wait(timeout=5)
        _start_services(prev_fg, mouse_on)
        _pump_input()
    finally:
        _release_input()
    return 0


def _report_ui_failure(key="web_stopped"):
    # Input has already been released. This is the sole fatal UI when WebView2 cannot run.
    user32.MessageBoxW(None, tr(key), DISPLAY, 0x10 | 0x10000 | 0x40000)


def main(*, tray_executable=None) -> int:
    # Classic is an explicit rollback only. A stale profile must not reopen a legacy UI.
    if os.environ.get("PROMPT_OPT_UI", "").strip().lower() == "qt":
        try:
            from ui.qt.runtime import run
        except ImportError as exc:
            log(f"Qt unavailable: {type(exc).__name__}")
            return 1
        return run(sys.modules[__name__], open_settings="--settings" in sys.argv[1:])
    try:
        from ui.web_app import run as run_web
    except Exception as exc:
        log(f"Web UI unavailable: {type(exc).__name__}")
        _report_ui_failure()
        return 1
    return run_web(sys.modules[__name__], open_settings="--settings" in sys.argv[1:],
                   tray_executable=tray_executable)


if __name__ == "__main__":
    sys.exit(main())
