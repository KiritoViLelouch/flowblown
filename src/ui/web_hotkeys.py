"""Web-mode shortcuts. Only the Win32 input thread owns RegisterHotKey calls."""

import re
import threading

MODIFIERS = {"Win+Alt": 0x0008 | 0x0001, "Ctrl+Shift+Alt": 0x0002 | 0x0004 | 0x0001}
NOREPEAT = 0x4000
WM_BINDINGS = 0x8000 + 81
RECOMMENDED = dict(optimize="Win+Alt+O", capsule="Win+Alt+P", reopen="Win+Alt+Z",
                   settings="Ctrl+Shift+Alt+O", predict="Ctrl+Shift+Alt+I")
CAPSULE_ALTERNATE = "Win+Alt+C"
PREVIOUS = dict(RECOMMENDED, optimize="Ctrl+Shift+Alt+P", capsule="", reopen="")
PRESETS = {"recommended": RECOMMENDED, "previous": PREVIOUS}
# Reserved Windows combinations, the planned microphone and the independent quit guard.
QUIT_SHORTCUT = "Ctrl+Shift+Alt+Q"
RESERVED = {"Win+Alt+" + key for key in "DKRGTBMV"} | {QUIT_SHORTCUT}


def chord(value):
    if not isinstance(value, str) or value in RESERVED:
        return None
    prefix, _, key = value.rpartition("+")
    if prefix not in MODIFIERS or not re.fullmatch("[A-Z]", key):
        return None
    return MODIFIERS[prefix], ord(key)


def problem(bindings):
    if not isinstance(bindings, dict) or bindings.keys() != RECOMMENDED.keys():
        return "invalid"
    for name, value in bindings.items():
        if value == "" and name in {"capsule", "reopen", "predict"}:
            continue
        if not chord(value):
            return "reserved" if isinstance(value, str) and value in RESERVED else "invalid"
    keys = [value for value in bindings.values() if value]
    return "duplicate" if len(keys) != len(set(keys)) else ""


class WebHotkeys:
    """Rebind without dropping working chords or writing files from an input callback.

    Install and native_step run on the input thread. The UI queues one change
    at a time. New keys remain inert until the UI has saved the whole map.
    Old ids are never reused for a different chord in this process.
    """
    message = WM_BINDINGS

    def __init__(self, core, post):
        self.core, self.post = core, post
        saved = core._cfg.get("web_shortcuts")
        initial = dict(RECOMMENDED if problem(saved) else saved)
        self._published = initial, {}, False
        self._registered = {}
        self._next_id = 0x300
        self._owner = None
        self._request = None
        self._phase = "idle"
        self.result = ""

    def _register(self, value):
        modifiers, key = chord(value)
        if self._next_id > 0xBFFF:
            return False
        token = self._next_id
        self._next_id += 1
        if not self.core.user32.RegisterHotKey(None, token, modifiers | NOREPEAT, key):
            return False
        self._registered[value] = token
        return True

    def _stage(self, requested, *, defaults, retry=None):
        """Resolve the default capsule chord on this PC. Never remap custom keys."""
        effective = dict(requested)
        for action, value in requested.items():
            if not value or value in self._registered or (retry is not None and value not in retry):
                continue
            if self._register(value):
                continue
            if (defaults and action == "capsule" and
                    (CAPSULE_ALTERNATE in self._registered or self._register(CAPSULE_ALTERNATE))):
                effective[action] = CAPSULE_ALTERNATE
            elif retry is not None:
                # A live rebind must preserve the last working map in its entirety.
                return None
        ids = {value: self._registered[value] for value in effective.values() if value in self._registered}
        return effective, ids, effective != requested

    def install(self):
        self._owner = threading.get_native_id()
        bindings = self._published[0]
        self._published = self._stage(bindings, defaults=bindings == RECOMMENDED)
        # The emergency guard is independent. A collision on a product shortcut
        # must leave Settings available to pick a different binding.
        return True

    def view(self):
        bindings, ids, fallback = self._published
        states = {action: ("unset" if not value else "active" if value in ids else
                           "in_use" if self._owner else "inactive") for action, value in bindings.items()}
        preset = next((k for k, v in PRESETS.items() if v == bindings), "custom")
        return dict(shortcuts=dict(bindings), shortcut_states=states, capsule_fallback=fallback,
                    shortcut_preset="recommended" if fallback else preset,
                    shortcut_result="pending" if self._phase != "idle" else self.result)

    def active(self, action):
        bindings, ids, _ = self._published
        value = bindings[action]
        return value if value in ids else ""

    def action(self, token, packed):
        bindings, ids, _ = self._published
        for action, value in bindings.items():
            if not value or ids.get(value) != token:
                continue
            modifiers, key = chord(value)
            if packed & 0xffff == modifiers and packed >> 16 == key:
                return action
        return None

    def _wake(self):
        return self._owner and self.core.user32.PostThreadMessageW(self._owner, WM_BINDINGS, 0, 0)

    def request(self, action, value):
        if self._phase != "idle":
            return
        if action == "preset" and isinstance(value, str) and value in PRESETS:
            pending = dict(PRESETS[value])
        elif action in RECOMMENDED:
            pending = {**self._published[0], action: value}
        else:
            self.result = "invalid"
            return
        self.result = problem(pending)
        if self.result:
            return
        self._retry = {value} if action != "preset" else set(pending.values())
        self._defaults = action == "preset" and value == "recommended"
        self._request = pending
        self._phase = "register"
        if not self._wake():
            self._request, self._phase, self.result = None, "idle", "unavailable"

    def _discard_unused(self):
        _, current, _ = self._published
        for value, token in tuple(self._registered.items()):
            if value not in current and self.core.user32.UnregisterHotKey(None, token):
                del self._registered[value]

    def native_step(self):
        if threading.get_native_id() != self._owner or self._phase == "saving":
            return
        self._discard_unused()
        if self._phase != "register":
            return
        self._phase = "saving"
        pending = self._request
        staged = self._stage(pending, defaults=self._defaults, retry=self._retry)
        if staged is None:
            self._discard_unused()
        self.post(lambda: self._finish(pending, staged))

    def _finish(self, pending, staged):
        if not self._owner or self._phase != "saving" or self._request is not pending:
            return
        self.result = "in_use"
        if staged is not None:
            # Persist the requested preset. Check availability afresh each launch.
            try:
                saved = self.core.save_config({"web_shortcuts": pending})
            except (OSError, ValueError):
                saved = False
            if saved and self._owner:
                self._published = staged
                self.result = "saved"
            else:
                self.result = "write_failed"
        self._request, self._phase = None, "idle"
        self._wake()
        self.core._ui_post(("shortcuts_changed",))

    def close(self):
        if threading.get_native_id() != self._owner:
            return
        self._owner, self._request, self._phase = None, None, "idle"
        self._published = self._published[0], {}, False
        self._discard_unused()
