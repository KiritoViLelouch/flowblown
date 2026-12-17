"""Practice guide tests using the existing shell and synthetic editor fixtures."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

from ui_fixture import UIFixture
from ui.contract.py.transport import ContractError, FakeShell
from ui.web_runtime import ContinuationState, WebRuntime
from undo_replacement import EditorState


DRAFT = "Synthetic note about a weekly update."
CANDIDATE = "Synthetic optimized note."


class TutorialTests(TestCase):
    def wire(self, config):
        fixture = UIFixture(config=config, portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.run_enhancement_worker = Mock(side_effect=AssertionError("No model is needed"))
        self.core._target_app = Mock(return_value="Fixture editor")
        self.path = Path(self.core.CONFIG_PATH).with_suffix(".tutorial.json")
        self.reconnect()

    def reconnect(self):
        self.shell = FakeShell()
        self.runtime = WebRuntime(self.core, self.shell, submit=lambda fn: fn(), post=lambda fn: fn())
        self.core._ui_sink = self.runtime.dispatch
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})

    def click(self, surface, intent, **args):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids[surface], name=intent, args=args)

    def open_practice(self, surface="settings"):
        self.runtime.dispatch(("settings",))
        self.click(surface, "tutorial", command="open")

    def select_lesson(self, lesson=0):
        self.click("onboarding", "tutorial", command="select", lesson=lesson)

    def model(self):
        return self.runtime.models["onboarding"]["tutorial"]

    def progress(self):
        return set(json.loads(self.path.read_text(encoding="utf-8"))["completed"])

    def new_result(self, source=None):
        session = self.core.new_enhancement_session(DRAFT)
        request = session.start_initial_batch()[0]
        self.runtime.dispatch(("picker", DRAFT, None, object(), (501, 502), session, source))
        return session, request

    def finish(self, session, request):
        session.finish(request.ids, CANDIDATE)
        self.runtime.dispatch(("session_event", request.ids, "success"))

    def test_first_run_skip_defaults_without_opening_provider_or_request(self):
        self.wire({"theme": "light", "unrelated_legacy_setting": 1})
        self.runtime.dispatch(("onboarding",))
        self.click("onboarding", "tutorial", command="skip_setup")
        self.assertTrue(self.core.get_scenario())
        self.assertNotIn("onboarding", self.runtime.surface_ids)
        self.assertNotIn("settings", self.runtime.surface_ids)
        self.assertEqual(self.core._cfg["theme"], "light")
        self.assertEqual(self.core._cfg["unrelated_legacy_setting"], 1)
        self.runtime.dispatch(("onboarding",))
        self.assertNotIn("onboarding", self.runtime.surface_ids)
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.assertFalse(self.path.exists())

    def test_configured_users_resume_or_reset_without_altering_config(self):
        self.wire({"scenario": "writing", "theme": "glass", "opaque_legacy_field": [3, 1]})
        original = Path(self.core.CONFIG_PATH).read_bytes()
        self.runtime.dispatch(("onboarding",))
        self.assertNotIn("onboarding", self.runtime.surface_ids)
        self.open_practice()
        self.assertEqual(self.model()["step"], 0)
        self.assertTrue(self.model()["directory"])
        self.assertEqual(self.model()["viewed"], [])
        self.select_lesson()
        self.click("onboarding", "tutorial", command="next")
        self.assertEqual(self.model()["step"], 1)
        self.click("onboarding", "dismiss")
        self.reconnect()
        self.open_practice()
        self.assertEqual(self.model()["step"], 1)
        self.assertTrue(self.model()["directory"])
        self.assertEqual(self.model()["completed"], [])
        self.assertEqual(self.model()["viewed"], [0, 1])
        self.select_lesson(1)
        self.click("onboarding", "tutorial", command="back")
        self.assertEqual(self.model()["step"], 0)
        self.click("onboarding", "tutorial", command="next")
        self.click("onboarding", "tutorial", command="reset")
        self.assertEqual(self.model()["step"], 0)
        self.assertTrue(self.model()["directory"])
        self.assertEqual(self.model()["viewed"], [])
        self.assertEqual(Path(self.core.CONFIG_PATH).read_bytes(), original)
        self.assertEqual(set(json.loads(self.path.read_text(encoding="utf-8"))), {"step", "viewed", "completed"})
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_practice_sees_real_current_selection_success_once(self):
        self.wire({"scenario": "development", "candidates": 1})
        self.open_practice()
        self.select_lesson()
        self.click("onboarding", "tutorial", command="start")
        self.assertNotIn("onboarding", self.runtime.surface_ids)
        self.assertNotIn("settings", self.runtime.surface_ids)
        session, request = self.new_result()
        self.runtime.dispatch(("session_event", request.ids, "failed"))
        self.assertEqual(self.progress(), set())
        self.finish(session, request)
        self.runtime.dispatch(("session_event", request.ids, "success"))
        self.assertEqual(self.progress(), {"selection"})
        self.assertNotIn("Synthetic", self.path.read_text(encoding="utf-8"))
        self.core.set_clipboard_text.assert_not_called()

    def test_first_run_practice_entry_keeps_real_settings_and_opens_no_request(self):
        self.wire({"unrelated_legacy_setting": 1})
        self.runtime.dispatch(("onboarding",))
        for _ in range(4):
            self.click("onboarding", "onboarding_next")
        self.click("onboarding", "tutorial", command="practice")
        self.assertTrue(self.core.get_scenario())
        self.assertEqual(self.model()["step"], 0)
        self.assertTrue(self.model()["directory"])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.core._cfg["unrelated_legacy_setting"], 1)
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_rejected_page_and_cancelled_result_cannot_award_completion(self):
        self.wire({"scenario": "development", "candidates": 1})
        self.open_practice()
        self.select_lesson()
        self.click("onboarding", "tutorial", command="start", page="privacy")
        self.assertIn("onboarding", self.runtime.surface_ids)
        self.assertEqual(self.progress(), set())
        self.click("onboarding", "tutorial", command="start")
        session, request = self.new_result("whole_field")
        self.click("result", "stop")
        self.finish(session, request)
        self.assertEqual(self.progress(), set())
        session, request = self.new_result("whole_field")
        self.finish(session, request)
        self.assertEqual(self.progress(), {"whole_field"})

    def test_copy_replacement_and_undo_require_their_real_success_events(self):
        self.wire({"scenario": "development", "candidates": 1})
        self.open_practice()
        self.select_lesson()
        self.click("onboarding", "tutorial", command="start")
        def completed_result():
            self.finish(*self.new_result())
            return self.runtime.models["result"]["candidates"][0]

        card = completed_result()
        self.click("result", "copy", index=0, candidate_token=card["candidate_token"])
        self.assertEqual(self.progress(), {"selection"})
        self.core.get_clipboard_text.return_value = CANDIDATE
        self.click("result", "copy", index=0, candidate_token=card["candidate_token"])
        self.assertIn("copy", self.progress())

        self.core._apply_choice = Mock(side_effect=lambda *args, report_outcome, **kwargs:
                                       report_outcome("copy_only", "Fixture editor"))
        self.click("result", "replace", index=0, candidate_token=card["candidate_token"],
                   generation_token=card["generation_token"], require_selected=True)
        self.assertNotIn("replace", self.progress())
        self.assertNotIn("double_replace", self.progress())
        self.assertNotIn("copy_fallback", self.progress())
        fallback = self.runtime.models["result"]["candidates"][0]
        self.click("result", "copy", index=0, candidate_token=fallback["candidate_token"])
        self.assertIn("copy_fallback", self.progress())

        card = completed_result()
        token = "synthetic-undo"
        self.core._apply_choice.side_effect = lambda *args, report_outcome, **kwargs: report_outcome(
            "verified", "Fixture editor", token)
        self.click("result", "replace", index=0, candidate_token=card["candidate_token"],
                   generation_token=card["generation_token"], require_selected=True)
        self.assertTrue({"replace", "double_replace"} <= self.progress())
        self.core.undo_optimization = Mock(side_effect=lambda token:
                                           self.runtime.dispatch(("undo_result", token, "undo_restored")))
        self.click("toast", "undo")
        self.assertIn("undo", self.progress())
        self.assertNotIn("replace_button", self.progress())

        card = completed_result()
        self.click("result", "replace", index=0, candidate_token=card["candidate_token"])
        self.assertIn("replace_button", self.progress())

    def test_continuation_and_suffix_copy_track_different_verified_outcomes(self):
        self.wire({"scenario": "development"})
        self.open_practice()
        self.select_lesson(2)
        self.click("onboarding", "tutorial", command="start")
        state = ContinuationState((501, 502), None, self.runtime.clock(),
                                  settings=self.core.continuation_settings(),
                                  field=EditorState((501, 502, 8), DRAFT, (0, 0)),
                                  prefix=DRAFT, phase="generating", window=445,
                                  tutorial_epoch=self.runtime.tutorial.epoch)
        self.runtime.continuation = state
        self.core.user32.GetForegroundWindow.return_value = 445
        self.core._is_visible_shell_window = Mock(return_value=True)
        self.core.continuation_current = Mock(return_value=True)
        self.core._clipboard_holds = Mock(return_value=True)
        request = self.runtime.continuation_request = (state, state.version)
        self.runtime._finish_continuation(request, " Clarify risks.", "")
        self.assertEqual(self.progress(), {"continuation"})
        self.click("review", "continuation_action", action="copy_draft", version=state.version)
        self.assertEqual(self.progress(), {"continuation"})
        self.click("review", "continuation_action", action="copy_suffix", version=state.version)
        self.core.set_clipboard_text.assert_called_with(" Clarify risks.")
        self.assertEqual(self.progress(), {"continuation", "suffix_copy"})
        self.runtime._dismiss_continuation()
        self.runtime._finish_continuation(request, " Late text.", "")
        self.assertEqual(self.progress(), {"continuation", "suffix_copy"})

    def test_real_appearance_and_portrait_links_keep_consent_independent(self):
        self.wire({"scenario": "development"})
        self.open_practice()
        self.select_lesson(5)
        self.click("onboarding", "tutorial", command="start", page="appearance")
        self.assertEqual(self.runtime.models["settings"]["page"], "appearance")
        self.assertEqual(self.progress(), set())
        self.click("settings", "set_preference", name="theme", value="dark")
        self.assertEqual(self.progress(), set())
        self.click("settings", "set_preference", name="theme", value="glass")
        self.click("settings", "set_preference", name="transparency", value=False)
        self.assertEqual(self.progress(), {"theme", "glass"})
        self.click("settings", "settings", page="general")
        self.click("settings", "tutorial", command="open")
        self.select_lesson(7)
        self.click("onboarding", "tutorial", command="start", page="memory")
        memory = self.runtime.models["memory"]
        self.assertFalse(any(memory["portrait"]["policy"].values()))
        self.assertEqual(self.progress(), {"theme", "glass"})
        self.click("memory", "portrait_save", key="preference", text="Use a short summary for sample reviews.")
        self.assertIn("portrait_correct", self.progress())
        self.assertFalse(any(self.runtime.models["memory"]["portrait"]["policy"].values()))
        self.click("memory", "portrait_policy", portrait_learn=False, portrait_drafts=False, portrait_apply=False)
        self.assertNotIn("portrait_pause", self.progress())
        self.core.aoi_memory.configure(portrait_learn=True)
        self.runtime._show_settings("memory")
        self.click("memory", "portrait_policy", portrait_learn=False, portrait_drafts=False, portrait_apply=False)
        self.assertIn("portrait_pause", self.progress())
        self.assertNotIn("sample reviews", self.path.read_text(encoding="utf-8"))
        self.core.set_clipboard_text.assert_not_called()

    def test_memory_navigation_jumps_skips_and_returns_without_practicing(self):
        self.wire({"scenario": "writing"})
        self.runtime._show_settings("memory")
        self.click("memory", "tutorial", command="open")
        self.assertTrue(self.model()["directory"])
        self.assertNotIn("memory", self.runtime.surface_ids)
        self.click("onboarding", "tutorial", command="start", page="providers")
        self.click("onboarding", "tutorial", command="next")
        with self.assertRaises(ContractError):
            self.click("onboarding", "tutorial", command="select", lesson=99)
        self.click("onboarding", "tutorial", command="select", lesson=10, page="memory")
        self.assertTrue(self.model()["directory"])
        self.assertFalse(self.path.exists())
        self.select_lesson(10)
        self.assertFalse(self.model()["directory"])
        self.click("onboarding", "tutorial", command="skip")
        self.assertTrue(self.model()["directory"])
        self.select_lesson(7)
        self.click("onboarding", "tutorial", command="directory")
        self.assertTrue(self.model()["directory"])
        self.click("onboarding", "tutorial", command="replay")
        self.assertEqual(self.model()["viewed"], [0, 7, 10])
        self.assertEqual(self.model()["step"], 0)
        self.click("onboarding", "tutorial", command="exit")
        self.assertIn("memory", self.runtime.surface_ids)
        self.assertEqual(self.progress(), set())
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_b08_progress_keeps_keys_without_awarding_new_keys(self):
        self.wire({"scenario": "writing"})
        self.path.write_text(json.dumps({"step": 6, "viewed": [0, 6],
                                         "completed": ["voice_rewrite", "dot_action"]}), encoding="utf-8")
        self.reconnect()
        self.open_practice()
        self.assertEqual(self.model()["step"], 6)
        self.assertEqual(self.model()["viewed"], [0, 6])
        self.assertEqual(self.model()["completed"], ["dot_action", "voice_rewrite"])

    def test_navigation_from_draft_preserves_its_text_without_starting_practice(self):
        self.wire({"scenario": "writing"})
        self.runtime._show_settings("draft")
        self.click("settings", "tutorial", command="open", draft=DRAFT)
        self.assertTrue(self.model()["directory"])
        self.click("onboarding", "tutorial", command="exit")
        self.assertEqual(self.runtime.models["settings"]["page"], "draft")
        self.assertEqual(self.runtime.manual_draft, DRAFT)
        self.assertFalse(self.path.exists())
        self.core.run_enhancement_worker.assert_not_called()

    def test_late_generation_cannot_fill_reset_or_replayed_progress(self):
        self.wire({"scenario": "development", "candidates": 1})
        self.open_practice()
        self.select_lesson()
        self.click("onboarding", "tutorial", command="start")
        session, request = self.new_result()
        self.runtime._show_settings("general")
        self.click("settings", "tutorial", command="open")
        self.click("onboarding", "tutorial", command="reset")
        self.click("onboarding", "tutorial", command="replay")
        self.click("onboarding", "tutorial", command="start")
        self.finish(session, request)
        self.assertEqual(self.progress(), set())
