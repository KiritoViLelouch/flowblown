"""Core-owned state and intent handling for the isolated Windows WebView2 shell."""

from dataclasses import dataclass, field
from itertools import count
import json
from pathlib import Path
import sqlite3
import time
from typing import Callable, get_args
from uuid import uuid4

from aoi.evidence import candidate_features
from dot_trigger import Context, MODES, trigger_mode
from intent_guard import IntentIssue, lint_intent
from model_client import (ADAPTERS, MODELS, ModelError, model_failure_code,
                          model_failure_log, provider_failure_reason)
from .web_memory import MemoryActions
from .web_voice import CandidateVoiceActions, VoiceActions
from .web_prompt_tools import ACTIONS as PROMPT_ACTIONS, PromptTools, findings, review_actions
from industrial import constraints
from professional import MODES as ENGINEERING_MODES
from .web_settings import SettingsActions, build_label, is_demo, is_live
from .web_tutorial import TutorialActions
from .qt.design import PROVIDERS as PROVIDER_NAMES, model_name
from prompt_profiles import PreferenceError
from undo_replacement import EditorState, fingerprint
from windows_paste import CLIPBOARD_REFUSALS
from windows_uia_edit import UIA_BACKENDS, UIA_RANGE
from .contract.py.models import WritebackReason
from .contract.py.transport import ContractError, ShellTransport, notification, validate, validate_view

OUTCOME_KINDS = {
    "verified": "verified",
    "not_replaced": "notreplaced",
    "unconfirmed": "unconfirmed",
    "copy_only": "copyonly",
    "paste_error": "failed",
}
WRITEBACK_REASONS = frozenset(get_args(WritebackReason.__value__))

STYLES = ("concise", "predictive", "brief", "casual", "cautious", "action")
PENDING = {"queued", "waiting", "streaming"}
VERSION_ACTIONS = {"copy", "replace", "refine", "commit_edit", "set_next_model", "regenerate_candidate"}
MODEL_ACTIONS = {"refine", "set_next_model", "regenerate_candidate"}
RESULT_ERRORS = {"timeout": "timeout", "authentication": "auth", "missing_credential": "auth",
                 "invalid_credential": "auth", "rate_limit": "ratelimit", "connection_failed": "offline"}
CANCELLATIONS = {"cancelled", "preferences_changed"}
INACTIVE_RESULTS = {"failed", "timeout", "cancelled"}
ITERATION_ERRORS = {"cancelled": "cancelled", "preferences_changed": "cancelled",
                    "model_not_admitted": "unavailable"}
LOCAL_FAILURES = {"input_budget", "output_budget"} | CANCELLATIONS
UNRETRYABLE = {"preferences_changed", "model_not_admitted", "legacy_endpoint_unverified"}
DIRECT_FAILURES = LOCAL_FAILURES | {"continuation_perspective", "truncated", "quota_exhausted",
                                    "connection_failed", "connection_interrupted", "transport_error"}
VISIBLE_BLOCKERS = {"result", "review", "settings", "gate", "menu", "memory", "onboarding", "prediction", "confirm"}
PAGES = {"general", "appearance", "providers", "models", "profiles", "language",
         "shortcuts", "privacy", "history", "memory", "draft"}
MANUAL_LIMIT = 12000
SIBLING = {"settings": "memory", "memory": "settings", "result": "review", "review": "result",
           "tab": "capsule", "capsule": "tab"}
WINDOW_FOCUS_TIMEOUT = 3.0


@dataclass
class PickerState:
    original: str = field(repr=False)
    anchor: dict | None
    request: object
    target: tuple | None
    session: object
    validate_editor: Callable | None
    candidates: list[dict] = field(default_factory=list, repr=False)
    fresh: str | None = field(default=None, repr=False)
    failed_app: str | None = None
    writeback_reason: str | None = None
    replace_retry: tuple | None = field(default=None, repr=False)
    reopened: int = 0
    selected: int = 0
    mode: str = "compact"
    copy_token: str | None = None
    copied_until: float = 0
    copy_failed: bool = False
    selection_pending: bool = False
    stopped: bool = False
    style: str = "all"
    detail: str = "all"
    style_menu: bool = False
    editing: bool = False
    manual: bool = False
    guard_check: tuple[str, tuple[IntentIssue, ...]] | None = field(default=None, repr=False)
    next_model: str | None = None
    generation_tokens: dict[str, str] = field(default_factory=dict, repr=False)
    batch_token: str = field(default_factory=lambda: uuid4().hex, repr=False)
    tutorial_epoch: object | None = None
    tutorial_source: str = ""
    tutorial_iterations: dict = field(default_factory=dict, repr=False)
    tutorial_fallback: tuple | None = None
    voice_origin: tuple | None = field(default=None, repr=False)


@dataclass(repr=False)
class GateState:
    draft: str
    point: tuple
    request: object
    target: tuple | None
    busy: bool = False
    read_failed: bool = False


@dataclass(frozen=True)
class ProviderTest:
    window: str
    revision: int
    model: str | None
    unsaved_key: bool


@dataclass(frozen=True, repr=False)
class Confirmation:
    deadline: float
    accept: Callable[[], None]
    picker: PickerState | None


@dataclass(frozen=True, repr=False)
class ReplaceTicket:
    epoch: object
    gesture: bool
    voice: bool
    target: tuple
    fresh: str | None
    validator: Callable | None
    generation: str | None


@dataclass(frozen=True)
class WindowFocus:
    surface: str
    identifier: str
    request: str
    source: int
    deadline: float
    still_current: Callable[[], bool] | None = None


@dataclass(repr=False)
class CapsuleSelectionState:
    origin: Context
    check: Callable[[], bool]
    anchor: dict | None
    expires: float
    phase: str = "opening"
    proof: tuple | None = None
    armed_at: float = 0
    tutorial_guide_epoch: object | None = None


@dataclass(repr=False)
class ContinuationState:
    target: tuple
    anchor: dict | None
    opened_at: float
    version: int = 1
    settings: object = None
    memory: object = None
    field: EditorState | None = None
    prefix: str = ""
    suffix: str = ""
    status: str = ""
    failure: str = ""
    writeback_reason: str | None = None
    phase: str = "opening"
    window: int | None = None
    handoff: bool = False
    expected_blur: bool = False
    detached: bool = False
    returning_from_settings: bool = False
    tutorial_epoch: object | None = None


@dataclass
class ShortcutGuideState:
    tab: str
    origin: Context
    kept: tuple | None = None


class WebRuntime(SettingsActions):
    def __init__(self, core, transport: ShellTransport, *,
                 submit: Callable[[Callable], None], post: Callable[[Callable], None],
                 clock=time.monotonic, dots=None, restore_editor=None, monitor_at=lambda _point: None,
                 on_disconnect=None, quit_app=None):
        self.core = core
        self.transport = transport
        self.submit = submit
        self.post = post
        self.clock = clock
        self.dots = dots
        self.pending_confirm = None
        self.notice_until = 0
        self.prediction_target = None
        self.notice_token = None
        self.shortcut_guide = None
        self.restore_editor = restore_editor or (lambda _target, **_unused: True)
        self.monitor_at = monitor_at
        self.on_disconnect = on_disconnect
        self.quit_app = quit_app
        self.ready = False
        self.closed = False
        self.picker = None
        self.gate = None
        self.capsule_selection = None
        self.continuation = None
        self.continuation_request = None
        self.kept = None
        self.toast = None
        self.toast_choice = None
        self.replace_ticket = None
        self.edge_target = self.edge_dismissed = None
        self.toast_until = 0
        self.undo_token = None
        self._tutorial_undo = (None, None, "")
        self._tutorial_voice_undo = (None, None)
        self.settings_page = "general"
        self.settings_return = None
        self._settings_return_review = False
        self.voice = VoiceActions(self)
        self.candidate_voice = CandidateVoiceActions(self)
        self.manual_draft = ""
        self._manual_request = None
        self._draft_token = None
        self._draft_slots = None
        self._window_focus = None
        self._defer_window_focus = False
        self.settings_provider_focus = ""
        self.provider_status = {}
        self.trial_status = {}
        self.testing_providers = {}
        self.provider_page_revision = 0
        self.onboarding_step = 0
        self.tutorial = TutorialActions(self)
        # First-run choices, committed together on Finish (as the Qt onboarding did).
        self.onboarding_choice = {"scenario": None, "overlay_mode": "compact"}
        self.history_filter = "all"
        self.memory_state = "prefs"
        self.memory = MemoryActions(self)
        self.prompt_tools = PromptTools(self)
        self.surface_ids = {}
        self.anchors = {}
        self.models = {}
        self.ids = count(1)
        self.focused_surfaces = set()
        self.last_display = None
        self.transport.on_message(lambda message: self.post(lambda: self.receive(message)))

    def _send(self, method, **params):
        if not self.ready or self.closed:
            return
        message = notification(method, params, "to_shell")
        try:
            self.transport.send(message)
        except (ConnectionError, OSError):
            self.disconnect()

    def _show(self, surface, model, anchor=None, *, defer_focus=False):
        if surface == "memory":
            # Memory uses a separate view contract but shares the Settings
            # sidebar. Only the capability crosses over, never the draft.
            model = dict(model, manual_available=self._manual_available())
        validate_view(surface, model)
        if not self.ready or self.closed:
            return
        if surface in VISIBLE_BLOCKERS:
            self._dismiss_capsule_selection()
            self._hide_entries()
        transition = {}
        if surface in ("settings", "memory"):
            transition["return_review"] = self._settings_return_review
        if (surface in self.surface_ids and self.anchors[surface] == anchor
                and self.models[surface].keys() <= model.keys()):
            self.models[surface] = model.copy()
            self._send("surface.update", id=self.surface_ids[surface], patch=model, **transition)
        else:
            # Keep logical IDs single-use. The host can retain its WebView while late intents
            # from the previous view no longer have an address.
            previous = surface if surface in self.surface_ids else SIBLING.get(surface)
            if surface in SIBLING and previous in self.surface_ids:
                transition["replaces"] = self.surface_ids.pop(previous)
                self.anchors.pop(previous)
                self.models.pop(previous)
                if previous in self.focused_surfaces:
                    self.focused_surfaces.discard(previous)
                    if surface in ("settings", "memory") or previous == surface:
                        self.focused_surfaces.add(surface)
            else:
                self._hide(surface, "replaced")
            identifier = f"{surface}-{next(self.ids)}"
            self.surface_ids[surface], self.anchors[surface] = identifier, anchor
            self.models[surface] = model.copy()
            if defer_focus or (self._defer_window_focus and surface in {"review", "settings", "memory", "onboarding"}):
                transition["defer_focus"] = True
            self._send("surface.show", type=surface, id=identifier, anchor=anchor, view_model=model, **transition)

    def _hide(self, surface, reason="dismissed", *, handoff=False):
        if surface in ("settings", "memory") and surface in self.surface_ids:
            self.memory.cancel_read()
            self.memory.report = ""
        if surface == "settings":
            if reason != "replaced":
                self.voice.leave()
            self.prompt_tools.reset()
            self._editing_profile = None
            self._leave_provider_page()
        if surface == "notice" and self.models.get("notice", {}).get("guide"):
            self.shortcut_guide = None
            self.core._chip["dot_guide"] = False
        if surface == "capsule" and self.edge_target is not None:
            self.edge_target = None
            chip = self.core._chip
            chip.update(visible=False, hiding=False, enter_at=None, leave_at=None,
                        last_hide_point=chip.get("anchor_point"))
        identifier = self.surface_ids.pop(surface, None)
        if self._window_focus and self._window_focus.identifier == identifier:
            self._window_focus = None
        self.anchors.pop(surface, None)
        self.models.pop(surface, None)
        self.focused_surfaces.discard(surface)
        if identifier and not handoff:
            self._send("surface.hide", id=identifier, reason=reason)
        return identifier

    def _hide_entries(self):
        self._hide("tab", "obstructed")
        self._hide("capsule", "obstructed")
        if self.dots is not None:
            self.dots.hide_entries()
            if self.dots.expanded:
                self.dots.close()

    def dispose(self):
        self.voice.leave()
        self.candidate_voice.leave()
        self.manual_draft = ""
        self.pending_confirm = self.prediction_target = self.gate = None
        self._window_focus = None
        self._dismiss_capsule_selection()
        self.continuation = None
        self.ready = False
        if self.edge_target:
            self._hide("capsule")
        self.closed = True
        if self.dots:
            if self.dots.expanded:
                self.dots.close()
            self.dots.hide_entries()
        if self.picker:
            self._dismiss_picker("application_closed")
        self._clear_kept()

    def disconnect(self):
        self.dispose()
        self.ready = False
        self.closed = True
        self.surface_ids.clear()
        self.anchors.clear()
        self.models.clear()
        self.focused_surfaces.clear()
        self.transport.close()
        if self.on_disconnect is not None:
            try:
                self.on_disconnect()
            except Exception:
                pass

    def receive(self, message):
        if self.closed:
            return
        try:
            value = validate(message, "from_shell")
        except ContractError:
            self.disconnect()
            return
        method, params = value.get("method"), value.get("params")
        if method == "shell.ready":
            if not self.ready:
                self.ready = True
                self.refresh_appearance()
            return
        if not self.ready or params is None:
            return
        self.tick()
        if method == "display.changed":
            self.last_display = params
            return
        identifier = params.get("surface_id", params.get("id"))
        surface = next((name for name, key in self.surface_ids.items() if key == identifier), None)
        if surface is None:
            return
        if method == "surface.closed":
            if self.pending_confirm and surface != "confirm":
                self._dismiss("confirm")
            self._dismiss(surface, source_window=params.get("source_window", 0),
                          source_activation=params.get("source_activation"))
        elif method == "surface.focus_changed":
            if "activation" in params:
                self._window_focus_ready(surface, params)
            elif surface == "review" and self.continuation:
                self._continuation_focus(self.continuation, params)
            else:
                if surface == "review" and params["focused"] and self._window_focus and self._window_focus.identifier == identifier:
                    self._window_focus = None
                (self.focused_surfaces.add if params["focused"] else self.focused_surfaces.discard)(surface)
        elif method == "intent":
            if surface == "review" and self._window_focus and self._window_focus.identifier == identifier:
                self._window_focus = None
            self._intent(surface, params["name"], params["args"], source_window=value.get("source_window", 0),
                         source_activation=value.get("source_activation"))

    def refresh_appearance(self):
        cfg = self.core._cfg
        theme = cfg.get("theme", "dark")
        preset = cfg.get("glass_preset", "frosted")
        self._send("theme.set", theme=theme if theme in {"dark", "light", "glass"} else "dark",
                   glass_preset=preset if preset in {"frosted", "liquid", "clear"} else "frosted",
                   transparency=cfg.get("transparency", True) is not False,
                   high_contrast=cfg.get("high_contrast", False) is True)
        self._send("locale.set", lang="zh" if self.core.UI_LANGUAGE.startswith("zh") else "en")

    def tick(self):
        now = self.clock()
        self.candidate_voice.check_focus()
        if self._window_focus and now >= self._window_focus.deadline:
            self._window_focus = None
        selection = self.capsule_selection
        if selection and (now >= selection.expires or not self.dots.matches(selection.origin)):
            self._dismiss_capsule_selection()
        continuation = self.continuation
        if continuation and continuation.phase == "opening" and now - continuation.opened_at > 2:
            self._dismiss_continuation()
            self.notice(self.core.tr("continuation_field_unavailable"), "warn")
        if self.pending_confirm and now >= self.pending_confirm.deadline:
            self._dismiss("confirm")
        if "notice" in self.surface_ids and now >= self.notice_until:
            self._dismiss("notice")
        if self.kept and now - self.kept[0] >= self.core.REOPEN_SECONDS:
            self._clear_kept()
            self._hide("menu", "expired")
            if "capsule" in self.surface_ids:
                self._show("capsule", {**self.models["capsule"], "has_result": False}, self.anchors["capsule"])
        if self.models.get("notice", {}).get("guide"):
            self.show_shortcut_guide()
        if self.toast and now >= self.toast_until:
            self.toast = self.toast_choice = self.undo_token = None
            self._hide("toast", "expired")
        if self.picker and self.picker.copied_until and now >= self.picker.copied_until:
            self.picker.copied_until = 0
            self._render_picker()

    def _geometry(self, point):
        monitor = self.monitor_at(point)
        if monitor is None:
            return None
        x, y = point
        return {"monitor": monitor, "field_rect": [x, y, x, y], "mode": "docked"}

    def _dismiss_capsule_selection(self):
        if self.capsule_selection is not None:
            self.capsule_selection = None
            self._hide("capsule")

    def _open_capsule_selection(self, anchor, origin, *, guide=False):
        if self.entry_blocked():
            return
        if not self.core.get_scenario():
            self._show_onboarding()
            return
        self._hide_entries()
        if origin is None:
            self.notice(self.core.tr("capsule_manual_selection"), "warn")
            return
        editor, check = origin
        state = self.capsule_selection = CapsuleSelectionState(editor, check, anchor, self.clock() + 30,
            tutorial_guide_epoch=self.tutorial.epoch if guide else None)
        self._read_capsule_selection(state)

    def _read_capsule_selection(self, state):
        core = self.core
        target, editor = state.origin.target, state.origin.editor
        phase = state.phase
        request = object()

        def live():
            return (self.ready and not self.closed and self.capsule_selection is state
                    and state.phase == phase and self.clock() < state.expires
                    and core._selection_target() == target)

        def capture():
            snapshot = None
            try:
                with core._selection_lock:
                    if live() and state.check() and live():
                        if phase == "selecting":
                            snapshot = core.select_current_field(target, editor, state.proof, is_live=live)
                        else:
                            snapshot = core.continuation_selection(target, editor=editor)
                        if (snapshot is not None and
                                (not live() or core.continuation_selection(target, editor=editor) != snapshot)):
                            snapshot = None
                if snapshot is not None:
                    draft, stamp, native = snapshot
                    if phase == "sending" and (fingerprint(draft), stamp, native) != state.proof:
                        snapshot = None
                    elif phase == "sending" or (phase == "opening" and draft):
                        request_started = False
                        dispatched = False

                        def generate():
                            nonlocal request_started, dispatched
                            core._capture_app(target)
                            anchor = core._selection_anchor(target)
                            with core._selection_lock:
                                if (not live() or core.continuation_selection(target, editor=editor) != snapshot
                                        or not live()):
                                    return
                            request_started = True
                            core._run_request(draft, anchor, request, target, validate_editor=state.check,
                                              source="whole_field" if phase == "sending" else None)
                            dispatched = True

                        admitted = core._admit_draft(draft)
                        if admitted:
                            core._guarded_request(request, generate)
                        self.post(lambda: self._finish_capsule_selection(state, None,
                            finished=request_started or not admitted, dispatched=dispatched))
                        return
            except Exception as exc:
                core.log(f"capsule selection: {type(exc).__name__}")
                snapshot = None
            self.post(lambda: self._finish_capsule_selection(state, snapshot))

        self.submit(capture)

    def _finish_capsule_selection(self, state, snapshot, *, finished=False, dispatched=False):
        # Presenting the picker can retire the capsule before this dispatch acknowledgment arrives.
        if dispatched and self.ready and not self.closed:
            self.tutorial.record("dot_action", "dot_optimize", epoch=state.tutorial_guide_epoch)
        if self.capsule_selection is not state:
            return
        if finished or snapshot is None or not self.dots.matches(state.origin):
            self._dismiss_capsule_selection()
            if not finished:
                self.notice(self.core.tr("capsule_manual_selection"), "warn")
            return
        draft, stamp, native = snapshot
        model = {"busy": False, "settings": False}
        if state.phase == "opening" and draft == "":
            state.phase, state.proof = "choice", snapshot
            model["selection_prompt"] = "choice"
            self.tutorial.record("dot_action", "dot_optimize", epoch=state.tutorial_guide_epoch)
        elif (state.phase == "selecting" and self.core._admit_draft(draft)
              and self._valid_continuation_prefix(draft)):
            state.phase, state.proof = "confirm", (fingerprint(draft), stamp, native)
            # A double click that survives the surface replacement is not consent to send.
            delay_ms = max(600, min(5000, int(self.core.user32.GetDoubleClickTime())))
            state.armed_at = self.clock() + delay_ms / 1000
            model.update(selection_prompt="confirm", selection_chars=len(draft), selection_delay_ms=delay_ms)
        else:
            self._dismiss_capsule_selection()
            return
        self._show("capsule", model, state.anchor)

    def _capsule_selection_action(self, state, name):
        if name == "dismiss":
            self._dismiss_capsule_selection()
        elif name == "select_current_field" and state.phase == "choice":
            state.phase = "selecting"
            self._hide("capsule")
            self._read_capsule_selection(state)
        elif (name == "optimize_selected_field" and state.phase == "confirm"
              and self.clock() >= state.armed_at):
            state.phase = "sending"
            self._hide("capsule")
            self._read_capsule_selection(state)

    def _dismiss_continuation(self):
        if self.continuation is not None:
            if self.settings_return is self.continuation:
                self.settings_return = None
                self._settings_return_review = False
            self.continuation = None
            self._hide("review")

    def _open_continuation(self, anchor):
        if self.entry_blocked() or self.dots is None:
            return
        origin = self.dots.capsule_origin()
        if origin is None:
            self.core.log("continuation_selection outcome=unverified")
            self.notice(self.core.tr("continuation_field_unavailable"), "warn")
            return
        editor, check = origin
        target = editor.target
        state = self.continuation = ContinuationState(target, anchor, self.clock(), tutorial_epoch=self.tutorial.epoch)
        self._hide_entries()
        core = self.core

        def capture():
            field, settings, memory = None, None, None
            try:
                with core._selection_lock:
                    if self.continuation is state and check() and self.continuation is state:
                        field = core.continuation_field(target, editor=editor.editor)
                if field is not None:
                    settings = core.continuation_settings()
                    if field.text.strip() and self._valid_continuation_prefix(field.text):
                        memory = core.continuation_preferences(field.text, settings)
            except Exception as exc:
                core.log(model_failure_log("continuation_selection", exc, task="continuation"))
                field = None
            else:
                if field is None and self.continuation is state:
                    core.log("continuation_selection outcome=unverified")
            self.post(lambda: self._show_continuation(state, field, settings, memory))

        self.submit(capture)

    def _show_continuation(self, state, field, settings, memory):
        if self.continuation is not state:
            return
        if field is None or self.core._selection_target() != state.target:
            if field is not None:
                self.core.log("continuation_selection outcome=unverified")
            self._dismiss_continuation()
            self.notice(self.core.tr("continuation_field_unavailable"), "warn")
            return
        if not self._valid_continuation_prefix(field.text):
            self._dismiss_continuation()
            self.notice(self.core.tr("continuation_size"), "warn")
            return
        state.settings, state.memory, state.phase = settings, memory, "input"
        if field.text:
            state.prefix, state.field = field.text, field
        else:
            self.core.log("continuation_selection outcome=manual_input")
        self._render_continuation(state)
        if state.field is not None and "review" in self.surface_ids:
            self.tutorial.record("continuation_prefill", epoch=state.tutorial_epoch)

    def _valid_continuation_prefix(self, prefix):
        return (len(prefix) <= min(self.core.MAX_CHARS, 12000) and "\0" not in prefix
                and not any(0xD800 <= ord(char) <= 0xDFFF for char in prefix))

    @staticmethod
    def _continuation_prefix(state, entered):
        if state.field is None:
            return entered
        original = state.field.text
        # A WebView textarea displays native CRLF as LF. Keep the original
        # bytes when the user leaves the source intact or only extends it.
        displayed = original.replace("\r\n", "\n").replace("\r", "\n")
        return original + entered[len(displayed):] if entered.startswith(displayed) else entered

    @staticmethod
    def _can_append_continuation(state):
        return bool(state.field and state.field.identity[0] != UIA_RANGE and not state.detached
                    and state.prefix.startswith(state.field.text))

    def _render_continuation(self, state):
        if self.continuation is not state or state.phase == "opening" or self.settings_return is state:
            return
        provider = state.settings.model.partition(":")[0]
        memory = "confirmed" if state.memory else "general"
        if state.phase == "input" and not state.memory:
            memory = "available" if self.core.continuation_preferences_enabled(state.settings) else "general"
        self._show("review", {"mode": "compare", "original": "", "candidates": [], "target": "none",
                              "can_replace": False, "continuation": {
                                  "phase": state.phase, "version": state.version, "prefix": state.prefix,
                                  "suffix": state.suffix, "from_editor": state.field is not None,
                                  "can_append": self._can_append_continuation(state),
                                  "editor_limits_known": bool(state.field and state.field.identity[0] not in UIA_BACKENDS),
                                  "detached": state.detached, "status": state.status, "memory": memory,
                                  "failure": state.failure,
                                  **({"writeback_reason": state.writeback_reason} if state.writeback_reason else {}),
                                  "route": f"{PROVIDER_NAMES.get(provider, provider)} · {model_name(state.settings.model)}",
                              }}, state.anchor)

    def _refresh_continuation_settings(self):
        state = self.continuation
        if not state or state.phase not in {"input", "ready"}:
            return
        if not self.core.continuation_current(state.settings, state.memory):
            state.version += 1
            state.settings = self.core.continuation_settings()
            state.memory = self.core.continuation_preferences(state.prefix, state.settings) if state.prefix else None
            state.suffix, state.phase = "", "input"
            state.status = "selection_changed" if state.detached else "preferences_changed"
            state.failure = ""
            state.writeback_reason = None
        if state.phase == "input":
            self._render_continuation(state)

    def _continuation_focus(self, state, event):
        hwnd = event.get("window")
        if event.get("presented"):
            if state.window is None and self._valid_continuation_window(hwnd):
                state.window = hwnd
                if state.returning_from_settings:
                    state.returning_from_settings = False
                    self._sync_continuation_focus(state)
                elif self.core._selection_target() == state.target:
                    self._activate_continuation(state)
                elif not self._continuation_foreground(state):
                    self._detach_continuation(state)
            return
        if not hwnd or hwnd != state.window:
            return
        if not event["focused"]:
            expected, state.expected_blur = state.expected_blur, False
            if not (expected and event.get("other") == state.target[0]):
                self._detach_continuation(state)
        self._sync_continuation_focus(state)

    def _detach_continuation(self, state):
        if state.field is not None and not state.detached:
            state.detached = True
            if state.phase in {"input", "ready"}:
                state.version += 1
                state.status = "selection_changed"
                state.writeback_reason = None
                self._render_continuation(state)

    def _valid_continuation_window(self, hwnd):
        return self.core._is_visible_shell_window(hwnd, getattr(self.transport, "pid", None))

    def _continuation_foreground(self, state):
        return bool(state.window and self.core.user32.GetForegroundWindow() == state.window
                    and self._valid_continuation_window(state.window))

    def _sync_continuation_focus(self, state):
        if self._continuation_foreground(state):
            self.focused_surfaces.add("review")
        else:
            self.focused_surfaces.discard("review")

    def _activate_continuation(self, state):
        def permitted():
            return (self.ready and not self.closed and self.continuation is state and "review" in self.surface_ids
                    and self._valid_continuation_window(state.window)
                    and self.core._selection_target() == state.target)

        if permitted():
            self.core._restore_focus(state.window, source=state.target[0], check=permitted)
        self._sync_continuation_focus(state)

    def _live_continuation(self, state, version):
        return self.ready and not self.closed and self.continuation is state and state.version == version

    def _restore_continuation_editor(self, state):
        if state.detached or not self._continuation_foreground(state):
            return False
        # Retire this allowance when the actual shell transition is received, which
        # may happen after the worker has finished and Review is foreground again.
        state.expected_blur = True
        restored = self.restore_editor(state.target, source=state.window)
        if not restored and self._continuation_foreground(state):
            state.expected_blur = False
        return restored

    def _resume_continuation(self, state):
        if state.handoff and not state.detached:
            self._activate_continuation(state)
        state.handoff = False

    def _continuation_action(self, state, args, *, source_window=0, source_activation=None):
        if args["version"] != state.version or not self._continuation_foreground(state):
            return
        action = args["action"]
        if action == "providers" and state.phase == "input" and state.failure:
            prefix = self._continuation_prefix(state, args.get("prefix", ""))
            if not self._valid_continuation_prefix(prefix):
                state.status = "input_budget"
                self._render_continuation(state)
                return
            state.prefix = prefix
            self._open_settings("providers", provider=state.settings.model.partition(":")[0], return_to=state,
                                source_window=source_window, source_activation=source_activation)
        elif action == "send" and state.phase == "input":
            if not state.detached:
                self._send_continuation(state, args.get("prefix", ""))
        elif state.phase == "ready" and action in {"append", "copy_suffix", "copy_draft"}:
            if action != "append" or self._can_append_continuation(state):
                self._transfer_continuation(state, action)

    def _send_continuation(self, state, entered):
        core = self.core
        prefix = self._continuation_prefix(state, entered)
        if not prefix.strip() or not self._valid_continuation_prefix(prefix):
            state.status = "input_budget"
            self._render_continuation(state)
            return
        state.prefix = prefix
        if self.continuation_request is not None:
            state.status = "busy"
            self._render_continuation(state)
            return
        state.version += 1
        version = state.version
        ticket = self.continuation_request = (state, version)
        state.tutorial_epoch = self.tutorial.epoch
        state.phase, state.status, state.failure, state.writeback_reason = "generating", "", "", None
        if state.field is None:
            state.memory = None
        state.handoff = state.field is not None
        self._render_continuation(state)
        restored = not state.handoff or self._restore_continuation_editor(state)

        def prepare():
            settings, memory, status = state.settings, state.memory, ""
            try:
                if state.field is not None:
                    with core._selection_lock:
                        if (not self._live_continuation(state, version)
                                or not restored
                                or core.continuation_field(state.target) != state.field):
                            status = "selection_changed"
                if not status:
                    settings = core.continuation_settings()
                    memory = core.continuation_preferences(prefix, settings)
                    if settings != state.settings or (state.field and memory != state.memory):
                        status = "preferences_changed"
            except Exception as exc:
                core.log(model_failure_log("continuation_prepare", exc, task="continuation"))
                status = "failed"
            self.post(lambda: self._start_continuation_request(ticket, prefix, settings, memory, status))

        self.submit(prepare)

    def _start_continuation_request(self, ticket, prefix, settings, memory, status):
        state, version = ticket
        if not self._live_continuation(state, version):
            self._finish_continuation(ticket, "", "")
            return
        self._resume_continuation(state)
        if state.detached or status == "selection_changed":
            state.detached = True
            status = "selection_changed"
        state.settings, state.memory = settings, memory
        if status:
            self._finish_continuation(ticket, "", status, "local_processing" if status == "failed" else "")
            return
        self._render_continuation(state)

        def generate():
            suffix, error, failure = "", "", ""
            try:
                suffix = self.core.run_continuation(
                    prefix, settings, memory, lambda: not self._live_continuation(state, version))
            except Exception as exc:
                self.core.log(model_failure_log("continuation_generate", exc, task="continuation"))
                code = model_failure_code(exc)
                if code == "cancelled":
                    try:
                        if not self.core.continuation_current(settings, memory):
                            code = "preferences_changed"
                    except Exception as check_error:
                        self.core.log(model_failure_log("continuation_finalize", check_error, task="continuation"))
                        code = "rewrite_error"
                error = RESULT_ERRORS.get(code, code if code in {
                    "preferences_changed", "input_budget", "invalid_response"} else "failed")
                if error not in {"preferences_changed", "input_budget"}:
                    failure = self._failure_reason(code)
            self.post(lambda: self._finish_continuation(ticket, suffix, error, failure))

        self.submit(generate)

    def _finish_continuation(self, ticket, suffix, status, failure=""):
        if self.continuation_request is ticket:
            self.continuation_request = None
            active = self.continuation
            if active and active.phase == "input" and active.status == "busy":
                active.status = ""
                self._render_continuation(active)
        state, version = ticket
        if not self._live_continuation(state, version):
            return
        if suffix:
            try:
                if not self.core.continuation_current(state.settings, state.memory):
                    suffix, status = "", "preferences_changed"
            except Exception as exc:
                self.core.log(model_failure_log("continuation_finalize", exc, task="continuation"))
                suffix, status, failure = "", "failed", "local_processing"
        state.version += 1
        state.suffix, state.phase = suffix, "ready" if suffix else "input"
        if suffix and state.field is not None and not state.detached:
            self.tutorial.record("continuation", epoch=state.tutorial_epoch)
        state.status = status or ("selection_changed" if state.detached else "")
        state.failure = failure
        if status == "preferences_changed":
            self._refresh_continuation_settings()
        else:
            self._render_continuation(state)

    def _transfer_continuation(self, state, action):
        core = self.core
        tutorial_epoch = self.tutorial.epoch
        state.version += 1
        version = state.version
        state.phase, state.status = "transferring", ""
        state.writeback_reason = None
        state.handoff = action == "append"
        prefix, suffix = state.prefix, state.suffix
        self._render_continuation(state)
        restored = not state.handoff or self._restore_continuation_editor(state)

        def permitted():
            return (self._live_continuation(state, version)
                    and core.continuation_current(state.settings, state.memory))

        def complete(status, token=None, *, reason=None):
            self.post(lambda: self._finish_continuation_transfer(
                state, version, status, token, action=action, epoch=tutorial_epoch, reason=reason))

        def transfer():
            try:
                if not permitted():
                    complete("preferences_changed")
                    return
                if not restored:
                    complete("selection_changed")
                    return
                if action == "append":
                    def report(kind, _app, token=None, copied=False, *, reason=None):
                        status = {"copy_only": "selection_changed", "append_blocked": "append_blocked",
                                  "verified": "appended"}.get(kind, "append_unconfirmed")
                        if kind == "copy_only" and reason in CLIPBOARD_REFUSALS:
                            status = "clipboard_refused"
                        complete(status, token, reason=reason)
                    core._apply_choice(state.field.text, prefix + suffix, state.target,
                                       continuation=state.field,
                                       validate_editor=lambda: not state.detached and permitted(), report_outcome=report)
                    return
                with core._selection_lock:
                    if not self._continuation_foreground(state) or not permitted():
                        complete("selection_changed")
                        return
                    text = suffix if action == "copy_suffix" else prefix + suffix
                    core.set_clipboard_text(text)
                    complete("copied" if core._clipboard_holds(text) else "copy_failed")
            except Exception:
                complete("append_unconfirmed" if action == "append" else "copy_failed")

        self.submit(transfer)

    def _finish_continuation_transfer(self, state, version, status, token, *, action=None, epoch=None, reason=None):
        if status == "appended" and token:
            if self._live_continuation(state, version):
                self.tutorial.record("append", epoch=epoch)
                self._dismiss_continuation()
            if self.ready and not self.closed and self.core.undo_state.remaining(token):
                self.notice(self.core.tr("continuation_appended"), "ok", token=token,
                            duration=self.core.undo_state.remaining(token),
                            action={"intent": "undo", "label": self.core.tr("undo")})
            return
        if not self._live_continuation(state, version):
            return
        if status == "copied" and action == "copy_suffix":
            self.tutorial.record("suffix_copy", epoch=epoch)
        self._resume_continuation(state)
        state.version += 1
        state.status = status
        state.writeback_reason = reason if reason in CLIPBOARD_REFUSALS else None
        if status == "preferences_changed":
            state.settings = self.core.continuation_settings()
            state.suffix, state.memory, state.phase = "", None, "input"
        else:
            state.phase = "ready"
            if status in {"selection_changed", "append_blocked", "append_unconfirmed"}:
                state.detached = state.field is not None
        self._render_continuation(state)

    def entry_blocked(self):
        # A settings window left in the background is not an active dialog.
        # Only allow the exception for a fresh, independently matched external
        # editor. A consent gate, confirmation or active result always wins.
        blockers = VISIBLE_BLOCKERS.intersection(self.surface_ids)
        if (self.continuation or self.capsule_selection or self.core._chip["busy"]
                or blockers - {"settings", "memory"}):
            return True
        if not blockers:
            return False
        sample = getattr(self.dots, "context", None)
        return not (sample and self.dots.current(sample)
                    and self.core._selection_target() == sample.target)

    def show_entry(self, anchor, *, capsule=False, side=None):
        if self.entry_blocked():
            return
        options = {"entry_side": side} if side else {}
        if capsule:
            self._show("capsule", {"busy": False, "settings": True, "has_result": bool(self.kept),
                                   "voice_draft": self._manual_available(),
                                   "continuation": True, **options}, anchor)
        else:
            self._show("tab", {"docked": anchor["mode"] == "docked",
                               "shortcut": self.core.optimize_shortcut().split("+"), **options}, anchor)

    def show_shortcut_guide(self, origin=None):
        from .web_hotkeys import RECOMMENDED
        tab = self.surface_ids.get("tab")
        if origin is not None and tab:
            self.shortcut_guide = ShortcutGuideState(tab, origin)
        state = self.shortcut_guide
        if not state:
            return
        if tab != state.tab or not self.dots.guide_current(state.origin):
            self._dismiss("notice")
            return
        keyboard = getattr(self.core, "_web_hotkeys", None)
        keys = keyboard.view() if keyboard else {}
        guide = dict(shortcuts=keys.get("shortcuts", dict(RECOMMENDED)),
                     states=keys.get("shortcut_states", dict.fromkeys(RECOMMENDED, "inactive")),
                     fallback=bool(keys.get("capsule_fallback")), has_result=bool(self.kept),
                     updating=keys.get("shortcut_result") == "pending",
                     exit_ready=bool(self.quit_app and getattr(self.core, "_exit_guard_ready", lambda: False)()))
        old = self.models.get("notice", {}).get("guide", {})
        if state.kept is self.kept and all(old.get(key) == value for key, value in guide.items()):
            return
        state.kept = self.kept
        guide["token"] = uuid4().hex
        self.notice_until = float("inf")
        self._show("notice", {"text": self.core.tr("shortcuts"), "level": "info", "guide": guide},
                   self.anchors["tab"])
        self.core._chip["dot_guide"] = guide["token"]

    def _shortcut_guide_action(self, action, token, source_window):
        state = self.shortcut_guide
        guide = self.models.get("notice", {}).get("guide")
        if not state or not guide or token != guide["token"] or source_window != state.origin.foreground:
            return
        # Registration and the exit guard can change after the event's normal tick.
        self.show_shortcut_guide()
        if self.models.get("notice", {}).get("guide", {}).get("token") != token:
            return
        if action == "quit":
            if not guide["exit_ready"]:
                return
        elif guide["updating"] or guide["states"].get(action) != "active" or not guide["shortcuts"].get(action):
            return
        if action == "reopen" and (not self.kept or self.kept is not state.kept):
            return
        anchor = self.anchors["tab"]
        origin = self.dots.guide_origin(state.origin) if action == "optimize" else None
        if action == "optimize" and origin is None:
            return
        self._dismiss("notice")  # One accepted action consumes the currently painted guide.
        if action == "optimize":
            self._open_capsule_selection(anchor, origin, guide=True)
        elif action == "capsule":
            self.dots.open(guide_origin=state.origin)
            if "capsule" in self.surface_ids:
                self.tutorial.record("dot_action", "dot_capsule")
        elif action == "reopen":
            self._reopen()
            if "result" in self.surface_ids:
                self.tutorial.record("dot_action", "dot_reopen")
        elif action == "settings":
            self._open_settings(source_window=source_window)
            if "settings" in self.surface_ids or "memory" in self.surface_ids:
                self.tutorial.record("dot_action", "dot_settings")
        elif action == "quit":
            self.tutorial.record("dot_action", "dot_quit")
            self.quit_app()

    def notice(self, text, level="info", *, action=None, duration=None, token=None):
        if not text:
            return
        self._dismiss("notice")  # retire old click IDs, including any undo capability
        self.notice_token = token
        self.notice_until = self.clock() + (duration if duration is not None else
                                           8 if level in {"warn", "err"} else 3.5)
        model = {"level": level if level in {"info", "ok", "warn", "err"} else "info",
                 "text": str(text)[:400]}
        if action:
            model["action"] = action
        self._show("notice", model)

    def _undo_offer(self, token, copy_only=False):
        remaining = self.core.undo_state.remaining(token)
        if remaining:
            self.notice(self.core.tr("undo_refused" if copy_only else "undo_review"),
                        "warn" if copy_only else "ok", token=token, duration=remaining,
                        action={"intent": "copy" if copy_only else "undo",
                                "label": self.core.tr("undo_copy_original" if copy_only else "undo")})

    def _submit_undo(self, token):
        self.undo_token = token
        voice = self._tutorial_voice_undo == (token, self.tutorial.epoch)
        self._tutorial_undo = (token, self.tutorial.epoch, "voice_append_undo" if voice else "")
        self.submit(lambda: self.core.undo_optimization(token))

    def _ask(self, message, label, accepted, *, danger=False, picker=None, source_window=0):
        # Never wait in an input or UI callback. Close, timeout and disconnect discard the action.
        if self.pending_confirm or self.closed or not self.ready or (picker is not None and self.picker is not picker):
            return
        if picker is not None and self.candidate_voice.interrupt():
            self._render_picker()
        confirmation = Confirmation(self.clock() + 120, accepted, picker)
        self.pending_confirm = confirmation
        if picker is not None:
            # Passive results are topmost. Keep their state while allowing the confirmation to receive clicks.
            self._hide("result", "obstructed")
        self._show("confirm", {"message": message, "label": label, "danger": danger}, defer_focus=picker is not None)
        if picker is not None and type(source_window) is int and source_window > 0:
            self._request_window_focus("confirm", source_window, self.clock() + WINDOW_FOCUS_TIMEOUT,
                                       still_current=lambda: self.pending_confirm is confirmation and self.picker is picker)

    def _finish_confirmation(self, *, accept=False):
        confirmation, self.pending_confirm = self.pending_confirm, None
        self._hide("confirm")
        if confirmation is None:
            return
        accepted = accept and self.clock() < confirmation.deadline
        previous_focus_policy = self._defer_window_focus
        if confirmation.picker is not None:
            self._defer_window_focus = True
        try:
            if accepted:
                confirmation.accept()
            if (confirmation.picker is not None and self.picker is confirmation.picker
                    and (not accepted or not {"result", "review"}.intersection(self.surface_ids))):
                self._render_picker()
        finally:
            self._defer_window_focus = previous_focus_policy

    def _ask_provider(self, provider, settings, accepted, *, picker, source_window=0):
        tr = self.core.tr
        parts = [tr("provider_confirm", provider=PROVIDER_NAMES.get(provider, provider))]
        for key, label in (("profile", "provider_profile_data"), ("style", "provider_style_data"),
                           ("aoi", "aoi_provider_data")):
            if getattr(settings, key, None):
                parts.append(tr(label))
        self._ask("\n\n".join(parts), tr("generate"), accepted, picker=picker, source_window=source_window)

    def _prediction_action(self, name):
        text = self.models.get("prediction", {}).get("text")
        target = self.prediction_target
        if not text or name not in {"copy", "insert"}:
            return
        core = self.core
        self._dismiss("prediction")

        def apply():
            with core._selection_lock:
                if self.closed or not self.ready:
                    return
                try:
                    if name == "insert" and (not target or target != core._selection_target()):
                        core.show_toast(core.tr("dot_no_text"), "warn")
                        return
                    core.set_clipboard_text(text)
                    if core.get_clipboard_text() != text:
                        raise ValueError()
                    if name == "copy":
                        core.show_toast(core.tr("copied"), "ok")
                    elif not self.closed and target == core._selection_target():
                        core.tap_ctrl(core.VK_V)
                    else:
                        core.show_toast(core.tr("paste_error"), "warn")
                except Exception:
                    core.show_toast(core.tr("clipboard_error"), "err")
        self.submit(apply)

    def dispatch(self, event):
        if self.closed:
            return
        kind, *args = event
        self.tick()
        if kind == "picker":
            self._open_picker(*args)
        elif kind == "picker_update":
            self._picker_update(*args)
        elif kind == "session_event":
            ids, state = args
            picker = self.picker
            if picker and picker.session and picker.session.is_current_attempt(ids):
                if state in {"success", "cached"}:
                    self._tutorial_generation(picker, ids)
                self._render_picker()
        elif kind == "picker_gate":
            self._dismiss_continuation()
            self._dismiss_picker("replaced")
            self.gate = GateState(*args)
            self._show_gate()
        elif kind == "picker_gate_failed" and self.gate and args[0] is self.gate.request:
            self.gate.busy, self.gate.read_failed = False, True
            self._show_gate()
            self.notice(self.core.tr("selection_unreadable"), "warn")
        elif kind == "replace_outcome":
            self._show_outcome(*args)
        elif kind == "undo_offer":
            self._undo_offer(*args)
        elif kind == "undo_result":
            token, result = args
            if token == self.undo_token:
                tutorial_token, epoch, voice_event = self._tutorial_undo
                self._tutorial_undo = (None, None, "")
                if result == "undo_restored" and tutorial_token == token:
                    self.tutorial.record("undo", voice_event, epoch=epoch)
                if result == "undo_refused" and self.core.undo_state.remaining(token):
                    self._undo_offer(token, True)
                else:
                    self._dismiss("toast")
                    self.notice(self.core.tr(result), "ok" if result == "undo_restored" else "warn")
        elif kind == "fresh_selection":
            self._finish_selection(*args)
        elif kind == "chip_busy":
            self._chip_busy(*args)
        elif kind == "chip_track":
            self._chip_track(*args)
        elif kind == "close_picker":
            self._dismiss_picker()
        elif kind == "restore_settings":
            self._open_settings(source_window=args[0] if args else None)
            if len(args) == 2 and args[1] == "shortcut" and {"settings", "memory"} & self.surface_ids.keys():
                self.tutorial.record("shortcut")
        elif kind == "settings":
            self._show_settings()
        elif kind == "shortcut_conflict":
            # An explicit tray/duplicate-launch restore may have already
            # brought up a form while startup was finishing.
            if not {"confirm", "onboarding", "memory", "settings"}.intersection(self.surface_ids):
                self._show_settings("shortcuts")
        elif kind == "shortcuts_changed":
            if "settings" in self.surface_ids and self.settings_page == "shortcuts":
                self._show_settings()
        elif kind == "guide_shortcut":
            self._shortcut_guide_action(*args)
        elif kind == "web_shortcut" and not self.pending_confirm:
            action, target = args
            if not self.core.get_scenario():
                self._show_onboarding()
            elif action == "capsule" and self.dots:
                self.dots.request_open(target)
            elif action == "reopen" and not (self.picker or self.gate or self.prediction_target or self.continuation):
                if self.kept:
                    self._reopen()
                else:
                    self.notice(self.core.tr("web_no_result"), "info")
        elif kind == "onboarding":
            if "onboarding" not in self.surface_ids:
                self.onboarding_step = 0
                self.onboarding_choice = {"scenario": None, "overlay_mode": "compact"}
            self._show_onboarding()
        elif kind == "provider_result":
            self._provider_result(*args)
        elif kind in {"toast", "progress"}:
            if args and args[0] == self.core.tr("startup") and self.core.get_scenario():
                keyboard = getattr(self.core, "_web_hotkeys", None)
                shortcut = self.core.optimize_shortcut()
                message = self.core.tr("web_ready", shortcut=shortcut)
                if keyboard and not keyboard.active("optimize"):
                    message = self.core.tr("web_conflict")
                self.notice(f"{build_label()}\n{message}", "info", duration=6,
                            action={"intent": "settings", "label": self.core.tr("settings")})
            else:
                self.notice(*args)
        elif kind == "prediction":
            if self.continuation is None:
                self._dismiss("notice")
                self.prediction_target = args[1] if len(args) > 1 else None
                self._show("prediction", {"text": args[0] or "", "can_insert": bool(self.prediction_target)})
        elif kind == "dot_outside_press":
            if self.dots:
                self.dots.outside_mouse_down(args[0])
        else:
            self.core.log(f"web: unhandled event {kind}")

    def _chip_busy(self, request, busy):
        active = self.core._chip["busy"]
        (active.add if busy else active.discard)(request)
        if busy:
            self._hide_entries()
        elif not active and self.dots is not None:
            self.dots.reserved = False
        if self.gate and request is self.gate.request and not busy:
            self.gate.busy = False
            self._show_gate()
        if not busy and self._manual_request is request:
            self._manual_finished(request)

    def _chip_track(self, found):
        if self.capsule_selection is not None or trigger_mode(self.core._cfg) != "legacy":
            return
        if not found:
            # A denial/blur ends the old dwell even when no capsule was visible.
            self.core._chip.update(dwell_since=None, dwell_origin=None, enter_at=None)
            self.edge_dismissed = None
        elif self.edge_dismissed is not None:
            sample = getattr(self.dots, "context", None)
            if sample and self.edge_dismissed == (sample.target, sample.editor):
                return
            self.edge_dismissed = None

        def show(rect, **_options):
            if self.dots:
                target = self.dots.show_edge_capsule(rect)
                if target:
                    self.edge_target = target
                else:
                    self._hide("capsule")

        self.core._track_capsule(found, ensure=lambda: None, show=show,
                                 hide=lambda: self._hide("capsule"), cool=lambda _cool: None,
                                 picker_open=self.entry_blocked,
                                 web_over_pill=self.dots.over_edge_capsule if self.dots else None)

    def _show_gate(self):
        gate = self.gate
        self._show("gate", {"app": self.core._target_app(gate.target) or self.core.tr("app_unknown"),
                            "draft": gate.draft, "busy": gate.busy, "read_failed": gate.read_failed},
                   self._geometry(gate.point))

    def _gate_action(self, name):
        gate = self.gate
        if gate is None or gate.busy:
            return
        if name == "gate_send":
            self._dismiss("gate")
            self.submit(lambda: self.core.optimize_clipboard_text(gate.draft, gate.point, gate.request))
        else:
            gate.busy = True
            self._show_gate()
            self.submit(lambda: self.core.read_gated_selection(gate.point, gate.request, gate.target))

    def _open_picker(self, draft, anchor, request, target=None, session=None, source=None,
                     validate_editor=None, launch=None):
        self._dismiss_continuation()
        self._dismiss("gate")
        self._dismiss("notice")
        self._dismiss_picker("replaced")
        self._clear_kept()
        self._dismiss("toast")
        self._hide("menu")
        manual = source == "manual"
        picker = PickerState(draft, self._geometry(anchor), request,
                             target if source not in {"clipboard", "manual"} else None,
                             session, validate_editor if source not in {"clipboard", "manual"} else None,
                             manual=manual, tutorial_epoch=self.tutorial.epoch,
                             tutorial_source=source or ("selection" if target else ""))
        if picker.target and picker.validate_editor:
            picker.voice_origin = picker.target, picker.validate_editor
        picker.mode = "refine" if self.core.get_overlay_mode() == "adjust" else "compact"
        if session is None:
            picker.candidates = [
                self._candidate(index, self.core.slot_model(index), self.core.VERBOSITY_RULES[self.core.slot_verbosity(index)],
                                uuid4().hex)
                for index in range(self.core.active_slots())
            ]
        else:
            picker.generation_tokens = {key: uuid4().hex for key in session.candidate_ids}
        self.picker = picker
        self._render_picker()
        if launch is not None:
            def start():
                if self.ready and not self.closed and self.picker is picker and not picker.stopped:
                    try:
                        self.submit(launch)
                    except Exception as exc:
                        for _, slot in session.snapshot():
                            if slot.pending is not None:
                                self.core.fail_enhancement(session, slot.pending, "candidate_initial", exc)
                        self._render_picker()
            self.post(start)

    @staticmethod
    def _candidate(index, model, depth, token):
        return {"text": "", "model": model, "detail": "Concise" if depth == "quick" else "Detailed",
                "style": STYLES[index % len(STYLES)], "status": "waiting", "version": 0, "versions": 0,
                "candidate_token": token}

    @staticmethod
    def _failure_reason(code):
        if code in DIRECT_FAILURES:
            return code
        return provider_failure_reason(ModelError(code))

    def _picker_update(self, request, index, text, state):
        picker = self.picker
        if not picker or picker.session or request is not picker.request or not 0 <= index < len(picker.candidates):
            return
        if picker.stopped:
            return
        if text and state in {"success", "cached"}:
            self.tutorial.record(picker.tutorial_source, epoch=picker.tutorial_epoch)
        status = {"cached": "ready", "success": "ready", "streaming": "streaming", "timeout": "timeout"}.get(state, "failed")
        card = picker.candidates[index]
        if (card["text"], card["status"]) != (text, status):
            card.update(text=text, status=status, candidate_token=uuid4().hex)
            if status == "ready" and text == picker.original:
                card["same_as"] = "original"
            else:
                card.pop("same_as", None)
        self._render_picker()

    def _tutorial_generation(self, picker, ids):
        if self.tutorial.epoch is None:
            return
        version = picker.session.selected(ids.candidate_id)
        if version is None or version.id != ids.version_id:
            return
        entry = picker.tutorial_iterations.get(ids.candidate_id)
        if entry and entry[0] == ids:
            _, epoch, event = entry
            self.tutorial.record(event, epoch=epoch)
        if version.action == "initial":
            self.tutorial.record(picker.tutorial_source, epoch=picker.tutorial_epoch)

    def _tutorial_voice_result(self, picker, index):
        if not picker.session or self.tutorial.epoch is None:
            return False
        key = picker.session.candidate_ids[index]
        entry = picker.tutorial_iterations.get(key)
        version = picker.session.selected(key)
        return bool(entry and version and entry[0].version_id == version.id
                    and entry[1] is self.tutorial.epoch and entry[2] == "voice_rewrite")

    def _current_candidates(self, picker, snapshots=None):
        if not picker.session:
            return picker.candidates
        session = picker.session
        candidates = []
        for index, (key, slot) in enumerate(session.snapshot() if snapshots is None else snapshots):
            selected, pending, versions = slot.selected, slot.pending, slot.versions
            settings = selected.settings if selected else pending.settings if pending else slot.settings
            error, attempt = slot.error, slot.failed_request
            token = f"{session.id}:{key}:{selected.id if selected else ''}"
            entry = self._candidate(index, settings.model, settings.depth, token)
            entry["generation_token"] = picker.generation_tokens[key]
            if picker.next_model is not None:
                entry["next_model"] = picker.next_model
            if selected is not None:
                entry.update(text=selected.text, status="ready", version=versions.index(selected) + 1,
                             versions=len(versions))
                if selected.same_as:
                    entry["same_as"] = selected.same_as
                if pending:
                    entry["iteration"] = "updating"
                elif error:
                    entry["iteration"] = ITERATION_ERRORS.get(error, "failed")
            elif pending:
                state = "streaming" if slot.preview else "waiting" if slot.claimed else "queued"
                entry.update(text=slot.preview, status=state)
            elif error in CANCELLATIONS:
                entry["status"] = "cancelled"
            elif error is None:
                entry["status"] = "queued"
            else:
                entry["status"] = "timeout" if error == "timeout" else "failed"
            if error and not pending:
                route = attempt.settings.model if attempt else settings.model
                entry["failure"] = dict(reason=self._failure_reason(error), model=route,
                                        can_retry=bool(attempt and error not in UNRETRYABLE
                                                       and attempt.base_id == (selected.id if selected else None)))
                if attempt:
                    entry["failure"]["attempt"] = attempt.ids.request_id
            candidates.append(entry)
        return candidates

    @staticmethod
    def _visible(picker, card):
        return (picker.mode != "compact"
                or ((picker.style == "all" or picker.style == card["style"])
                    and (picker.detail == "all" or picker.detail == card["detail"])))

    def _render_picker(self):
        picker = self.picker
        if picker is None or self.settings_return is picker:
            return
        if self.pending_confirm and self.pending_confirm.picker is picker:
            return
        session = picker.session
        snapshots = session.snapshot() if session else None
        entries = self._current_candidates(picker, snapshots)
        ready = [index for index, card in enumerate(entries) if card["status"] == "ready"]
        visible = [index for index in ready if self._visible(picker, entries[index])]
        if visible and picker.selected not in visible:
            picker.selected = visible[0]
        selected = entries[picker.selected] if entries else None
        if picker.guard_check and (picker.mode != "guard" or selected is None
                                   or picker.guard_check[0] != selected["candidate_token"]):
            picker.guard_check = None
        copy_selected = selected is not None and selected["candidate_token"] == picker.copy_token
        copied = copy_selected and picker.copied_until > self.clock()
        copy_failed = copy_selected and picker.copy_failed
        pending = any(card["status"] in PENDING or card.get("iteration") == "updating" for card in entries)
        failed = [card for card in entries if card["status"] in {"failed", "timeout"}]
        cancelled = any(card["status"] == "cancelled" for card in entries)
        state = ("copyfail" if copy_failed and not pending and not failed and not cancelled else
                 "generating" if pending else "partial" if ready and (failed or cancelled) else
                 "ready" if ready else "cancelled" if cancelled else
                 "timeout" if failed and all(card["status"] == "timeout" for card in failed) else "provider")
        target = "none"
        retry = bool(picker.replace_retry and selected and selected["status"] == "ready"
                     and selected.get("iteration") != "updating"
                     and picker.replace_retry == (selected["candidate_token"], selected.get("generation_token")))
        if picker.manual:
            picker.target = picker.fresh = picker.failed_app = None
        elif picker.target:
            target = {"app": self.core._target_app(picker.target) or self.core.tr("app_unknown")}
            if getattr(picker.validate_editor, "editor_limits_unknown", False) is True:
                target["limits_unknown"] = True
            if picker.fresh:
                target["fresh"] = picker.fresh if len(picker.fresh) <= 48 else picker.fresh[:47] + "…"
        elif picker.failed_app:
            target = {"app": picker.failed_app, "fail": True}
        if isinstance(target, dict) and picker.writeback_reason:
            target["writeback_reason"] = picker.writeback_reason
            if retry:
                target["retry_replace"] = True
        shared = {"original": picker.original, "candidates": entries, "target": target,
                  "can_replace": bool(visible and picker.target and not picker.selection_pending
                                      and (picker.replace_retry is None or retry)
                                      and not picker.manual), "sel": picker.selected}
        if picker.manual:
            shared["manual"] = True
        version = None
        if session:
            _, slot = snapshots[picker.selected]
            version = slot.selected
            selected_settings = version.settings if version else slot.settings
            shared["engineering"] = selected_settings.engineering
            shared["audit"] = {
                "provider": str(selected_settings.model).split(":", 1)[0],
                "model": selected_settings.model,
                "request_count": len(entries),
                "professional_mode": selected_settings.engineering,
                "memory_included": bool(selected_settings.aoi),
                "profile_included": bool(selected_settings.profile),
                "failure": str(slot.error or ""),
            }
            shared["available_models"] = [dict(id=identity, title=model_name(identity))
                                          for identity, model in MODELS.items()
                                          if {"regenerate", "switch_model"}.issubset(model.tasks)]
            shared["batch_token"] = picker.batch_token
        if session and selected is not None:
            mode = picker.mode if ready else "compact"
            shared["candidate_voice"] = self.candidate_voice.view(picker, selected, mode)
        if state == "provider" and session:
            errors = [slot.error for _, slot in snapshots]
            if errors and all(error == errors[0] for error in errors):
                state = RESULT_ERRORS.get(errors[0], "provider")
        if picker.mode != "compact" and ready:
            checked = picker.guard_check is not None
            issues = picker.guard_check[1] if checked else ()
            shared.update(guard_checked=checked, issues=findings(issues), findings=len(issues),
                          constraints=constraints(picker.original)
                          if checked and version and version.settings.engineering != "off" else [])
            if version:
                shared.update(review_actions(picker, entries))
            shared.update(editing=picker.editing, updating=bool(session and slot.pending),
                          iteration_error=bool(session and slot.error),
                          copied=copied, copy_failed=copy_failed)
            self._show("review", {**shared, "mode": picker.mode}, picker.anchor)
            return
        provider = selected["model"].partition(":")[0] if selected else ""
        self._show("result", {**shared, "live": True,
                              "provider_label": PROVIDER_NAMES.get(provider) or self.core.tr("app_unknown"),
                              "state": state, "styleF": picker.style, "detailF": picker.detail,
                              "style_menu": picker.style_menu, "reopened": picker.reopened or False,
                              "copied": copied}, picker.anchor)

    def _clear_kept(self):
        self.replace_ticket = None
        if self.kept:
            _, picker = self.kept
            self.kept = None
            if picker.session:
                picker.session.close()

    def _dismiss_picker(self, reason="window_closed"):
        picker, self.picker = self.picker, None
        self.candidate_voice.leave()
        if picker is None:
            return
        session = picker.session
        if session:
            self.core.cancel_enhancements(session, reason)
        if self.pending_confirm and self.pending_confirm.picker is picker:
            self._finish_confirmation()
        if self.settings_return is picker:
            self.settings_return = None
            self._settings_return_review = False
        self._hide("result")
        self._hide("review")
        if session:
            self.core.aoi_post(session, session.candidate_ids[0], "dismiss", action="dismiss", outcome="closed")
        entries = self._current_candidates(picker)
        picker.target = picker.fresh = picker.validate_editor = picker.request = None
        if reason == "replace_requested" or not picker.writeback_reason:
            picker.failed_app = picker.writeback_reason = None
        picker.replace_retry = None
        picker.voice_origin = None
        if any(card["status"] == "ready" for card in entries):
            self._clear_kept()
            self.kept = self.clock(), picker
        elif session:
            session.close()

    def _kept_minutes(self):
        return max(1, min(10, round((self.clock() - self.kept[0]) / 60)))

    def _reopen(self):
        if self.kept is None or self.continuation is not None:
            return
        self.replace_ticket = None
        minutes = self._kept_minutes()
        _, picker = self.kept
        self.kept = None
        self._dismiss_picker("replaced")
        self._dismiss("gate")
        self._dismiss("toast")
        self._hide("menu")
        self.picker = picker
        picker.mode, picker.reopened = "compact", minutes
        picker.copy_failed, picker.selection_pending, picker.copied_until = False, False, 0
        self._render_picker()
        if "result" in self.surface_ids:
            self.tutorial.record("reopen")

    def _use_selection(self):
        picker = self.picker
        if picker is None or picker.manual or picker.mode != "compact" or picker.selection_pending:
            return
        picker.selection_pending = True
        self._render_picker()

        def worker():
            app, target, text, selection_guard = "", None, None, None
            try:
                with self.core._selection_lock:
                    target = self.core._selection_target()
                    if target:
                        previous = picker.validate_editor if target == picker.target else None
                        text, selection_guard = self.core._capture_selection(target, retry=True, validate_editor=previous)
                app = self.core._capture_app(target)
            except Exception:
                text = None
            self.post(lambda: self.dispatch(("fresh_selection", picker, target, text, app, selection_guard)))

        self.submit(worker)

    def _finish_selection(self, picker, target, text, app, selection_guard=None):
        if self.picker is None or picker is not self.picker:
            return
        if picker.manual:
            picker.selection_pending = False
            picker.target = picker.fresh = picker.failed_app = None
            picker.validate_editor = None
            self._render_picker()
            return
        picker.selection_pending = False
        picker.writeback_reason = picker.replace_retry = None
        if target != picker.target or not text or selection_guard is not None:
            picker.validate_editor = selection_guard
        if text and text.strip() and target:
            picker.target, picker.fresh, picker.failed_app = target, text, None
        else:
            picker.target, picker.fresh, picker.failed_app = None, None, app or self.core.tr("app_unknown")
        self._render_picker()

    def _show_outcome(self, kind, app, token=None, copied=False, choice=None, reason=None):
        if (kind not in OUTCOME_KINDS or (token and kind != "verified")
                or (reason is not None and reason not in WRITEBACK_REASONS)):
            raise ContractError("Invalid core Replace outcome")
        if choice:
            picker, index, candidate, ticket = choice
            if (self.replace_ticket is not ticket or self.kept is None or self.kept[1] is not picker
                    or self.picker is not None or self.continuation is not None):
                return
            self.replace_ticket = None
            epoch, gesture, voice = ticket.epoch, ticket.gesture, ticket.voice
            if kind == "verified":
                self.tutorial.record("replace", "double_replace" if gesture else "replace_button",
                                     "voice_result" if voice else "", epoch=epoch)
            else:
                picker.tutorial_fallback = (candidate, epoch)
                picker.failed_app = app or self.core.tr("app_unknown")
                picker.writeback_reason = reason if reason in CLIPBOARD_REFUSALS else None
            choice = picker, index, candidate
        if (kind != "verified" and choice and self.picker is None and self.continuation is None
                and not VISIBLE_BLOCKERS.intersection(self.surface_ids)):
            # Recover the passive result without displacing newer views.
            picker, _, candidate = choice
            self.kept = None
            self.picker = picker
            picker.mode, picker.reopened = "compact", 0
            if (kind == "copy_only" and picker.writeback_reason and not copied
                    and isinstance(ticket.validator, self.core._SelectionGuard) and ticket.validator.original):
                picker.target, picker.fresh, picker.validate_editor = ticket.target, ticket.fresh, ticket.validator
                picker.replace_retry = (candidate, ticket.generation)
            self._render_picker()
        self._dismiss("notice")
        # An outcome owns its Copy and Undo controls. Late clicks must keep their old address.
        self._dismiss("toast")
        self.toast_choice = choice
        self.undo_token = token
        self.toast = {"dismissible": True, "kind": OUTCOME_KINDS[kind], "app": app or self.core.tr("app_unknown"), "copied": copied}
        if reason is not None:
            self.toast["reason"] = reason
        if token:
            self.toast["undo_token"] = token
        self.toast_until = self.clock() + (30 if token else 8)
        self._show("toast", self.toast)

    def _choice_evidence(self, picker, cards, index, action, outcome):
        session = picker.session
        if not self.core.aoi_evidence.active or not session:
            return None
        if session.settings(session.candidate_ids[index]).engineering != "off":
            return None
        entries = []
        version = None
        for position, key in enumerate(session.candidate_ids):
            row = cards[position]
            if row["version"] and self._visible(picker, row):
                card = session.versions(key)[row["version"] - 1]
                entries.append({"id": key, "version_id": card.id, "model": card.settings.model,
                                "depth": card.settings.depth, "complete": True, "shown": True,
                                "display_position": position, "length": len(card.text),
                                **candidate_features(card.text)})
                if position == index:
                    version = card
        key = session.candidate_ids[index]
        if version is None:
            return None
        return self.core.aoi_event(session, key, f"{version.id}:{action}", settings=version.settings,
                                   signal="candidate_choice" if len(entries) > 1 else "unmodified_accept",
                                   provenance="picker_action",
                                   ai=version.text if version.action != "manual_edit" else None,
                                   candidates=tuple(entries), selected=key, action=action, outcome=outcome)

    def _copy(self, picker, cards, index):
        card = cards[index]
        try:
            self.core.set_clipboard_text(card["text"])
            verified = self.core.get_clipboard_text() == card["text"]
        except Exception:
            verified = False
        if verified:
            fallback = picker.tutorial_fallback == (card["candidate_token"], self.tutorial.epoch)
            self.tutorial.record("copy", "copy_fallback" if fallback else "",
                                 "voice_result" if self._tutorial_voice_result(picker, index) else "")
            evidence = self._choice_evidence(picker, cards, index, "copy", "copied")
            if evidence is not None:
                self.core.aoi_evidence.submit(evidence)
        picker.copy_token = card["candidate_token"]
        picker.copied_until = self.clock() + 1.5 if verified else 0
        picker.copy_failed = not verified
        if self.picker is picker:
            self._render_picker()
            result_state = self.models.get("result", {}).get("state")
            if index != picker.selected or (not verified and result_state in {"generating", "partial"}):
                self.notice(self.core.tr("copied" if verified else "clipboard_error"), "ok" if verified else "err")
        elif self.toast and verified:
            self.toast["copied"] = True
            self._show("toast", self.toast)

    def _replace(self, picker, cards, index, *, gesture=False):
        if not self.ready or picker.manual or picker.target is None or picker.selection_pending:
            return
        card = cards[index]
        retry = picker.replace_retry
        if retry is not None and retry != (card["candidate_token"], card.get("generation_token")):
            return
        text = card["text"]
        target, fresh, validator = picker.target, picker.fresh, picker.validate_editor
        draft = fresh or picker.original
        evidence = self._choice_evidence(picker, cards, index, "replace", "pending")
        # A row action may not match the previously highlighted candidate.
        picker.selected = index
        self._dismiss_picker("replace_requested")
        ticket = self.replace_ticket = ReplaceTicket(
            self.tutorial.epoch, gesture, self._tutorial_voice_result(picker, index),
            target, fresh, validator, card.get("generation_token"))

        def report(kind, app, token=None, copied=False, *, reason=None):
            choice = (picker, index, card["candidate_token"], ticket)
            self.core._report_outcome(kind, app, token, copied, choice=choice, reason=reason)

        def still_current():
            # A focus handoff and a selection re-read can each outlive the
            # shell which requested the write. Never reuse a newer connection.
            if not pending() or (validator is not None and not validator()):
                return False
            if retry is None:
                return True
            current = self._current_candidates(picker)[index]
            return retry == (current["candidate_token"], current.get("generation_token"))

        def pending():
            return (self.ready and not self.closed and self.replace_ticket is ticket
                    and self.kept is not None and self.kept[1] is picker and self.picker is None
                    and self.continuation is None)

        def worker():
            if not pending():
                return
            try:
                restored = self.restore_editor(target)
            except Exception:
                restored = False
            if not restored:
                if pending():
                    reason = self.core._writeback_focus_reason(target)
                    self.core.log(f"writeback stage=focus code={reason}")
                    report("copy_only", self.core._target_app(target), reason=reason)
                    if evidence is not None:
                        self.core.aoi_evidence.finalize(evidence.namespace, evidence.source_id, "error")
                return
            if pending():
                self.core._apply_choice(draft, text, target, aoi=evidence, validate_editor=still_current,
                                        report_outcome=report, selection_guard=validator)

        self.submit(worker)

    def _dismiss(self, surface, *, source_window=0, source_activation=None):
        if surface == "review" and self.continuation:
            self._dismiss_continuation()
            return
        if surface in {"result", "review"}:
            self._dismiss_picker()
            return
        if surface == "confirm":
            self._finish_confirmation()
            return
        if surface == "notice":
            self.notice_token = None
        if surface == "prediction":
            self.prediction_target = None
        if surface == "capsule" and self.capsule_selection is not None:
            self._dismiss_capsule_selection()
            return
        if surface == "capsule" and self.dots:
            if self.edge_target and self.dots.context:
                # A close must not re-open the same edge on the very next tick.
                if self.core.CHIP_HOVER_ONLY:
                    self.core._chip.update(dwell_since=None, dwell_origin=None,
                                           cooldown_until=time.time() + self.core.CHIP_REARM_SEC)
                else:
                    self.edge_dismissed = (self.edge_target, self.dots.context.editor)
            if self.dots.expanded:
                self.dots.collapse()
                return
            self.dots.close()
        if surface == "gate":
            self.gate = None
        if surface == "toast":
            self.toast = self.toast_choice = self.undo_token = None
        if surface == "onboarding" and surface in self.surface_ids:
            if self.tutorial.opened:
                self.tutorial.dismiss(source_window=source_window, source_activation=source_activation)
            else:
                self._skip_onboarding()
            return
        if surface in {"settings", "memory"}:
            self._return_from_settings(surface, source_window, source_activation)
            return
        self._hide(surface)

    def _reset_edge(self):
        self.edge_dismissed = None
        # Explicit changes start a new dwell, independent of the previous
        # editor's cooldown. Normal exit/re-entry still observes rearm time.
        self.core._chip.update(dwell_since=None, dwell_origin=None, leave_at=None, enter_at=None,
                               in_field=False, cooldown_until=0., last_hide_point=None, anchor_point=None,
                               pill_rect=None, rect=None)

    def _explain_edge(self):
        core = self.core
        keyboard = getattr(core, "_web_hotkeys", None)
        active = keyboard.active("settings") if keyboard else ""
        hint = core.tr("edge_disabled" if not core.CHIP_ENABLED else
                       "edge_hover" if core.CHIP_HOVER_ONLY else "edge_focus")
        if active:
            hint += "\n" + core.tr("edge_settings", shortcut=active)
        self.notice(hint, "info", duration=6,
                    action={"intent": "settings", "label": core.tr("settings")})

    def _setting(self, name, value):
        core = self.core
        from enhancement import SCENARIOS
        if name.startswith("shortcut.") and self.settings_page == "shortcuts":
            keyboard = getattr(core, "_web_hotkeys", None)
            if keyboard:
                keyboard.request(name.partition(".")[2], value)
        elif name == "scenario" and value in SCENARIOS:
            if not core.set_scenario(value):
                self.notice(core.tr("save_error"), "warn")
            elif value == "professional" and core.engineering_mode == "off":
                core.set_engineering_mode("assist")
            elif value != "professional" and core.engineering_mode != "off":
                core.set_engineering_mode("off")
        elif name == "professional_mode" and value in set(ENGINEERING_MODES) - {"off"}:
            if core.set_engineering_mode(value):
                if core.get_scenario() != "professional":
                    core.set_scenario("professional")
        elif name == "overlay_mode" and value in {"compact", "expanded"}:
            core.set_overlay_mode("adjust" if value == "expanded" else "compact")
        elif name == "candidate_count" and type(value) is int and 1 <= value <= core.SLOT_COUNT:
            if not core.same_model_mode():
                if not core.set_candidate_count(value):
                    self.notice(core.tr("save_error"), "warn")
        elif name == "same_model" and type(value) is bool:
            if not core.set_same_model_mode(value):
                self.notice(core.tr("save_error"), "warn")
        elif name == "trigger_mode" and value in MODES:
            if core._preference({name: value}):
                self._hide_entries()
                if self.dots:
                    self.dots.context = None
                self._reset_edge()
                if value == "legacy":
                    self._explain_edge()
        elif name == "chip_enabled" and type(value) is bool:
            core._set_capsule_enabled(value, hide=self._hide_entries)
            self._reset_edge()
        elif name == "chip_hover_only" and type(value) is bool:
            core._set_capsule_hover(value)
            if self.edge_target:
                self._hide("capsule", "obstructed")
            self._reset_edge()
        elif name == "prediction" and type(value) is bool:
            core._toggle_predict(value)
        elif name == "history_enabled" and type(value) is bool:
            if core._preference({name: value}):
                core.HISTORY_ENABLED = value
        elif ((name == "mouse_side_button" and value in {"off", "xbutton1", "xbutton2"}) or
              (name == "swallow_side_button" and type(value) is bool)):
            core._preference({name: value})
        elif name == "theme" and value in {"dark", "light", "glass"}:
            changed = core._cfg.get("theme", "dark") != value
            if core.set_appearance(name, value):
                self.refresh_appearance()
                if changed:
                    self.tutorial.record("theme")
        elif (name == "transparency" and self.settings_page == "appearance"
              and core._cfg.get("theme") == "glass" and type(value) is bool):
            changed = (core._cfg.get("transparency", True) is not False) != value
            if core._preference({name: value}):
                self.refresh_appearance()
                if changed:
                    self.tutorial.record("glass")
        elif name == "language" and value in {"en", "zh", "system"}:
            if core.set_appearance(name, "zh-CN" if value == "zh" else value):
                self.refresh_appearance()
        self._show_settings()

    def _open_settings(self, page=None, *, provider=None, return_to=None, source_window=None,
                       source_activation=None):
        if source_window is None:
            source_window = self.core.user32.GetForegroundWindow()
        source = source_window if type(source_window) is int and source_window > 0 else 0
        deadline = self.clock() + WINDOW_FOCUS_TIMEOUT
        self._window_focus = None
        if self.pending_confirm:
            self._request_window_focus("confirm", source, deadline)
            return
        self._hide_entries()
        self._hide("menu")
        if return_to is None and "result" in self.surface_ids:
            return_to = self.picker  # The passive result otherwise stays above interactive Settings.
        review = None
        if self.candidate_voice.interrupt() and return_to is None:
            self._render_picker()
        if return_to is not None:
            self.settings_return = return_to
            self._settings_return_review = "review" in self.surface_ids
            if isinstance(return_to, ContinuationState):
                return_to.version += 1
                if return_to.selection is not None:
                    # Settings changes focus. A previous selection must be acquired again.
                    return_to.detached = True
                    return_to.status = "selection_changed"
            else:
                self._hide("result")
            review = self._hide("review", handoff=True)
        surface = None
        if page is None:
            surface = next((name for name in ("onboarding", "memory", "settings") if name in self.surface_ids), None)
        try:
            if surface is None:
                if provider and self._available_provider(provider):
                    self.settings_provider_focus = f"{provider}:{next(self.ids)}"
                self._defer_window_focus = True
                if page is None and not self.core.get_scenario():
                    self._show_onboarding()
                    surface = "onboarding"
                else:
                    self._show_settings(page)
                    surface = "memory" if self.settings_page == "memory" else "settings"
        finally:
            self._defer_window_focus = False
            if review:
                self._finish_window_handoff(review, surface, source, source_activation)
        if not review:
            self._request_window_focus(surface, source, deadline)

    def _request_window_focus(self, surface, source, deadline, *, still_current=None):
        identifier = self.surface_ids.get(surface)
        if identifier:
            focus = WindowFocus(surface, identifier, uuid4().hex, source, deadline, still_current)
            self._window_focus = focus
            self._send("surface.activate", id=identifier, activation=focus.request, source_window=source)

    def _window_focus_ready(self, surface, event):
        focus = self._window_focus
        if (not focus or surface != focus.surface or event.get("activation") != focus.request
                or event["id"] != focus.identifier):
            return
        self._window_focus = None
        target = event.get("window")

        def permitted():
            return (self.ready and not self.closed and self._window_focus is None
                    and self.surface_ids.get(surface) == focus.identifier and self.clock() < focus.deadline
                    and (focus.still_current is None or focus.still_current())
                    and self.core._is_visible_shell_window(target, getattr(self.transport, "pid", None))
                    and bool(focus.source) and self.core.user32.GetForegroundWindow() == focus.source)

        if permitted() and target != focus.source:
            self.core._restore_focus(target, source=focus.source, check=permitted)

    def _finish_window_handoff(self, source_id, target_surface, source_window, source_activation):
        target = self.surface_ids.get(target_surface)
        if target and source_window and source_activation:
            self._send("surface.activate", id=target, activation=source_activation,
                       source_window=source_window, source_id=source_id)
        # The shell processes the guarded activation before the hide. The old
        # address was already retired, so its queued page intents are ignored.
        self._send("surface.hide", id=source_id, reason="dismissed")

    def _show_review_from_result(self, picker, index, token, source, deadline):
        self._window_focus = None
        self._defer_window_focus = True
        try:
            self._render_picker()
        finally:
            self._defer_window_focus = False
        if type(source) is not int or source <= 0:
            return

        def still_current():
            if self.continuation or self.picker is not picker or picker.selected != index:
                return False
            candidates = self._current_candidates(picker)
            return (index < len(candidates) and candidates[index]["status"] == "ready"
                    and candidates[index]["candidate_token"] == token)

        self._request_window_focus("review", source, deadline, still_current=still_current)

    def _return_from_settings(self, surface, source_window, source_activation):
        previous, self.settings_return = self.settings_return, None
        returning_review, self._settings_return_review = self._settings_return_review, False
        source_id = self._hide(surface, handoff=returning_review)
        self._defer_window_focus = returning_review
        try:
            if previous is not None and previous is self.picker:
                self._render_picker()
            elif previous is not None and previous is self.continuation:
                previous.window, previous.expected_blur = None, False
                previous.returning_from_settings = True
                self._render_continuation(previous)
        finally:
            self._defer_window_focus = False
            if returning_review and source_id:
                self._finish_window_handoff(source_id, "review", source_window, source_activation)

    def _manual_available(self):
        c = self.core
        return bool(is_live() and c.get_scenario() and self.settings_return is None
                    and self.picker is None and self.continuation is None and self.gate is None
                    and self.pending_confirm is None and self._manual_request is None)

    def _manual_bounds(self):
        c = self.core
        try:
            highest = int(c.MAX_CHARS)
        except (AttributeError, TypeError, ValueError):
            highest = MANUAL_LIMIT
        try:
            lowest = int(c.SEED_MIN_CHARS)
        except (AttributeError, TypeError, ValueError):
            lowest = 2
        highest = max(1, min(highest, MANUAL_LIMIT))
        lowest = max(1, min(lowest, highest))
        return lowest, highest

    def _set_manual_draft(self, value):
        if isinstance(value, str) and len(value) <= MANUAL_LIMIT:
            self.manual_draft = value
            return True
        return False

    def _manual_slots_current(self):
        if self._draft_slots is None:
            return False
        try:
            models = self._model_values()
        except Exception:
            return False
        current = models.get("slots")
        if not isinstance(current, list) or current != self._draft_slots:
            return False
        if len(current) != self.core.active_slots():
            return False
        for index, slot in enumerate(current):
            if not isinstance(slot, dict):
                return False
            model = slot.get("model")
            if not isinstance(model, str) or model not in MODELS:
                return False
            if self.core.slot_model(index) != model:
                return False
            if not self._provider(model.partition(":")[0])["key_stored"]:
                return False
        return True

    def _manual_finished(self, request):
        if self._manual_request is not request:
            return
        self._manual_request = None
        if self.settings_page == "draft" and "settings" in self.surface_ids:
            self._show_settings()

    def _manual_send(self, text, token, portrait_author=False):
        if (self.voice.busy or not self._manual_available() or self.settings_page != "draft"
                or "settings" not in self.surface_ids):
            return
        if (not isinstance(text, str) or not isinstance(token, str) or not token
                or token != self._draft_token):
            self._show_settings("draft")
            return
        low, high = self._manual_bounds()
        if not self.core._admit_draft(text):
            self._show_settings("draft")
            return
        if len(text) > high or len(text.strip()) < low:
            self.core.show_toast(self.core.tr("too_long" if len(text) > high else "too_short",
                                              count=high if len(text) > high else low), "warn")
            self._show_settings("draft")
            return
        # Keep a newly edited draft even if a key has just been deleted or
        # the model assignment changed after the last page was displayed.
        if not self._set_manual_draft(text) or not self._manual_slots_current():
            self._show_settings("draft")
            return
        draft = text
        request = object()
        self._manual_request = request
        self._draft_token = self._draft_slots = None
        self._dismiss("settings")
        anchor = self.core._cursor_pos() or (0, 0)

        def worker():
            try:
                if portrait_author is True and self.core.aoi_evidence.portrait_drafts:
                    self.core.optimize_manual_text(draft, anchor, request, portrait_author=True)
                else:
                    self.core.optimize_manual_text(draft, anchor, request)
            except Exception as exc:
                self.core.log(model_failure_log("request_guard", exc))
            finally:
                self.post(lambda: self._manual_finished(request))

        try:
            self.submit(worker)
        except Exception:
            self._manual_finished(request)
            raise

    def _manual_back(self):
        picker = self.picker
        if picker is None or not picker.manual:
            return
        if self.continuation is not None or self.pending_confirm is not None:
            return
        self._dismiss_picker("back_to_draft")
        if self._manual_request is not None:
            self._manual_request = None
        self._show_settings("draft")

    def _show_settings(self, page=None, *, key_action=None, prompt_event=None):
        self._refresh_continuation_settings()
        if page == "draft" and not self._manual_available():
            page = "general"
        elif page is None and self.settings_page == "draft" and not self._manual_available():
            page = "general"
        if page in PAGES:
            if page != self.settings_page:
                if self.settings_page == "draft":
                    self.voice.leave()
                    self._draft_token = self._draft_slots = None
                self.memory.cancel_read()
                self._editing_profile = None
                self.prompt_tools.reset()
                if self.settings_page == "providers":
                    self._leave_provider_page()
                self.memory.report = ""
            self.settings_page = page
        elif page:
            return
        c = self.core
        if self.settings_page == "memory":
            self._show_memory()
            return
        cfg = c._cfg
        model = {
            "page": self.settings_page,
            "return_to": ("continuation" if isinstance(self.settings_return, ContinuationState)
                          else "result" if self.settings_return else ""),
            "provider_focus": self.settings_provider_focus if self.settings_page == "providers" else "",
            "values": {
                "language": "zh" if c.UI_LANGUAGE.startswith("zh") else "en",
                "system_language": cfg.get("language") == "system", "build": build_label(),
                "theme": cfg.get("theme") if cfg.get("theme") in {"dark", "light", "glass"} else "dark",
                "scenario": c.get_scenario() or "",
                "overlay_mode": "expanded" if c.get_overlay_mode() == "adjust" else "compact",
                "professional_mode": c.engineering_mode,
                "candidate_count": c.active_slots(), "same_model": c.same_model_mode(),
                "trigger_mode": trigger_mode(cfg), "chip_enabled": c._boolean_setting("chip_enabled"),
                "chip_hover_only": c.CHIP_HOVER_ONLY, "history_enabled": bool(c.HISTORY_ENABLED),
                "prediction": c.predict_is_on(),
                "manual_available": self._manual_available(),
            },
        }
        if self.settings_page == "history":
            model["history"] = self._history()
            model["history_filter"] = self.history_filter
        if self.settings_page == "providers":
            model["providers"] = [self._provider(p) for p in ADAPTERS if self._available_provider(p)]
            if is_live():
                model["values"].update(self._model_values())
                model["providers"].sort(key=lambda row: row["name"] != self._active_provider())
            if key_action:
                self._provider_ack(model["providers"], *key_action)
        if self.settings_page == "profiles":
            self._profiles_data(model)
            model["values"]["prompt_tools"] = self.prompt_tools.view(prompt_event)
        if self.settings_page == "models":
            model["values"].update(self._model_values())
        if self.settings_page == "draft":
            models = self._model_values()
            token = self._draft_token if self.voice.busy else uuid4().hex
            self._draft_token = token
            self._draft_slots = [dict(slot) for slot in models.get("slots", [])]
            low, high = self._manual_bounds()
            model["values"].update(models)
            model["values"].update(manual_text=self.manual_draft, manual_min=low,
                                   manual_max=high, manual_token=token, voice_state=self.voice.display_state,
                                   portrait_attestation=self.core.aoi_evidence.portrait_drafts)
        if self.settings_page == "shortcuts":
            model["values"].update(self._shortcut_values())
            model["values"]["dot_status"] = getattr(self.dots, "last_status", "waiting")
        # Keep the same live window when changing pages. Clear previous page data in every patch.
        for key in ("profiles", "style_entries", "providers", "history"):
            model.setdefault(key, [])
        model.setdefault("history_filter", "all")
        model["loading"] = False
        if self.settings_page == "privacy":
            self.memory.privacy(model)
            return
        self._show("settings", model)

    def _show_memory(self):
        self.memory.show()

    def _provider_ack(self, rows, provider, action):
        row = next(item for item in rows if item["name"] == provider)
        deleting = action.startswith("deleted")
        if action in ("saved", "saved_untracked", "deleted", "deleted_untracked"):
            if row["status"] == "unavailable" or row["key_stored"] == deleting:
                action = "delete_failed" if deleting else "save_failed"
        row["key_action"] = action
        if action in ("saved", "deleted"):
            self.notice(self.core.tr("deleted_key" if deleting else "saved_key"), "ok")
        elif action.endswith("_untracked"):
            self.notice(self.core.tr("save_error"), "warn")
        else:
            self.notice(self.core.tr("credential_failed"), "err")

    @staticmethod
    def _available_provider(provider):
        return provider in ADAPTERS and (not is_live() or any(m.provider == provider for m in MODELS.values()))

    def _provider(self, provider):
        if is_demo():
            return dict(name=provider, status="missing", key_stored=False, offline=True)
        try:
            stored = self.core.credentials.status(provider)
            active = stored in {"legacy", "managed"}
        except (ModelError, OSError):
            stored, active = "unavailable", False
        default = {"managed": "stored", "legacy": "legacy", "unavailable": "unavailable"}.get(stored, "missing")
        report = self.provider_status.get(provider, {})
        if not active and report.get("status") in {"connected", "generation_verified"}:
            report = {}
        trial = self.trial_status.get(provider)
        operation = self.testing_providers.get(provider)
        status = "connection_pending" if operation else report.get("status", default)
        model = {"name": provider, "status": status, "key_stored": active}
        if operation and operation.unsaved_key and self._provider_test_current(operation):
            model["trial"] = "pending"
        elif trial:
            model["trial"] = trial["status"]
        if not operation:
            shown = trial or report
            for key in ("reason", "tested_model"):
                if key in shown:
                    model[key] = shown[key]
            if stored == "unavailable":
                model.setdefault("reason", "credential_store")
        return model

    def _leave_provider_page(self):
        self.provider_page_revision += 1
        self.trial_status.clear()

    def _provider_test_current(self, ticket):
        return (self.ready and not self.closed and self.settings_page == "providers"
                and self.surface_ids.get("settings") == ticket.window
                and self.provider_page_revision == ticket.revision)

    def _test_provider(self, provider, key=None, model=None):
        window = self.surface_ids.get("settings")
        if (not window or self.settings_page != "providers" or is_demo()
                or not self._available_provider(provider) or provider in self.testing_providers):
            return
        adapter = ADAPTERS[provider]
        if model is not None:
            target = MODELS.get(model)
            if key or adapter.models_endpoint is not None or target is None or target.provider != provider:
                return
        ticket = ProviderTest(window, self.provider_page_revision, model, bool(key))
        if adapter.models_endpoint is None and not key:
            row = self._provider(provider)
            if not row["key_stored"]:
                self.trial_status.pop(provider, None)
                self.provider_status[provider] = dict(
                    status="connection_failed", reason="credential_store" if row.get("reason") == "credential_store"
                    else "missing_credential")
                self._show_settings()
                return
        if model is not None:
            self._ask(self.core.tr("provider_verify_confirm", provider=PROVIDER_NAMES[provider],
                                   model=target.api_model_id), self.core.tr("provider_verify_run"),
                      lambda: self._start_provider_test(provider, ticket, None))
        else:
            self._start_provider_test(provider, ticket, key)

    def _start_provider_test(self, provider, ticket, key):
        if not self._provider_test_current(ticket) or provider in self.testing_providers:
            return
        self.testing_providers[provider] = ticket
        self.trial_status.pop(provider, None)
        self._show_settings()

        def worker():
            report = None
            if self._provider_test_current(ticket):
                report = {"tested_model": ticket.model} if ticket.model else {}
                try:
                    if ticket.model:
                        self.core.verify_provider_generation(ticket.model)
                        status = "generation_verified"
                    else:
                        options = {"pending": key} if key else {}
                        result = self.core.test_provider_connection(provider, **options)
                        status = "connected" if result == "ok" else "connection_unsupported"
                    report["status"] = status
                except Exception as exc:
                    phase = "provider_generation" if ticket.model else "provider_connection"
                    self.core.log(model_failure_log(phase, exc, task="quick" if ticket.model else None))
                    report.update(status="connection_failed", reason=self._failure_reason(model_failure_code(exc)))
            self.post(lambda: self.dispatch(("provider_result", provider, ticket, report)))

        self.submit(worker)

    def _change_provider_key(self, provider, *, key=None, delete=False):
        if is_demo() or not self._available_provider(provider) or provider in self.testing_providers:
            return
        if delete:
            self._ask(self.core.tr("delete_confirm", provider=PROVIDER_NAMES.get(provider, provider)),
                      self.core.tr("delete_key"), lambda: self._write_provider(provider, None, True), danger=True)
            return
        self._write_provider(provider, key, False)

    def _write_provider(self, provider, key, delete):
        if is_demo():
            return
        self.trial_status.pop(provider, None)
        self.provider_status.pop(provider, None)
        # Report the store acknowledgement separately from connection tests. Never
        # return a draft or error detail to the renderer, even on a failed write.
        action = "delete_failed" if delete else "save_failed"
        try:
            tracked = self.core.credentials.delete(provider) if delete else self.core.credentials.save(provider, key)
        except ModelError as exc:
            if not delete and exc.code in {"missing_credential", "invalid_credential"}:
                action = "invalid"
        except (OSError, UnicodeError):
            pass
        else:
            action = "deleted" if delete else "saved"
            if not tracked:
                action += "_untracked"
        self._show_settings("providers", key_action=(provider, action))
        if "onboarding" in self.surface_ids:
            self._show_onboarding()

    def _provider_result(self, provider, ticket, report):
        if self.testing_providers.get(provider) is not ticket:
            return
        del self.testing_providers[provider]
        if report and self._provider_test_current(ticket):
            reports = self.trial_status if ticket.unsaved_key else self.provider_status
            reports[provider] = report
        if "settings" in self.surface_ids and self.settings_page == "providers":
            self._show_settings()

    def _active_provider(self):
        return self.core.slot_model(0).partition(":")[0]

    def _route_label(self):
        provider = self._active_provider()
        return f"{PROVIDER_NAMES.get(provider, provider)} · {model_name(self.core.slot_model(0))}"

    def _model_connected(self):
        return self._provider(self._active_provider())["key_stored"]

    def _show_onboarding(self):
        from enhancement import DEFAULT_SCENARIO
        c = self.core
        if self.tutorial.opened:
            self.tutorial.show()
            return
        if c.get_scenario():
            return
        choice = self.onboarding_choice
        keyboard = getattr(c, "_web_hotkeys", None)
        capsule = keyboard.active("capsule") if keyboard else ""
        self._show("onboarding", {
            "step": self.onboarding_step,
            "capsule_shortcut": capsule.split("+") if capsule else [],
            "shortcut": c.optimize_shortcut().split("+"),
            "scenario": choice["scenario"] or DEFAULT_SCENARIO,
            "overlay_mode": choice["overlay_mode"],
            "model_connected": self._model_connected(),
            "build": build_label(), "offline": is_demo(),
            "provider_label": (self._route_label() if is_live() else
                               PROVIDER_NAMES.get(self._active_provider(), self._active_provider())),
            "side_button": c.MOUSE_SIDE_BUTTON if c.MOUSE_SIDE_BUTTON in {"xbutton1", "xbutton2"} else "off",
            "entry_mode": trigger_mode(c._cfg),
            "manual_available": is_live() and self.onboarding_step == 4,
        })

    def _onboarding_preference(self, name, value):
        from enhancement import SCENARIOS
        if name == "scenario" and value in SCENARIOS:
            self.onboarding_choice["scenario"] = value
        elif name == "overlay_mode" and value in {"compact", "expanded"}:
            self.onboarding_choice["overlay_mode"] = value
        elif name == "theme" and value in {"dark", "light", "glass"}:
            if self.core.set_appearance(name, value):
                self.refresh_appearance()
        elif name == "language" and value in {"en", "zh", "system"}:
            if self.core.set_appearance(name, "zh-CN" if value == "zh" else value):
                self.refresh_appearance()
        self._show_onboarding()

    def _skip_onboarding(self):
        from enhancement import DEFAULT_SCENARIO
        if self.core.get_scenario() or self.core.set_scenario(DEFAULT_SCENARIO):
            self._hide("onboarding")
        else:
            self.notice(self.core.tr("save_error"), "warn")

    def _finish_onboarding(self, draft=False, *, practice=False, source_window=0, source_activation=None):
        from enhancement import DEFAULT_SCENARIO
        choice = self.onboarding_choice
        mode = "adjust" if choice["overlay_mode"] == "expanded" else "compact"
        if self.core.get_scenario() or self.core.set_first_run_preferences(choice["scenario"] or DEFAULT_SCENARIO, mode):
            if practice:
                self.tutorial.open(source_window=source_window, source_activation=source_activation)
                return
            if draft is True and self.onboarding_step == 4 and is_live():
                self._hide("onboarding")
                self._show_settings("draft")
                return
            self._hide("onboarding")
            # Tell the user how to start, as the Qt onboarding did (no designed 2.4 notice).
            dots = trigger_mode(self.core._cfg) in {"hybrid", "inline", "docked"}
            keyboard = getattr(self.core, "_web_hotkeys", None)
            if is_live() and not self._model_connected():
                self._show_settings("providers")
            elif keyboard and "in_use" in keyboard.view()["shortcut_states"].values():
                self._show_settings("shortcuts")
                self.notice(self.core.tr("web_conflict"), "warn")
            else:
                self.notice(self.core.tr("onboarding_ready_dot" if dots else "onboarding_ready",
                                         shortcut=self.core.optimize_shortcut()), "ok")
        else:
            self.notice(self.core.tr("save_error"), "warn")

    def _stop(self, picker):
        if picker.stopped:
            return
        picker.stopped = True
        if picker.session:
            self.core.cancel_enhancements(picker.session, "user_stop")
            self._render_picker()
            return
        else:
            picker.candidates = [dict(card, status="failed") if card["status"] in PENDING else card
                                 for card in picker.candidates]
        if any(card["status"] == "ready" for card in self._current_candidates(picker)):
            self._render_picker()
        else:
            self._dismiss_picker()

    def _candidate_changed(self):
        self._render_picker()
        self.notice(self.core.tr("web_candidate_changed"), "warn")

    def _iterate(self, picker, index, card, *, feedback="", depth=None, source_window=0, on_started=None):
        session = picker.session
        if session is None:
            return
        key = session.candidate_ids[index]
        version = session.versions(key)[card["version"] - 1] if card["version"] else None
        settings = version.settings if version else session.settings(key)
        pending, _, _ = session.status(key)
        if pending:
            return
        action = "refine" if feedback.strip() else "more_complete" if depth == "deep" else "regenerate"
        model, depth = picker.next_model or settings.model, depth or settings.depth
        core = self.core
        try:
            if version:
                plan = session.prepare(key, action, feedback=feedback, model=model, depth=depth,
                                       expected_version=version.id)
                def begin():
                    return session.begin(plan, confirm_provider=plan.target_provider if plan.requires_confirmation else None)
                if plan.requires_confirmation:
                    self._ask_provider(plan.target_provider, plan.settings,
                                       lambda: self._begin_iteration(picker, action, begin, on_started=on_started),
                                       picker=picker, source_window=source_window)
                    return
            else:
                provider = model.partition(":")[0]
                def begin():
                    return session.start_initial(key, model=model, depth=depth)
                if provider != settings.model.partition(":")[0]:
                    self._ask_provider(provider, settings,
                                       lambda: self._begin_iteration(picker, action, begin),
                                       picker=picker, source_window=source_window)
                    return
        except ModelError as exc:
            if exc.code == "stale_iteration":
                self._candidate_changed()
            else:
                self.notice(core.tr("rewrite_error"), "err")
            return
        self._begin_iteration(picker, action, begin, on_started=on_started)

    def _begin_iteration(self, picker, action, begin, *, on_started=None):
        if self.closed:
            return
        if self.picker is not picker:
            self._candidate_changed()
            return
        try:
            request = begin()
        except ModelError as exc:
            if exc.code in {"stale_iteration", "initial_already_started"}:
                self._candidate_changed()
            else:
                self.notice(self.core.tr("rewrite_error"), "err")
            return
        self._run_iterations(picker, (request,), action, on_started=on_started, tutorial_rewrite=True)

    def _regenerate(self, picker):
        session = picker.session
        if session is None or picker.editing:
            return
        # Register every idle row before starting workers. Each stays with its selected provider.
        requests = [request for key in session.candidate_ids if (request := session.regenerate(key))]
        self._run_iterations(picker, requests, "regenerate")

    def _run_iterations(self, picker, requests, action, *, on_started=None, tutorial_rewrite=False):
        core, session = self.core, picker.session
        stage = f"candidate_{action}" if action in {"refine", "more_complete", "regenerate", "retry"} else "candidate_iteration"
        if requests:
            picker.stopped = False
            picker.copy_failed, picker.copied_until = False, 0
            picker.batch_token = uuid4().hex
            for request in requests:
                picker.generation_tokens[request.ids.candidate_id] = uuid4().hex
                if on_started is not None:
                    on_started(request)
                if self.tutorial.epoch is not None:
                    event = ("voice_rewrite" if self.candidate_voice.submitted == request.ids
                             else "rewrite" if tutorial_rewrite else "")
                    if event:
                        picker.tutorial_iterations[request.ids.candidate_id] = (request.ids, self.tutorial.epoch, event)
        self._render_picker()
        if self.closed or self.picker is not picker:
            return

        def emit(ids, status, *_unused):
            self.post(lambda: self.dispatch(("session_event", ids, status)))

        for request in requests:
            key = request.ids.candidate_id

            def worker(request=request):
                core.run_enhancement_worker(session, request, stage=stage, on_event=emit)

            try:
                if action != "retry" and request.feedback:
                    core.aoi_post(session, key, request.ids.request_id, settings=request.settings,
                                  signal="regen_feedback", author="human_verified", provenance="submitted_feedback",
                                  feedback=request.feedback, action="feedback", outcome="submitted")
                elif action != "retry":
                    core.aoi_post(session, key, request.ids.request_id, settings=request.settings,
                                  signal="rejected", action=action, outcome="submitted")
                self.submit(worker)
            except Exception as exc:
                core.fail_enhancement(session, request, stage, exc, on_event=emit)

    def _failure_action(self, picker, name, index, card, args, *, source_window=0, source_activation=None):
        failure = card.get("failure")
        if (failure is None or "index" not in args or args.get("candidate_token") != card["candidate_token"]
                or args.get("attempt") != failure.get("attempt")):
            self._candidate_changed()
            return
        provider = failure["model"].partition(":")[0]
        if name == "providers":
            self._open_settings("providers", provider=provider, return_to=picker, source_window=source_window,
                                source_activation=source_activation)
            return
        if not failure["can_retry"]:
            return
        session = picker.session
        key = session.candidate_ids[index]
        _, failed = session.failure(key)
        if not failed or failed.ids.request_id != args.get("attempt"):
            self._candidate_changed()
            return

        def retry(confirmed=None):
            if self.picker is not picker or self.settings_return is picker:
                return
            try:
                request = session.retry_failed(key, failed.ids.request_id, confirm_provider=confirmed)
            except ModelError as exc:
                if exc.code == "provider_confirmation_required":
                    self._ask_provider(provider, failed.settings, lambda: retry(provider),
                                       picker=picker, source_window=source_window)
                else:
                    self._candidate_changed()
                return
            self._run_iterations(picker, (request,), "retry",
                                 on_started=self.candidate_voice.retry_callback(picker, failed))

        retry()

    def _edit(self, picker, index, card, text):
        session = picker.session
        if not session or not text.strip():
            return
        key = session.candidate_ids[index]
        version = session.versions(key)[card["version"] - 1]
        if version.text != text:
            edited = session.edit(key, text, expected_version=version.id)
            picker.copy_failed, picker.copied_until = False, 0
            self.core.aoi_post(session, key, edited.id, settings=edited.settings,
                               signal="user_edited", author="human_verified", provenance="confirmed_editor",
                               ai=version.text, final=text, raw=session.original_draft, action="edit", outcome="confirmed")

    def _picker_action(self, surface, name, args, *, source_window=0, source_activation=None):
        picker = self.picker
        if picker is None:
            return
        opens_review = surface == "result" and name in {"review", "edit"}
        versioned = name in VERSION_ACTIONS or (opens_review and (source_window or "candidate_token" in args))
        deadline = self.clock() + WINDOW_FOCUS_TIMEOUT if opens_review else 0
        index = args.get("index", picker.selected)
        cards = self._current_candidates(picker)
        if not 0 <= index < len(cards):
            if versioned:
                self._candidate_changed()
            return
        card = cards[index]
        if name == "candidate_voice":
            if picker.session is not None and index == picker.selected and not picker.editing:
                self.candidate_voice.act(picker, surface, card, args, source_window=source_window,
                                         focus_deadline=self.clock() + WINDOW_FOCUS_TIMEOUT)
            return
        if name in {"retry", "providers"}:
            self._failure_action(picker, name, index, card, args, source_window=source_window,
                                 source_activation=source_activation)
            return
        if versioned and ("index" not in args or args.get("candidate_token") != card["candidate_token"]):
            self._candidate_changed()
            return
        completed = card["status"] == "ready" and self._visible(picker, card)
        if name in MODEL_ACTIONS:
            if not picker.session or picker.editing or not self._visible(picker, card):
                return
            key = picker.session.candidate_ids[index]
            if picker.session.status(key)[0] or args.get("generation_token") != card["generation_token"]:
                self._candidate_changed()
                return
            if surface == "review" and (picker.mode != "refine" or index != picker.selected):
                return
        if name == "use_selection":
            self._use_selection()
        elif completed and name == "copy":
            self._copy(picker, cards, index)
        elif completed and name == "replace":
            if picker.replace_retry is not None and (args.get("require_selected") or index != picker.selected
                    or picker.editing or card.get("iteration") == "updating"
                    or picker.replace_retry != (card["candidate_token"], args.get("generation_token"))
                    or args.get("generation_token") != card.get("generation_token")):
                self._candidate_changed()
                return
            if args.get("require_selected") and (index != picker.selected or picker.editing
                    or card.get("iteration") == "updating"
                    or args.get("generation_token") != card.get("generation_token")):
                self._candidate_changed()
                return
            self._replace(picker, cards, index, gesture=args.get("require_selected", False))
        elif completed and name == "select_candidate":
            changed = picker.selected != index
            picker.selected = index
            picker.editing = False
            picker.copy_failed, picker.copied_until = False, 0
            self._render_picker()
            if changed:
                self.tutorial.record("selection_choice")
                if self.models.get("review", {}).get("mode") == "compare":
                    self.tutorial.record("compare")
        elif name == "stop":
            self._stop(picker)
        elif name in {"review", "back_compact", "edit"}:
            if name != "back_compact":
                if not completed:
                    return
                picker.selected = index
                picker.style_menu = False
                picker.copy_failed, picker.copied_until = False, 0
            if name == "back_compact" and picker.target:
                self.restore_editor(picker.target)
            picker.editing = name == "edit"
            mode = "compact" if name == "back_compact" else args.get("mode", "refine" if name == "edit" else "compare")
            if mode == "guard":
                session = picker.session
                if session:
                    key = session.candidate_ids[index]
                    version_id = card["candidate_token"].rsplit(":", 1)[-1]
                    try:
                        issues = session.review(key, expected_version=version_id)
                    except ModelError as exc:
                        if exc.code != "stale_iteration":
                            raise
                        self._candidate_changed()
                        return
                else:
                    issues = lint_intent(picker.original, card["text"])
                picker.guard_check = card["candidate_token"], issues
            picker.mode = mode
            if opens_review:
                self._show_review_from_result(picker, index, card["candidate_token"], source_window, deadline)
            else:
                self._render_picker()
        elif name in {"style_menu", "set_filter", "clear_filters"}:
            if name == "style_menu":
                picker.style_menu = not picker.style_menu
            else:
                picker.style, picker.detail = (("all", "all") if name == "clear_filters"
                                               else (args.get("style", picker.style), args.get("detail", picker.detail)))
                picker.style_menu = False
            self._render_picker()
        elif name == "set_next_model" and (completed or card["status"] in INACTIVE_RESULTS):
            model = args["model"]
            if model is not None and (model not in MODELS
                                      or not {"regenerate", "switch_model"}.issubset(MODELS[model].tasks)):
                self._candidate_changed()
                return
            changed = (picker.next_model or card["model"]) != (model or card["model"])
            picker.next_model = model
            picker.generation_tokens = {key: uuid4().hex for key in picker.session.candidate_ids}
            self.candidate_voice.model_changed(picker)
            self._render_picker()
            if changed:
                self.tutorial.record("result_model")
        elif name == "regenerate" and args.get("batch_token") == picker.batch_token:
            self._regenerate(picker)
        elif name == "regenerate_candidate" and surface == "result":
            if completed or card["status"] in INACTIVE_RESULTS:
                self._iterate(picker, index, card, source_window=source_window)
        elif name == "refine" and surface == "review" and completed and index == picker.selected:
            if args.get("attempt") != card.get("failure", {}).get("attempt"):
                self._candidate_changed()
                return
            self._iterate(picker, index, card, feedback=args["feedback"], depth=args.get("depth"), source_window=source_window)
        elif name == "commit_edit" and completed and picker.session:
            if args["text"].strip():
                try:
                    self._edit(picker, index, card, args["text"])
                except ModelError as exc:
                    if exc.code != "stale_iteration":
                        raise
                    self._candidate_changed()
                    return
                picker.editing = False
                self._render_picker()
        elif name == "version" and completed and picker.session:
            session = picker.session
            key = session.candidate_ids[index]
            versions = session.versions(key)
            position = versions.index(session.selected(key)) + args["change"]
            if 0 <= position < len(versions):
                session.select(key, versions[position].id)
                picker.generation_tokens[key] = uuid4().hex
                picker.batch_token = uuid4().hex
                picker.copy_failed, picker.copied_until = False, 0
                self._render_picker()

    def _intent(self, surface, name, args, *, source_window=0, source_activation=None):
        if surface == "capsule" and self.capsule_selection is not None:
            if not self.pending_confirm:
                self._capsule_selection_action(self.capsule_selection, name)
            return
        if surface == "review" and self.continuation:
            if name == "dismiss":
                self._dismiss_continuation()
            elif not self.pending_confirm and name == "continuation_action":
                self._continuation_action(self.continuation, args, source_window=source_window,
                                          source_activation=source_activation)
            return
        if self.pending_confirm:
            if surface == "confirm" and name in {"dismiss", "accept"}:
                self._finish_confirmation(accept=name == "accept")
            return
        if name == "dismiss":
            if surface == "settings" and self.settings_page == "draft" and "draft" in args:
                self._set_manual_draft(args["draft"])
            self._dismiss(surface, source_window=source_window, source_activation=source_activation)
        elif name == "tutorial":
            command, page, lesson = args["command"], args.get("page"), args.get("lesson")
            if surface in {"settings", "memory"} and command == "open" and page is None and lesson is None:
                if "draft" in args and (surface != "settings" or self.settings_page != "draft"
                                        or not self._set_manual_draft(args["draft"])):
                    return
                self.tutorial.open(surface, source_window=source_window, source_activation=source_activation)
            elif surface == "onboarding" and "draft" not in args:
                if self.tutorial.opened:
                    self.tutorial.act(command, page, lesson, source_window=source_window,
                                      source_activation=source_activation)
                elif page is None and lesson is None:
                    if command == "skip_setup":
                        self._skip_onboarding()
                    elif command == "practice" and self.onboarding_step == 4:
                        self._finish_onboarding(practice=True, source_window=source_window,
                                                source_activation=source_activation)
        elif surface == "tab" and name == "move_dot" and self.dots:
            self.dots.move((args["x"], args["y"]))
        elif surface == "tab" and name == "shortcut_sheet" and self.dots:
            self.dots.shortcut_sheet()
        elif surface == "tab" and name == "open_capsule":
            if self.dots:
                self.dots.open()
            else:
                self.show_entry(self.anchors[surface], capsule=True)
        elif surface == "capsule" and name == "optimize":
            if self.dots:
                self._open_capsule_selection(self.anchors[surface], self.dots.capsule_origin())
            else:
                self.core._begin_capsule_rewrite(self._hide_entries, lambda _delay, call: self.post(call))
        elif surface == "capsule" and name == "open_continuation":
            self._open_continuation(self.anchors[surface])
        elif surface in {"capsule", "menu"} and name == "settings":
            self._open_settings(args.get("page"), source_window=source_window)
        elif surface in {"settings", "memory"} and name == "settings":
            if surface == "settings" and self.settings_page == "draft" and "draft" in args:
                self._set_manual_draft(args["draft"])
            self._show_settings(args.get("page"))
        elif surface in {"capsule", "menu", "toast"} and name == "reopen":
            if self.kept:
                self._reopen()
            elif surface == "toast" and self.toast_choice and self.picker is self.toast_choice[0]:
                self._dismiss("toast")
            else:
                self.notice(self.core.tr("web_no_result"), "info")
        elif surface == "prediction":
            self._prediction_action(name)
        elif surface == "notice" and name == "shortcut_action":
            self._shortcut_guide_action(args["action"], args["token"], source_window)
        elif surface == "notice" and name == self.models["notice"].get("action", {}).get("intent"):
            token = self.notice_token
            self._dismiss("notice")
            if name == "settings":
                self._open_settings(source_window=source_window)
            elif token and name == "undo":
                self._submit_undo(token)
            elif token and name == "copy":
                self.submit(lambda: self.core.copy_undo_original(token))
        elif surface == "toast" and name == "undo" and self.undo_token:
            token = self.undo_token
            self._hide("toast")
            self._submit_undo(token)
        elif surface == "toast" and name == "copy" and not self.toast["copied"]:
            choice = self.toast_choice
            if choice and (self.picker is choice[0] or (self.kept and self.kept[1] is choice[0])):
                picker, index, token = choice
                cards = self._current_candidates(picker)
                if 0 <= index < len(cards) and cards[index]["candidate_token"] == token:
                    self._copy(picker, cards, index)
                    return
            self._candidate_changed()
        elif surface == "gate" and name in {"gate_send", "gate_retry"}:
            self._gate_action(name)
        elif surface == "review" and name == "template_from_review":
            self.prompt_tools.stage(self.picker, args["index"], args["version"])
        elif surface == "review" and name == "compare_from_review":
            self.prompt_tools.stage(self.picker, **args, comparison=True)
        elif surface in {"result", "review"} and name == "manual_back":
            self._manual_back()
        elif surface in {"result", "review"}:
            self._picker_action(surface, name, args, source_window=source_window, source_activation=source_activation)
        elif surface == "settings" and name == "voice_input":
            self.voice.act(args)
        elif surface == "settings" and name == "manual_send":
            self._manual_send(args.get("text"), args.get("token"), args.get("portrait_author", False))
        elif surface == "settings" and name == "set_preference":
            self._setting(args["name"], args["value"])
        elif surface == "settings" and name in PROMPT_ACTIONS:
            self.prompt_tools.act(name, args)
        elif surface == "settings" and name == "history_filter":
            if self.settings_page == "history":
                if self.core.HISTORY_ENABLED and self.history_filter != args["outcome"]:
                    self.tutorial.record("history_filter")
                self.history_filter = args["outcome"]
                self._show_settings("history")
        elif surface == "settings" and name == "provider_test":
            self._test_provider(args["provider"], args.get("key"), args.get("model"))
        elif surface == "settings" and name in {"provider_save", "provider_delete"}:
            self._change_provider_key(args["provider"], key=args.get("key"), delete=name == "provider_delete")
        elif surface == "settings" and name in {"slot_model", "slot_detail", "refresh_models", "diversify"}:
            self._models_action(name, args)
        elif surface == "settings" and name in {"profile_edit", "profile_select", "profile_save", "profile_clear",
                                               "profile_delete", "style_save", "style_remember"}:
            self._profile_action(name, args)
        elif surface == "settings" and name in {"history_delete", "history_clear"}:
            self._delete_history(args.get("id"))
        elif surface in {"memory", "settings"} and name.startswith(("memory_", "portrait_")):
            self.memory.act(surface, name, args)
        elif surface == "onboarding" and not self.tutorial.opened:
            if name in {"onboarding_next", "onboarding_back", "onboarding_skip"}:
                self.onboarding_step = min(4, max(0, self.onboarding_step + (-1 if name == "onboarding_back" else 1)))
                self._show_onboarding()
            elif name == "onboarding_finish":
                self._finish_onboarding(args.get("draft") is True)
            elif name == "set_preference":
                self._onboarding_preference(args["name"], args["value"])
            elif name == "providers":
                self._show_settings("providers")
