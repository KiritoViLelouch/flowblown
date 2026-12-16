"""Private in-memory dictation for a live draft or a bound candidate version."""
from __future__ import annotations

from pathlib import Path
import threading
from uuid import uuid4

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
        self._surface = self._owner()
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

        self._record()

    def _owner(self):
        return self.ui.surface_ids.get("settings")

    def _record(self):
        ui = self.ui
        self.job = job = Dictation()
        self._surface = self._owner()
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
        self.state = self._add_transcript(text) if status == "added" else status
        self._refresh()

    def _add_transcript(self, text):
        if not text or not text.strip():
            return "quiet"
        joined = _join(self.ui.manual_draft, text.strip())
        if len(joined) > self.ui._manual_bounds()[1] or not self.ui._set_manual_draft(joined):
            return "full"
        return "added"


def _join(first, second):
    return first + ("\n" if first and not first.endswith(("\n", "\r")) else "") + second



class CandidateVoiceActions(VoiceActions):
    MAX_FEEDBACK = 4000
    MAX_TRANSCRIPT = 12000

    def __init__(self, ui):
        super().__init__(ui)
        self.leave()

    def leave(self):
        super().leave()
        self.scope = None
        self.open = False
        self.token = uuid4().hex
        self.transcript = ""
        self.editor_text = ""
        self.edit_token = None
        self.submitted = None
        self._tutorial_epoch = None

    @staticmethod
    def _scope(picker, card, mode=None):
        # The version token includes the session ID, slot ID and version ID.
        return mode or picker.mode, picker.selected, card["candidate_token"], card["generation_token"]

    @staticmethod
    def _ready(ui, picker, card):
        return card["status"] == "ready" and ui._visible(picker, card)

    def _binding(self):
        _, index, candidate, generation = self.scope
        return dict(index=index, candidate_token=candidate, generation_token=generation, token=self.token)

    def view(self, picker, card, mode):
        scope = self._scope(picker, card, mode)
        if scope != self.scope:
            if self.scope and scope[1:] == self.scope[1:]:
                self.interrupt()
                self.token = uuid4().hex
            else:
                self.leave()
            self.scope = scope
        if picker.editing or mode not in {"compact", "refine"}:
            self.interrupt()
            return None
        ready = self._ready(self.ui, picker, card)
        updating = card.get("iteration") == "updating"
        state = self.state
        if updating:
            state = "sending"
        elif not ready:
            state = "unavailable"
        elif self.open and state in {"idle", "uninstalled", "cancelled", "installed"}:
            state = self.display_state
        view = dict(binding=self._binding(), open=self.open, can_start=ready and not updating, state=state)
        if self.transcript:
            view["transcript"] = self.transcript
        if self.edit_token:
            view.update(editor_text=self.editor_text, edit_token=self.edit_token)
        return view

    def _owner(self):
        ui = self.ui
        picker = ui.picker
        if (self.scope is None or picker is None or not picker.session or picker.editing
                or ui.settings_return is picker or ui.pending_confirm):
            return None
        surface = "result" if self.scope[0] == "compact" else "review"
        identifier = ui.surface_ids.get(surface)
        if not identifier:
            return None
        card = ui._current_candidates(picker)[picker.selected]
        if (self.scope != self._scope(picker, card) or not self._ready(ui, picker, card)
                or card.get("iteration") == "updating"):
            return None
        return identifier

    def _current(self, job):
        return (self.job is job and self.ui.ready and not self.ui.closed
                and self._surface is not None and self._surface == self._owner())

    def _refresh(self):
        self.token = uuid4().hex
        self.ui._render_picker()

    def _add_transcript(self, text):
        if not text or not text.strip():
            return "quiet"
        text = text.strip()
        if len(text) > self.MAX_TRANSCRIPT:
            return "full"
        self.transcript = text
        self.submitted = None
        if len(text) <= self.MAX_FEEDBACK:
            self.ui.tutorial.record("voice_transcript", epoch=self._tutorial_epoch)
        return "full" if len(text) > self.MAX_FEEDBACK else "ready"

    def model_changed(self, picker):
        if self.scope is None:
            return
        cards = self.ui._current_candidates(picker)
        scope = self._scope(picker, cards[picker.selected])
        if scope[:3] != self.scope[:3]:
            return
        self.interrupt()
        self.scope = scope
        self.token = uuid4().hex

    def interrupt(self):
        if self.job is None:
            return False
        job, self.job = self.job, None
        self._surface = None
        job.cancel()
        self.state = "ready" if self.transcript else "cancelled"
        self.token = uuid4().hex
        return True

    def _request_started(self, picker, scope, request):
        # Keep this recording available if this exact submission fails. A completed
        # replacement version, selection change or unrelated generation invalidates it.
        if self.scope == scope and request.ids.candidate_id == picker.session.candidate_ids[scope[1]]:
            self.scope = (*scope[:3], picker.generation_tokens[request.ids.candidate_id])
            self.token = uuid4().hex
            self.state = "ready"
            self.submitted = request.ids

    def retry_callback(self, picker, previous):
        if self.scope is None or self.submitted != previous.ids or self.busy:
            return None
        scope = self.scope
        return lambda request: self._request_started(picker, scope, request)

    def act(self, picker, surface, card, args, *, source_window, focus_deadline):
        ui = self.ui
        mode = "compact" if surface == "result" else picker.mode
        if (ui.closed or not ui.ready or mode not in {"compact", "refine"} or self.scope is None
                or self.scope != self._scope(picker, card, mode)):
            return
        if any(args.get(key) != value for key, value in self._binding().items()):
            return
        command = args["command"]
        if command == "open":
            self.open = True
            self._refresh()
            return
        if not self.open:
            return
        if command in {"close", "cancel"}:
            self.interrupt()
            if command == "close":
                self.open = False
            self._refresh()
            return
        if command == "draft" and not self._ready(ui, picker, card):
            ui._dismiss_picker("back_to_draft")
            ui._manual_request = None
            ui._open_settings("draft", source_window=source_window)
            return
        if not self._owner():
            return
        if command == "stop":
            if self.state == "recording" and self.job is not None:
                self.job.stop()
                self.state = "transcribing"
                self._refresh()
            return
        if self.busy:
            return
        if command == "start":
            availability = voice_assets.status()
            if availability != "idle":
                self.state = availability
                self._refresh()
            else:
                self._tutorial_epoch = ui.tutorial.epoch
                self._record()
            return
        if command == "install":
            if args.get("source") and self.display_state in {"uninstalled", "incompatible", "install_failed"}:
                self._install(args["source"])
            return
        if command not in {"edit", "send"} or not self.transcript:
            return

        feedback = _join(args.get("feedback", "") if surface == "review" else "", self.transcript)
        if len(feedback) > self.MAX_FEEDBACK:
            self.state = "full"
            self._refresh()
            return
        if command == "edit":
            picker.mode = "refine"
            self.scope = self._scope(picker, card)
            self.editor_text, self.edit_token = feedback, uuid4().hex
            self.transcript, self.state, self.open = "", "idle", False
            self.submitted = None
            self.token = uuid4().hex
            if surface == "result":
                ui._show_review_from_result(picker, picker.selected, card["candidate_token"], source_window,
                                            focus_deadline)
            else:
                ui._render_picker()
            return

        scope = self.scope
        self._refresh()
        ui._iterate(picker, picker.selected, card, feedback=feedback,
                    depth=args.get("depth") if surface == "review" else None, source_window=source_window,
                    on_started=lambda request: self._request_started(picker, scope, request))
