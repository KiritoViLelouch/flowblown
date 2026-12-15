"""Private in-memory dictation for a live manual draft, owned by one Settings view."""
from __future__ import annotations

from pathlib import Path
import threading

import voice_assets
from local_voice import Dictation, VoiceError

ERRORS = frozenset({"denied", "no_device", "busy", "too_short", "quiet",
                    "capture_failed", "missing", "timeout", "engine", "cancelled", "uninstalled", "incompatible"})


class _PackImport:
    def __init__(self):
        self.cancelled = threading.Event()

    def cancel(self):
        self.cancelled.set()


class VoiceActions:
    def __init__(self, ui):
        self.ui = ui
        self.job = None
        self.state = "idle"
        self._surface = None

    @property
    def display_state(self):
        if self.state in {"idle", "installed", "uninstalled", "cancelled"}:
            availability = voice_assets.status()
            if availability != "idle":
                return availability
            if self.state == "uninstalled":
                return "idle"
        return self.state

    @property
    def busy(self):
        return self.job is not None

    def leave(self):
        # Invalidate on the UI thread before signalling the worker. A late
        # transcript must not appear in another page, profile or newer draft.
        job, self.job = self.job, None
        self.state, self._surface = "idle", None
        if job is not None:
            job.cancel()

    def _current(self, job):
        ui = self.ui
        return (self.job is job and ui.ready and not ui.closed and ui.settings_page == "draft"
                and self._surface == ui.surface_ids.get("settings") and ui._manual_available())

    def _refresh(self):
        self.ui._show_settings("draft")

    def _install(self, source):
        # The shell, never the page, supplies a path from a user-confirmed file dialog.
        ui = self.ui
        self.job = job = _PackImport()
        self._surface = ui.surface_ids["settings"]
        self.state = "installing"
        self._refresh()

        def work():
            try:
                voice_assets.install(Path(source), job.cancelled)
                status = "installed"
            except ValueError:
                status = "incompatible"
            except Exception:
                status = "install_failed"
            ui.post(lambda: self._finish(job, status))

        try:
            ui.submit(work)
        except Exception:
            self._finish(job, "install_failed")

    def act(self, args):
        ui = self.ui
        if (not ui.ready or ui.closed or ui.settings_page != "draft"
                or "settings" not in ui.surface_ids or not ui._manual_available()
                or not ui._draft_token or ui._draft_token != args.get("token")):
            return
        command = args["command"]
        if command == "install":
            if not self.busy and args.get("source") and ui._set_manual_draft(args.get("text")):
                self._install(args["source"])
            return
        if command == "stop":
            if self.busy and self.state == "recording":
                self.job.stop()
                self.state = "transcribing"
                self._refresh()
            return
        if command == "cancel":
            if self.busy:
                self.leave()
                self.state = "cancelled"
                self._refresh()
            return
        if command != "start" or self.busy or not ui._set_manual_draft(args.get("text")):
            return
        availability = voice_assets.status()
        if availability != "idle":
            self.state = availability
            self._refresh()
            return
        if len(ui.manual_draft) >= ui._manual_bounds()[1]:
            self.state = "full"
            self._refresh()
            return

        self.job = job = Dictation()
        self._surface = ui.surface_ids["settings"]
        self.state = "opening"
        self._refresh()

        def stage(name):
            ui.post(lambda: self._stage(job, name))

        def work():
            try:
                text = job.run(stage)
            except VoiceError as exc:
                code = str(exc)
                status = code if code in ERRORS else "engine"
                ui.post(lambda: self._finish(job, status))
            except Exception:
                # No exception text, captured audio or user content in diagnostics.
                ui.post(lambda: self._finish(job, "engine"))
            else:
                ui.post(lambda: self._finish(job, "added", text))

        try:
            ui.submit(work)
        except Exception:
            self._finish(job, "capture_failed")

    def _stage(self, job, name):
        if not self._current(job):
            if self.job is job:
                self.leave()
            return
        if ((name == "recording" and self.state == "opening")
                or (name == "transcribing" and self.state in {"opening", "recording"})):
            self.state = name
            self._refresh()

    def _finish(self, job, status, text=None):
        if not self._current(job):
            if self.job is job:
                self.leave()
            return
        self.job, self._surface = None, None
        if status == "added":
            old = self.ui.manual_draft
            if not text or not text.strip():
                status = "quiet"
            else:
                joined = old + ("\n" if old and not old.endswith(("\n", "\r")) else "") + text.strip()
                if len(joined) > self.ui._manual_bounds()[1] or not self.ui._set_manual_draft(joined):
                    status = "full"
        self.state = status
        self._refresh()
