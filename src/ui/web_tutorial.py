"""Local practice progress. The guide can navigate to tools but never runs them."""

import json
from pathlib import Path
from typing import get_args

from dot_trigger import trigger_mode
from prompt_profiles import PreferenceError, atomic_text
import voice_assets

from .web_settings import build_label, is_demo
from .contract.py.models import TutorialEvent


LESSON_PAGES = (
    ("draft", "providers", "shortcuts"),
    ("shortcuts",),
    ("shortcuts",),
    ("general", "models"),
    (),
    ("shortcuts", "appearance"),
    ("draft",),
    ("memory", "privacy"),
    ("history", "profiles", "providers", "models", "language", "privacy", "general"),
    ("draft", "shortcuts"),
    ("memory", "privacy"),
)
EVENTS = frozenset(get_args(TutorialEvent.__value__))
STEPS = range(len(LESSON_PAGES))
_CURRENT = object()


class TutorialActions:
    def __init__(self, ui):
        self.ui = ui
        config = getattr(ui.core, "CONFIG_PATH", None)
        config_path = Path(config) if isinstance(config, (str, Path)) else None
        self.path = config_path.with_suffix(".tutorial.json") if config_path and config_path.name else None
        self.step = 0
        self.viewed = set()
        self.completed = set()
        self.opened = False
        self.directory = True
        self.return_page = None
        self.epoch = None
        self._load()

    def _load(self):
        try:
            if self.path is None or self.path.stat().st_size > 4096:
                return
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            step = saved["step"]
            if type(step) is int and step in STEPS:
                self.step = step
            self.viewed = {i for i in saved["viewed"] if type(i) is int and i in STEPS}
            self.completed = {event for event in saved["completed"]
                              if isinstance(event, str) and event in EVENTS}
        except (KeyError, TypeError, ValueError, OSError):
            pass

    def _progress(self):
        return dict(step=self.step, viewed=sorted(self.viewed), completed=sorted(self.completed))

    def _save(self):
        if self.path is not None:
            try:
                atomic_text(self.path, json.dumps(self._progress(), separators=(",", ":")) + "\n")
            except PreferenceError:
                # A practice file problem must not fail the user's action.
                self.ui.core.log("tutorial: progress save unavailable")

    def _view_step(self, step):
        self.directory = False
        if step != self.step or step not in self.viewed:
            self.step = step
            self.viewed.add(step)
            self._save()
        self.show()

    def show(self):
        ui, c = self.ui, self.ui.core
        keys = getattr(c, "_web_hotkeys", None)
        shortcuts = {name: keys.active(name) if keys else ""
                     for name in ("optimize", "settings", "capsule", "reopen")}
        entry = trigger_mode(c._cfg)
        enabled = bool(c._boolean_setting("chip_enabled"))
        ui._show("onboarding", dict(step=4, build=build_label(), tutorial=dict(
            **self._progress(), directory=self.directory, shortcuts=shortcuts, offline=is_demo(),
            model_connected=ui._model_connected(), manual=ui._manual_available(),
            dot=bool(ui.dots and enabled and entry in {"inline", "hybrid", "docked"}),
            capsule=bool(ui.dots and ((enabled and entry != "shortcut") or shortcuts["capsule"])),
            voice=voice_assets.status() == "idle", candidates=c.active_slots(),
            history=bool(c.HISTORY_ENABLED),
        )))

    def open(self, surface="onboarding", *, source_window=0, source_activation=None):
        self.return_page = self.ui.settings_page if surface in {"settings", "memory"} else None
        source = self.ui._hide(surface, handoff=True)
        self.opened = True
        self.directory = True
        self._handoff(source, "onboarding", self.show, source_window, source_activation)

    def _handoff(self, source, target, render, source_window, source_activation):
        ui = self.ui
        previous = ui._defer_window_focus
        ui._defer_window_focus = previous or bool(source and source_window and source_activation)
        try:
            render()
        finally:
            ui._defer_window_focus = previous
            if source:
                ui._finish_window_handoff(source, target, source_window, source_activation)

    def dismiss(self, *, source_window=0, source_activation=None):
        self.opened = False
        self.epoch = None
        page, self.return_page = self.return_page, None
        if page is None:
            self.ui._hide("onboarding")
        else:
            self._settings(page, source_window, source_activation)

    def _settings(self, page, source_window, source_activation):
        source = self.ui._hide("onboarding", handoff=True)
        self._handoff(source, "memory" if page == "memory" else "settings",
                      lambda: self.ui._show_settings(page), source_window, source_activation)

    def act(self, command, page=None, lesson=None, *, source_window=0, source_activation=None):
        if (page is not None and command != "start") or (lesson is not None and command != "select"):
            return
        if command == "select" and type(lesson) is int and lesson in STEPS:
            self._view_step(lesson)
        elif command == "directory" or (command == "skip" and self.step == STEPS[-1] and not self.directory):
            self.directory = True
            self.show()
        elif command in {"next", "back", "skip"} and not self.directory:
            self._view_step(min(STEPS[-1], max(0, self.step + (-1 if command == "back" else 1))))
        elif command == "replay":
            self.epoch = None
            self._view_step(0 if self.directory else self.step)
        elif command == "exit":
            self.dismiss(source_window=source_window, source_activation=source_activation)
        elif command == "reset":
            self.epoch = None
            self.completed.clear()
            self.viewed.clear()
            self.step = 0
            self.directory = True
            self._save()
            self.show()
        elif command == "start" and not self.directory:
            if page is not None and (page not in LESSON_PAGES[self.step]
                                     or page == "draft" and not self.ui._manual_available()):
                return
            self.epoch = object()
            self.opened = False
            self.return_page = None
            if page is None:
                self.ui._return_from_settings("onboarding", source_window, source_activation)
            else:
                if page == "memory":
                    self.ui.memory_state = "prefs"
                self._settings(page, source_window, source_activation)

    def record(self, *events, epoch=_CURRENT):
        if self.epoch is None or (epoch is not _CURRENT and epoch is not self.epoch):
            return
        new = EVENTS.intersection(events) - self.completed
        if new:
            self.completed.update(new)
            self._save()
