"""Manage user-confirmed additions to the existing style profile."""

from dataclasses import dataclass
import json
from pathlib import Path
from threading import RLock

from prompt_profiles import PreferenceError, atomic_text


@dataclass(frozen=True)
class Preferences:
    enabled: bool = True
    entries: tuple[str, ...] = ()

    def __post_init__(self):
        if (type(self.enabled) is not bool or len(self.entries) > 40
                or any(not isinstance(text, str) or not text.strip() or text != text.strip()
                       or len(text) > 600 or "\n" in text or "\r" in text or "\0" in text for text in self.entries)
                or len(set(self.entries)) != len(self.entries)):
            raise PreferenceError("invalid_style_preferences")

    def applied_to(self, legacy):
        if not self.enabled or not self.entries:
            return legacy
        learned = "User-confirmed expression preferences:\n" + "\n".join(f"- {text}" for text in self.entries)
        return f"{legacy}\n\n{learned}" if legacy else learned


class StylePreferences:
    def __init__(self, style_profile_path):
        self.path = Path(style_profile_path).with_suffix(".preferences.json")
        self._lock = RLock()

    def read(self):
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if type(raw["schema_version"]) is not int or raw["schema_version"] != 1:
                    raise ValueError("version")
                if not isinstance(raw["entries"], list):
                    raise ValueError("entries")
                return Preferences(raw["enabled"], tuple(raw["entries"]))
            except FileNotFoundError:
                return Preferences()
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise PreferenceError("style_unreadable") from exc

    def save(self, entries, enabled, *, expected):
        state = Preferences(enabled, tuple(entry.strip() for entry in entries if entry.strip()))
        with self._lock:
            if self.read() != expected:
                raise PreferenceError("style_changed")
            data = {"schema_version": 1, "enabled": state.enabled, "entries": state.entries}
            atomic_text(self.path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        return state

    def remember(self, confirmed_text):
        text = confirmed_text.strip()
        if not text:
            raise PreferenceError("invalid_style_preferences")
        with self._lock:
            state = self.read()
            if text in state.entries:
                return state
            return self.save((*state.entries, text), state.enabled, expected=state)
