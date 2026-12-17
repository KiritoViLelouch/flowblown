"""Private in-memory dictation for a live draft or a bound candidate version."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import threading
from uuid import uuid4

import voice_assets
from local_voice import Dictation, VoiceError
from windows_paste import CLIPBOARD_REFUSALS
from windows_uia_edit import UIA_RANGE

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


@dataclass(repr=False)
class _VoiceSelection:
    target: tuple
    guard: object
    source: int
    watch: object


class CandidateVoiceActions(VoiceActions):
    MAX_FEEDBACK = 4000
    MAX_TRANSCRIPT = 12000

    def __init__(self, ui):
        super().__init__(ui)
        self.selection = None
        self.leave()

    def leave(self):
        super().leave()
        self._detach("")
        self.transfer = None
        self.copy_status = ""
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
                self._detach("detached")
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
            view["transcript"] = self.transcript[:self.MAX_TRANSCRIPT]
            if len(self.transcript) > self.MAX_TRANSCRIPT:
                view["transcript_limited"] = True
            view["append_status"] = self.append_status
            if self.writeback_reason:
                view["writeback_reason"] = self.writeback_reason
            if self.selection is not None and self.append_status in {"ready", "appending"}:
                view["append_original"] = ("…" if len(picker.original) > 240 else "") + picker.original[-240:]
                view["append_suffix"] = self._suffix(picker.original)
            if self.copy_status:
                view["copy_status"] = self.copy_status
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
        if not text or not text.strip() or "\0" in text or any(0xD800 <= ord(char) <= 0xDFFF for char in text):
            self._detach("detached")
            return "quiet"
        text = text.strip()
        self.transcript = text
        self.copy_status = ""
        self.submitted = None
        if len(text) > self.MAX_TRANSCRIPT:
            self._detach("capacity")
            return "full"
        if self.selection is not None:
            self.append_status = "ready"
        if len(text) <= self.MAX_FEEDBACK:
            self.ui.tutorial.record("voice_transcript", epoch=self._tutorial_epoch)
        return "full" if len(text) > self.MAX_FEEDBACK else "ready"

    def _finish(self, job, status, text=None):
        if self.job is job and status != "added" and self.append_status == "listening":
            self._detach("detached")
        super()._finish(job, status, text)

    def model_changed(self, picker):
        if self.scope is None:
            return
        cards = self.ui._current_candidates(picker)
        scope = self._scope(picker, cards[picker.selected])
        if scope[:3] != self.scope[:3]:
            return
        self.interrupt()
        self._detach("detached")
        self.scope = scope
        self.token = uuid4().hex

    def interrupt(self):
        if self.transfer is not None:
            self.transfer = None
            self._detach("detached")
            self.token = uuid4().hex
            return True
        if self.job is None:
            return False
        job, self.job = self.job, None
        self._surface = None
        job.cancel()
        self._detach("detached")
        self.state = "ready" if self.transcript else "cancelled"
        self.token = uuid4().hex
        return True

    def _detach(self, status):
        if self.selection is not None:
            self.selection.watch.close()
            self.selection = None
        self.append_status = status
        self.writeback_reason = None

    def check_focus(self):
        if self.selection is not None and self.transfer is None and not self.selection.watch.valid():
            self._detach("detached")
            if not self.busy:
                self._refresh()

    def _attach(self, picker, surface, source):
        ui = self.ui
        core = ui.core
        self._detach("no_target")
        if picker.manual or picker.voice_origin is None or picker.selection_pending:
            return
        target, guard = picker.voice_origin
        stamp = guard.original if isinstance(guard, core._SelectionGuard) else None
        if (not stamp or stamp[0][0] == UIA_RANGE or not picker.original
                or picker.target != target or picker.validate_editor is not guard):
            return
        compact = surface == "result"
        if (not source or core.user32.GetForegroundWindow() != source
                or (compact and source != target[0])
                or (not compact and not core._is_visible_shell_window(source, getattr(ui.transport, "pid", None)))):
            self.append_status = "detached"
            return
        watch = None
        try:
            watch = core._watch_voice_editor(source, target if compact else None)
            if watch.valid() and (not compact or guard()):
                self.selection = _VoiceSelection(target, guard, source, watch)
                self.append_status = "listening"
                return
        except Exception:
            core.log("voice_append stage=watch code=local_error")
        if watch:
            watch.close()
        self.append_status = "detached"

    def _suffix(self, original):
        # Keep the transcript literal. Separate ordinary Latin words where the
        # selection ends directly before the next word, and preview the space.
        first, last = self.transcript[0], original[-1:]
        separator = " " if first.isascii() and first.isalnum() and last and last.isascii() and (
            last.isalnum() or last in ".,!?;:") else ""
        return separator + self.transcript

    def _copy_transcript(self):
        core = self.ui.core
        try:
            with core._selection_lock:
                core.set_clipboard_text(self.transcript)
                copied = core._clipboard_holds(self.transcript)
        except Exception:
            copied = False
        self.copy_status = "copied" if copied else "copy_failed"
        self._refresh()

    def _append(self, picker, surface, source):
        ui, selection = self.ui, self.selection
        core = ui.core
        if not selection or self.append_status != "ready":
            return
        if (source != selection.source or not selection.watch.valid()
                or picker.target != selection.target or picker.validate_editor is not selection.guard):
            self._detach("detached")
            self._refresh()
            return
        ticket = self.transfer = object()
        owner, scope = self._owner(), self.scope
        epoch = self._tutorial_epoch if self._tutorial_epoch is ui.tutorial.epoch else None
        suffix = self._suffix(picker.original)
        self.append_status = "appending"
        self._refresh()
        token = self.token

        def live():
            return (ui.ready and not ui.closed and ui.picker is picker and self.transfer is ticket
                    and self.scope == scope and self.token == token and self._owner() == owner
                    and picker.target == selection.target and picker.validate_editor is selection.guard)

        def complete(status, undo=None, *, reason=None):
            if not live():
                return
            self.transfer = None
            self._detach(status)
            self.writeback_reason = reason if reason in CLIPBOARD_REFUSALS else None
            if status == "appended" and undo:
                ui.tutorial.record("voice_append", epoch=epoch)
                ui._tutorial_voice_undo = (undo, epoch)
                ui._dismiss_picker("voice_appended")
                ui.notice(core.tr("voice_appended"), "ok", token=undo, duration=core.undo_state.remaining(undo),
                          action={"intent": "undo", "label": core.tr("undo")})
                return
            if surface == "review" and core._selection_target() == selection.target:
                core._restore_focus(source, source=selection.target[0], check=lambda: self._owner() == owner)
            self._refresh()

        if surface == "review":
            # The confirm click in the active review window authorizes this
            # single handoff. No other window is allowed to return focus.
            selection.watch.close()
            try:
                restored = live() and ui.restore_editor(selection.target, source=source)
            except Exception:
                restored = False
            if not restored:
                complete("detached")
                return

        def permitted():
            return live() and (surface == "review" or selection.watch.valid())

        def worker():
            def report(kind, _app, undo=None, copied=False, *, reason=None):
                status = {"verified": "appended", "append_blocked": "capacity", "copy_only": "detached",
                          "not_replaced": "not_written"}.get(kind, "unconfirmed")
                if kind == "copy_only" and reason in CLIPBOARD_REFUSALS:
                    status = "clipboard_unavailable"
                if reason == "clipboard_staged":
                    status = "unconfirmed_clipboard"
                ui.post(lambda: complete(status, undo, reason=reason))

            try:
                if not permitted():
                    ui.post(lambda: complete("detached"))
                    return
                core._apply_choice(picker.original, suffix, selection.target, validate_editor=permitted,
                                   report_outcome=report, selection_guard=selection.guard, selection_append=True)
            except Exception:
                ui.post(lambda: complete("unconfirmed"))

        try:
            ui.submit(worker)
        except Exception:
            complete("not_written")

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
                self._detach("detached")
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
        if self.busy or self.transfer is not None:
            return
        if command == "start":
            availability = voice_assets.status()
            if availability != "idle":
                self.state = availability
                self._refresh()
            else:
                self._tutorial_epoch = ui.tutorial.epoch
                self._attach(picker, surface, source_window)
                self._record()
            return
        if command == "install":
            if args.get("source") and self.display_state in {"uninstalled", "incompatible", "install_failed"}:
                self._install(args["source"])
            return
        if not self.transcript:
            return
        if command == "copy_transcript":
            self._copy_transcript()
            return
        if command == "append":
            self._append(picker, surface, source_window)
            return
        if command not in {"edit", "send"}:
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
            self._detach("")
            self.submitted = None
            self.token = uuid4().hex
            if surface == "result":
                ui._show_review_from_result(picker, picker.selected, card["candidate_token"], source_window,
                                            focus_deadline)
            else:
                ui._render_picker()
            return

        scope = self.scope
        self._detach("detached")
        self._refresh()
        ui._iterate(picker, picker.selected, card, feedback=feedback,
                    depth=args.get("depth") if surface == "review" else None, source_window=source_window,
                    on_started=lambda request: self._request_started(picker, scope, request))
