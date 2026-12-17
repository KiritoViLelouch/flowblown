"""Offline actions from the right-click guide, through the production bridge."""

from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from ui_fixture import UIFixture
from dot_trigger import Context
from ui.contract.py.transport import FakeShell
from ui.web_dots import WebDotController
from ui.web_hotkeys import CAPSULE_ALTERNATE, RECOMMENDED
from ui.web_runtime import WebRuntime


class ShortcutGuideTests(TestCase):
    target = (501, 502)
    anchor = {"monitor": "DISPLAY1", "field_rect": [360, 250, 380, 270], "mode": "margin"}
    draft = "Review the selected material."

    def setUp(self):
        fixture = UIFixture(config={"scenario": "development", "language": "en"}, portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core._selection_target = Mock(return_value=self.target)
        self.core.user32.GetForegroundWindow.return_value = self.target[0]
        self.core.user32.GetDoubleClickTime.return_value = 500
        self.core._is_own_hwnd = Mock(return_value=False)
        self.core._exit_guard_ready = Mock(return_value=True)
        self.real_run_request = self.core._run_request
        self.core._run_request = Mock()
        self.core._capture_app = Mock()
        self.core.continuation_selection = Mock(return_value=("", ("caret",), True))
        self.core.select_current_field = Mock()
        self.core._restore_focus = Mock(side_effect=AssertionError("Unexpected focus transfer"))
        self.core.tap_ctrl = Mock(side_effect=AssertionError("Unexpected key injection"))
        self.core.get_clipboard_text = Mock(side_effect=AssertionError("Unexpected clipboard access"))
        self.bindings = dict(RECOMMENDED, capsule=CAPSULE_ALTERNATE)
        self.states = dict.fromkeys(self.bindings, "active")
        self.core._web_hotkeys = SimpleNamespace(
            active=lambda action: self.bindings[action] if self.states[action] == "active" else "",
            view=lambda: {"shortcuts": dict(self.bindings), "shortcut_states": dict(self.states),
                          "capsule_fallback": True})
        self.clock = 400.0
        self.shell = FakeShell()
        self.dots = WebDotController(self.core, lambda: self.runtime, clock=lambda: self.clock)
        self.sample = Context(self.target[0], self.clock, safe=True, target=self.target, editor=(42, 8),
                              window=(0, 0, 900, 700), field=(100, 100, 420, 140))
        self.dots.context = self.sample
        self.dots.probe = SimpleNamespace(latest=self.sample, recheck=Mock(return_value=True))
        self.dots.placement = object()
        self.dots.placement_mode = "hybrid"
        self.runtime = WebRuntime(self.core, self.shell, submit=lambda fn: fn(), post=lambda fn: fn(),
                                  clock=lambda: self.clock, dots=self.dots)
        self.runtime.quit_app = Mock()
        self.core._ui_sink = self.runtime.dispatch
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        self.runtime.show_entry(self.anchor)

    def open(self):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids["tab"], name="shortcut_sheet", args={})
        return self.runtime.surface_ids["notice"], self.shell.model("notice")["guide"].get("token", "0" * 32)

    def click(self, action, snapshot, *, source=None):
        identifier, token = snapshot
        self.runtime.receive({"jsonrpc": "2.0", "contract_version": "1.1.0", "method": "intent",
                              "source_window": self.target[0] if source is None else source,
                              "params": {"surface_id": identifier, "name": "shortcut_action",
                                         "args": {"action": action, "token": token}}})

    def dispatch_without_tick(self, action, token):
        self.runtime._intent("notice", "shortcut_action", {"action": action, "token": token},
                             source_window=self.target[0])

    def test_optimize_caret_uses_capsule_choice_then_explicit_confirmation(self):
        snapshot = self.open()
        self.click("optimize", snapshot)
        self.click("optimize", snapshot)
        self.assertEqual((self.shell.model("capsule") or {}).get("selection_prompt"), "choice")
        self.core.select_current_field.assert_not_called()
        self.core._run_request.assert_not_called()
        self.dots.probe.recheck.assert_called_once_with(self.sample)

        selected = self.draft, ("entire field",), True

        def select(*args, **kwargs):
            self.core.continuation_selection.return_value = selected
            return selected

        self.core.select_current_field.side_effect = select
        self.shell.emit("intent", surface_id=self.runtime.surface_ids["capsule"],
                        name="select_current_field", args={})
        self.assertEqual(self.shell.model("capsule")["selection_prompt"], "confirm")
        confirm = self.runtime.surface_ids["capsule"]
        self.shell.emit("intent", surface_id=confirm, name="optimize_selected_field", args={})
        self.core._run_request.assert_not_called()
        self.clock += 1
        self.dots.probe.latest = replace(self.sample, stamp=self.clock)
        self.shell.emit("intent", surface_id=confirm, name="optimize_selected_field", args={})
        self.shell.emit("intent", surface_id=confirm, name="optimize_selected_field", args={})
        self.core.select_current_field.assert_called_once()
        self.core._run_request.assert_called_once()
        self.assertEqual(self.core._run_request.call_args.args[0], self.draft)

    def test_registered_optimize_key_uses_same_selection_path(self):
        self.open()
        self.core.continuation_selection.return_value = (self.draft, ("range",), True)
        with patch.object(self.core, "_optimize_hotkey") as legacy, \
             patch.object(self.core.threading, "Thread", side_effect=AssertionError("Unexpected keyboard fallback")):
            self.core._web_shortcut("optimize")
            legacy.assert_not_called()
        self.core._run_request.assert_called_once()
        self.core.select_current_field.assert_not_called()

    def test_selected_capsule_dispatch_does_not_award_guide_progress(self):
        self.runtime.tutorial.epoch = object()
        self.core.continuation_selection.return_value = (self.draft, ("range",), True)
        self.dots.capsule_origin = Mock(return_value=(self.sample, lambda: True))
        self.runtime.show_entry(self.anchor, capsule=True)
        self.shell.emit("intent", surface_id=self.runtime.surface_ids["capsule"], name="optimize", args={})
        self.core._run_request.assert_called_once()
        self.assertEqual(self.runtime.tutorial.completed, set())

    def test_selected_guide_dispatch_counts_after_picker_consumes_capsule_state(self):
        tutorial = self.runtime.tutorial
        tutorial.epoch = object()
        self.core.continuation_selection.return_value = (self.draft, ("range",), True)
        self.core._selection_anchor = Mock(return_value=(400, 280))
        self.core._bind_selection = Mock(return_value=None)
        self.core._run_request = Mock(wraps=self.real_run_request)

        def generate(_draft, _ready, _progress, *, session, pending, on_event, **_):
            self.assertIsNone(self.runtime.capsule_selection)
            self.assertEqual(tutorial.completed, set())
            for job in pending:
                session.finish(job.ids, "Synthetic optimized text.")
                on_event(job.ids, "success", None)
            return ["Synthetic optimized text."]

        self.core.generate_candidates_streaming = Mock(side_effect=generate)
        snapshot = self.open()
        self.click("optimize", snapshot)
        self.click("optimize", snapshot)

        self.core._run_request.assert_called_once()
        self.core.generate_candidates_streaming.assert_called_once()
        self.assertIs(self.runtime.picker.request, self.core._run_request.call_args.args[2])
        self.assertIsNone(self.runtime.capsule_selection)
        self.assertEqual(tutorial.completed, {"selection", "dot_action", "dot_optimize"})

    def test_selected_guide_dispatch_keeps_its_original_practice_epoch(self):
        tutorial = self.runtime.tutorial
        tutorial.epoch = object()
        self.core.continuation_selection.return_value = (self.draft, ("range",), True)
        self.core._selection_anchor = Mock(return_value=(400, 280))
        pending = []
        self.runtime.submit = pending.append

        self.click("optimize", self.open())
        self.core._run_request.assert_not_called()
        tutorial.epoch = object()
        (worker,) = pending
        worker()
        self.core._run_request.assert_called_once()
        self.assertEqual(tutorial.completed, set())

    def test_settings_and_quit_use_existing_entry_points_once(self):
        with patch.object(self.runtime, "_open_settings") as settings:
            snapshot = self.open()
            self.click("settings", snapshot)
            self.click("settings", snapshot)
            settings.assert_called_once_with(source_window=self.target[0])
        snapshot = self.open()
        self.click("quit", snapshot)
        self.click("quit", snapshot)
        self.runtime.quit_app.assert_called_once_with()
        self.assertIsNone(self.runtime.pending_confirm)

    def test_tutorial_counts_accepted_distinct_guide_actions_and_quit_last(self):
        tutorial = self.runtime.tutorial
        tutorial.epoch = object()
        snap = self.open()
        self.click("optimize", snap, source=999)
        self.assertEqual(tutorial.completed, set())
        self.click("optimize", snap)
        self.assertEqual(tutorial.completed, {"dot_action", "dot_optimize"})
        self.core._run_request.assert_not_called()
        self.runtime._dismiss_capsule_selection()

        screen = object()
        self.dots.anchor = Mock(return_value=self.anchor)

        def fresh_guide():
            self.clock += 1
            self.dots.context = self.dots.probe.latest = replace(self.sample, stamp=self.clock)
            self.dots.placement = (screen, object(), False)
            self.dots.placement_mode = "hybrid"
            self.runtime.show_entry(self.anchor)
            return self.open()

        with patch("ui.web_dots.QGuiApplication", SimpleNamespace(screens=lambda: [screen])):
            self.click("capsule", fresh_guide())
        self.assertIn("dot_capsule", tutorial.completed)
        self.dots.close()

        session = self.core.new_enhancement_session(self.draft)
        request = session.start_initial_batch()[0]
        session.finish(request.ids, "Synthetic completed candidate.")
        self.runtime._open_picker(self.draft, (400, 280), object(), self.target, session)
        self.runtime._dismiss_picker()
        self.click("reopen", fresh_guide())
        self.assertIn("dot_reopen", tutorial.completed)
        self.runtime._dismiss_picker()

        self.click("settings", fresh_guide())
        self.assertIn("dot_settings", tutorial.completed)
        self.assertNotIn("dot_quit", tutorial.completed)
        self.runtime._dismiss("settings")
        self.click("quit", fresh_guide())
        self.assertIn("dot_quit", tutorial.completed)
        self.runtime.quit_app.assert_called_once_with()

    def test_capsule_and_reopen_reject_stale_or_unavailable_state(self):
        with patch.object(self.dots, "open") as expand, patch.object(self.runtime, "_reopen") as reopen:
            snapshot = self.open()
            self.click("reopen", snapshot)
            reopen.assert_not_called()
            self.bindings["capsule"] = "Win+Alt+X"
            self.click("capsule", snapshot)
            expand.assert_not_called()
            live = self.runtime.surface_ids["notice"], self.shell.model("notice")["guide"]["token"]
            self.assertNotEqual(live, snapshot)
            self.click("capsule", live)
            self.click("capsule", live)
            expand.assert_called_once_with(guide_origin=self.sample)

            self.runtime.kept = self.clock, SimpleNamespace(session=None)
            snapshot = self.open()
            self.runtime.kept = self.clock, SimpleNamespace(session=None)
            self.click("reopen", snapshot)
            reopen.assert_not_called()
            live = self.runtime.surface_ids["notice"], self.shell.model("notice")["guide"]["token"]
            self.click("reopen", live)
            reopen.assert_called_once_with()

    def test_stale_editor_wrong_source_and_retired_notice_cannot_launch_an_action(self):
        self.runtime.tutorial.epoch = object()
        snapshot = self.open()
        self.click("optimize", snapshot, source=999)
        self.core.continuation_selection.assert_not_called()
        self.dots.probe.latest = replace(self.sample, editor=(42, 9))
        self.dots.context = self.dots.probe.latest
        self.click("optimize", snapshot)
        self.assertIsNone(self.shell.model("notice"))
        self.core.continuation_selection.assert_not_called()
        current = self.open()
        self.assertNotEqual(snapshot, current)
        self.click("optimize", snapshot)
        self.core.continuation_selection.assert_not_called()
        self.dots.shortcut_sheet()
        self.assertIsNone(self.shell.model("notice"))
        self.assertEqual(self.runtime.tutorial.completed, set())

    def test_unregistered_rows_cannot_dispatch_even_with_current_token(self):
        self.states.update(optimize="in_use", capsule="unset", settings="inactive")
        self.bindings["capsule"] = ""
        self.core._exit_guard_ready.return_value = False
        snapshot = self.open()
        with patch.object(self.dots, "open") as expand, patch.object(self.runtime, "_open_settings") as settings:
            for action in ("optimize", "capsule", "settings", "quit"):
                self.click(action, snapshot)
            expand.assert_not_called()
            settings.assert_not_called()
        self.core.continuation_selection.assert_not_called()
        self.runtime.quit_app.assert_not_called()

    def test_binding_lost_after_tick_refuses_the_painted_settings_row(self):
        _, token = self.open()
        self.states["settings"] = "in_use"
        with patch.object(self.runtime, "_open_settings") as settings:
            self.dispatch_without_tick("settings", token)
            settings.assert_not_called()
        guide = self.shell.model("notice")["guide"]
        self.assertNotEqual(guide["token"], token)
        self.assertEqual(guide["states"]["settings"], "in_use")

    def test_exit_guard_lost_after_tick_refuses_the_painted_quit_row(self):
        _, token = self.open()
        self.core._exit_guard_ready.return_value = False
        self.dispatch_without_tick("quit", token)
        self.runtime.quit_app.assert_not_called()
        guide = self.shell.model("notice")["guide"]
        self.assertNotEqual(guide["token"], token)
        self.assertFalse(guide["exit_ready"])

    def test_guided_expand_accepts_only_a_fresh_probe_matching_the_older_dot(self):
        screen = object()
        self.dots.placement = (screen, object(), False)
        self.dots.anchor = Mock(return_value=self.anchor)
        snapshot = self.open()
        self.clock += 1
        latest = replace(self.sample, stamp=self.clock)
        self.dots.probe.latest = latest
        self.assertFalse(self.dots.current(self.dots.context))
        with patch("ui.web_dots.QGuiApplication", SimpleNamespace(screens=lambda: [screen])):
            self.click("capsule", snapshot)
        self.assertIs(self.dots.context, latest)
        self.assertIs(self.dots.expanded, latest)
        self.assertIsNotNone(self.shell.model("capsule"))

    def test_changed_probe_refuses_expand_and_ordinary_dot_still_requires_fresh_context(self):
        snapshot = self.open()
        self.clock += 1
        self.dots.probe.latest = replace(self.sample, stamp=self.clock, editor=(42, 9))
        self.click("capsule", snapshot)
        self.assertIsNone(self.dots.expanded)
        self.assertIsNone(self.shell.model("capsule"))

        self.dots.probe.latest = replace(self.sample, stamp=self.clock)
        self.dots.open()
        self.assertIsNone(self.dots.expanded)
        self.assertIsNone(self.shell.model("capsule"))
