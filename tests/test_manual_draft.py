"""Manual draft contract and runtime tests. Offline synthetic fixtures only."""
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from ui_fixture import UIFixture
from ui.contract.py.transport import ContractError, FakeShell, notification, validate
from ui.web_runtime import WebRuntime


class ManualFixture(TestCase):
    DRAFT = "  fixture manual draft  "
    TARGET = (501, 502)

    def setUp(self):
        fixture = UIFixture(config={"scenario": "development", "language": "en",
                                    "candidates": 1, "history_enabled": False},
                            portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.log = Mock()
        self.keys = defaultdict(lambda: "missing")
        credentials = patch.object(self.core.credentials, "status",
                                   side_effect=lambda provider: self.keys[provider])
        credentials.start()
        self.addCleanup(credentials.stop)
        self.core.run_enhancement = Mock(side_effect=AssertionError("Unexpected model call"))
        self.shell = FakeShell()
        self.dots = SimpleNamespace(hide_entries=Mock(), expanded=False, optimize=Mock(return_value=True))
        self.runtime = WebRuntime(self.core, self.shell, submit=lambda fn: fn(), post=lambda fn: fn(),
                                  clock=lambda: 400.0, dots=self.dots, monitor_at=lambda point: "DISPLAY1")
        self.core._ui_sink = self.runtime.dispatch
        self.addCleanup(setattr, self.core, "_ui_sink", None)
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        self.core._target_app = Mock(return_value="Fixture")
        self.core._capture_app = Mock(return_value="Fixture")

    def intent(self, surface, name, **args):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids[surface], name=name, args=args)

    def open_settings(self):
        if "settings" not in self.runtime.surface_ids:
            self.runtime.dispatch(("settings",))

    def nav(self, page, draft=None, with_draft=False):
        args = {"page": page}
        if with_draft:
            args["draft"] = draft
        self.intent("settings", "settings", **args)

    def enter_draft(self, draft=None):
        self.open_settings()
        self.nav("draft")
        if draft is not None:
            self.nav("draft", draft, with_draft=True)
        return self.runtime.models["settings"]["values"]

    def fake_generate(self, draft, on_ready, on_progress=None, *, on_failure=None,
                      session=None, on_event=None):
        self.sent.append(draft)
        pending = session.start_initial(session.candidate_ids[0])
        session.finish(pending.ids, "Synthetic manual result")
        if on_event:
            on_event(pending.ids, "success", "Synthetic manual result")
        else:
            on_ready(0, "Synthetic manual result", False)
        return ["Synthetic manual result"]

    def send_manual(self, text=None):
        text = self.DRAFT if text is None else text
        self.keys = defaultdict(lambda: "managed")
        self.enter_draft(text)
        token = self.runtime.models["settings"]["values"]["manual_token"]
        self.sent = []
        patcher = patch.object(self.core, "generate_candidates_streaming", side_effect=self.fake_generate)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.intent("settings", "manual_send", text=text, token=token)
        return text


class ManualContractTests(TestCase):
    def test_contract_appends_manual_intents_and_checks_lengths(self):
        def message(surface, name, args):
            return notification("intent", {"surface_id": surface, "name": name, "args": args}, "from_shell")

        validate(message("settings", "settings", {"page": "draft", "draft": ""}), "from_shell")
        validate(message("settings", "settings", {"page": "draft", "draft": "x" * 12000}), "from_shell")
        validate(message("onboarding", "onboarding_finish", {"draft": True}), "from_shell")
        validate(message("settings", "dismiss", {"draft": ""}), "from_shell")
        validate(message("settings", "manual_send", {"text": "  ", "token": "token"}), "from_shell")
        validate(message("result", "manual_back", {}), "from_shell")
        validate(message("review", "manual_back", {}), "from_shell")
        for bad in (
            ("settings", "settings", {"page": "draft", "draft": "x" * 12001}),
            ("settings", "manual_send", {"text": "x" * 12001, "token": "token"}),
            ("settings", "manual_send", {"text": "ok", "token": ""}),
            ("result", "manual_back", {"draft": "x"}),
            ("onboarding", "onboarding_finish", {"draft": "yes"}),
        ):
            with self.assertRaises(ContractError):
                message(*bad)


class ManualDraftTests(ManualFixture):
    def test_draft_roundtrip_token_bounds_and_clean_pages(self):
        values = self.enter_draft()
        self.assertEqual(self.runtime.models["settings"]["page"], "draft")
        self.assertTrue(values["manual_available"])
        self.assertEqual(values["manual_text"], "")
        self.assertEqual((values["manual_min"], values["manual_max"]), (2, 12000))
        self.assertIn("catalog", values)
        self.assertIn("slots", values)
        first = values["manual_token"]

        self.nav("providers", "第一版草稿", with_draft=True)
        other = self.runtime.models["settings"]["values"]
        self.assertNotIn("manual_text", other)
        self.assertNotIn("manual_token", other)
        self.assertNotIn("manual_min", other)
        self.assertTrue(other["manual_available"])

        self.nav("draft")
        values = self.runtime.models["settings"]["values"]
        self.assertEqual(values["manual_text"], "第一版草稿")
        second = values["manual_token"]
        self.assertNotEqual(first, second)

        self.nav("models", "第二版草稿", with_draft=True)
        self.nav("draft")
        self.assertEqual(self.runtime.models["settings"]["values"]["manual_text"], "第二版草稿")

        self.nav("general", "离开草稿时保存", with_draft=True)
        self.nav("history", "非当前草稿页不可写", with_draft=True)
        self.nav("draft")
        self.assertEqual(self.runtime.models["settings"]["values"]["manual_text"], "离开草稿时保存")

        self.intent("settings", "dismiss", draft="")
        self.assertNotIn("settings", self.runtime.surface_ids)
        self.open_settings()
        self.nav("draft")
        self.assertEqual(self.runtime.models["settings"]["values"]["manual_text"], "")

    def test_draft_falls_back_to_general_when_unavailable_or_offline(self):
        self.enter_draft("保留的草稿")
        with patch("ui.web_runtime.is_live", return_value=False):
            self.runtime._show_settings()
            self.assertEqual(self.runtime.models["settings"]["page"], "general")
            values = self.runtime.models["settings"]["values"]
            self.assertFalse(values["manual_available"])
            self.assertNotIn("manual_text", values)
            self.runtime._show_settings("draft")
            self.assertEqual(self.runtime.models["settings"]["page"], "general")
        self.nav("draft")
        self.assertEqual(self.runtime.models["settings"]["page"], "draft")
        self.assertEqual(self.runtime.models["settings"]["values"]["manual_text"], "保留的草稿")

    def test_stale_token_and_short_text_do_not_send_and_refresh_draft(self):
        self.keys = defaultdict(lambda: "managed")
        self.enter_draft(self.DRAFT)
        stale = self.runtime.models["settings"]["values"]["manual_token"]
        self.nav("draft", self.DRAFT, with_draft=True)
        fresh = self.runtime.models["settings"]["values"]["manual_token"]
        self.assertNotEqual(stale, fresh)
        with patch.object(self.core, "optimize_manual_text") as optimize:
            self.intent("settings", "manual_send", text=self.DRAFT, token=stale)
            optimize.assert_not_called()
            self.assertIn("settings", self.runtime.surface_ids)
            self.assertEqual(self.runtime.models["settings"]["page"], "draft")
            self.assertEqual(self.runtime.models["settings"]["values"]["manual_text"], self.DRAFT)
            refreshed = self.runtime.models["settings"]["values"]["manual_token"]
            self.assertNotEqual(refreshed, fresh)

            self.intent("settings", "manual_send", text=" x ", token=refreshed)
            optimize.assert_not_called()
            self.assertEqual(self.runtime.models["settings"]["page"], "draft")
            self.assertEqual(self.runtime.models["settings"]["values"]["manual_text"], self.DRAFT)
            self.assertNotEqual(self.runtime.models["settings"]["values"]["manual_token"], refreshed)

    def test_missing_key_does_not_send_and_keeps_draft(self):
        self.enter_draft(self.DRAFT)
        token = self.runtime.models["settings"]["values"]["manual_token"]
        with patch.object(self.core, "optimize_manual_text") as optimize:
            self.intent("settings", "manual_send", text=self.DRAFT, token=token)
            optimize.assert_not_called()
        self.assertIn("settings", self.runtime.surface_ids)
        self.assertNotIn("result", self.runtime.surface_ids)
        values = self.runtime.models["settings"]["values"]
        self.assertEqual((self.runtime.models["settings"]["page"], values["manual_text"]), ("draft", self.DRAFT))
        self.assertNotEqual(values["manual_token"], token)

    def test_slot_mismatch_does_not_send_and_refreshes_page(self):
        self.keys = defaultdict(lambda: "managed")
        self.enter_draft(self.DRAFT)
        token = self.runtime.models["settings"]["values"]["manual_token"]
        with patch.object(self.core, "optimize_manual_text") as optimize, \
                patch.object(self.core, "slot_model", return_value="gemini:gemini-3.1-flash-lite"):
            self.intent("settings", "manual_send", text=self.DRAFT, token=token)
            optimize.assert_not_called()
        values = self.runtime.models["settings"]["values"]
        self.assertEqual((self.runtime.models["settings"]["page"], values["manual_text"]), ("draft", self.DRAFT))
        self.assertNotEqual(values["manual_token"], token)

    def test_manual_send_runs_exactly_once_without_clipboard_selection_or_storage(self):
        text = "  保留首尾空白\n第二行  "
        blocked = ("_selection_target", "_read_selection", "_copy_current_selection",
                   "set_clipboard_text", "get_clipboard_text", "tap_ctrl")
        with ExitStack() as stack:
            mocks = {name: stack.enter_context(
                patch.object(self.core, name, side_effect=AssertionError(name))) for name in blocked}
            self.send_manual(text)
        self.assertEqual(self.sent, [text])
        self.assertEqual(self.runtime.models["result"]["original"], text)
        self.assertNotIn("settings", self.runtime.surface_ids)
        self.assertEqual(self.core.generate_candidates_streaming.call_count, 1)
        self.assertIsNone(self.runtime._manual_request)
        self.assertEqual(self.runtime.manual_draft, text)
        for name, mock in mocks.items():
            with self.subTest(name=name):
                mock.assert_not_called()
        self.assertNotIn(text.strip(), " ".join(map(str, self.core.log.call_args_list)))
        self.assertNotIn(text.strip(), Path(self.core.CONFIG_PATH).read_text(encoding="utf-8"))

    def test_manual_picker_blocks_rebind_replace_and_manual_back_preserves_edits(self):
        text = self.send_manual()
        result = self.runtime.models["result"]
        self.assertTrue(result["manual"])
        self.assertEqual(result["target"], "none")
        self.assertFalse(result["can_replace"])
        picker = self.runtime.picker
        self.assertTrue(picker.manual)
        self.assertIsNone(picker.target)
        candidate = result["candidates"][0]

        self.runtime.restore_editor = Mock(return_value=True)
        with patch.object(self.core, "_selection_target", side_effect=AssertionError("selection read")), \
                patch.object(self.core, "_read_selection", side_effect=AssertionError("selection read")), \
                patch.object(self.core, "_copy_current_selection", side_effect=AssertionError("selection read")), \
                patch.object(self.core, "_apply_choice") as apply:
            self.intent("result", "use_selection")
            self.runtime.dispatch(("fresh_selection", picker, self.TARGET, "Synthetic fresh", "Fixture", None))
            self.intent("result", "replace", index=0, candidate_token=candidate["candidate_token"])
            apply.assert_not_called()
        self.runtime.restore_editor.assert_not_called()
        self.assertIs(self.runtime.picker, picker)
        self.assertIsNone(picker.target)
        self.assertIsNone(picker.fresh)
        self.assertIsNone(picker.failed_app)
        result = self.runtime.models["result"]
        self.assertEqual(result["target"], "none")
        self.assertFalse(result["can_replace"])
        self.assertTrue(result["manual"])

        self.intent("result", "dismiss")
        self.assertNotIn("result", self.runtime.surface_ids)
        self.assertTrue(self.runtime.kept[1].manual)
        self.assertIsNone(self.runtime.kept[1].target)
        self.runtime.dispatch(("web_shortcut", "reopen", None))
        result = self.runtime.models["result"]
        self.assertTrue(result["manual"])
        self.assertEqual(result["target"], "none")
        self.assertFalse(result["can_replace"])

        before = len(self.shell.messages)
        self.intent("result", "manual_back")
        self.assertNotIn("result", self.runtime.surface_ids)
        self.assertIn("settings", self.runtime.surface_ids)
        values = self.runtime.models["settings"]["values"]
        self.assertEqual((self.runtime.models["settings"]["page"], values["manual_text"]), ("draft", text))
        self.assertTrue(self.runtime.kept[1].manual)
        new_messages = self.shell.messages[before:]
        self.assertFalse(any(m["method"] == "surface.activate" for m in new_messages))
        self.assertEqual(self.sent, [text])

        self.intent("settings", "dismiss", draft="")
        self.assertNotIn("settings", self.runtime.surface_ids)
        self.runtime.dispatch(("web_shortcut", "reopen", None))
        self.assertIn("result", self.runtime.surface_ids)
        self.assertTrue(self.runtime.models["result"]["manual"])
        self.intent("result", "manual_back")
        values = self.runtime.models["settings"]["values"]
        self.assertEqual((self.runtime.models["settings"]["page"], values["manual_text"]), ("draft", ""))
        self.assertEqual(self.sent, [text])

    def test_manual_review_manual_back_and_normal_result_ignores_manual_back(self):
        self.send_manual()
        result = self.runtime.models["result"]
        self.intent("result", "review", mode="compare", index=0,
                    candidate_token=result["candidates"][0]["candidate_token"])
        review = self.runtime.models["review"]
        self.assertTrue(review["manual"])
        self.assertEqual(review["target"], "none")
        self.assertFalse(review["can_replace"])
        self.intent("review", "manual_back")
        self.assertNotIn("review", self.runtime.surface_ids)
        self.assertEqual(self.runtime.models["settings"]["page"], "draft")
        self.assertTrue(self.runtime.kept[1].manual)

        self.intent("settings", "dismiss")
        self.runtime._clear_kept()
        session = self.core.new_enhancement_session("normal draft")
        request = object()
        pending = session.start_initial(session.candidate_ids[0])
        session.finish(pending.ids, "Normal candidate")
        self.runtime.dispatch(("picker", "normal draft", (5, 10), request, self.TARGET,
                               session, "selection", None))
        self.assertNotIn("manual", self.runtime.models["result"])
        self.assertIs(self.runtime.picker.target, self.TARGET)
        self.intent("result", "manual_back")
        self.assertIn("result", self.runtime.surface_ids)
        self.assertNotIn("settings", self.runtime.surface_ids)


class OnboardingManualTests(TestCase):
    def make_runtime(self, *, live, config):
        fixture = UIFixture(config=config, portable_live=live)
        self.addCleanup(fixture.close)
        core = fixture.app
        core.log = Mock()
        patch.object(core.credentials, "status", return_value="missing").start()
        self.addCleanup(patch.stopall)
        core.run_enhancement = Mock(side_effect=AssertionError("Unexpected model call"))
        shell = FakeShell()
        runtime = WebRuntime(core, shell, submit=lambda fn: fn(), post=lambda fn: fn(),
                              clock=lambda: 1.0, dots=SimpleNamespace(hide_entries=Mock(), expanded=False),
                              monitor_at=lambda point: "DISPLAY1")
        core._ui_sink = runtime.dispatch
        self.addCleanup(setattr, core, "_ui_sink", None)
        shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        runtime.dispatch(("onboarding",))
        return core, shell, runtime

    def test_last_step_manual_finish_opens_empty_draft_without_key_or_leftover(self):
        core, shell, runtime = self.make_runtime(live=True, config={"language": "en", "candidates": 1})
        self.assertFalse(runtime.models["onboarding"]["manual_available"])
        for _ in range(4):
            shell.emit("intent", surface_id=runtime.surface_ids["onboarding"], name="onboarding_next", args={})
        self.assertEqual(runtime.models["onboarding"]["step"], 4)
        self.assertTrue(runtime.models["onboarding"]["manual_available"])
        # Step 3 may already have opened providers; finishing into draft reuses one settings surface.
        runtime.onboarding_step = 3
        runtime._show_onboarding()
        shell.emit("intent", surface_id=runtime.surface_ids["onboarding"], name="providers", args={})
        settings_id = runtime.surface_ids["settings"]
        self.assertEqual(runtime.settings_page, "providers")
        runtime.onboarding_step = 4
        runtime._show_onboarding()
        shell.emit("intent", surface_id=runtime.surface_ids["onboarding"], name="onboarding_finish",
                   args={"draft": True})
        self.assertEqual(core.get_scenario(), "development")
        self.assertNotIn("onboarding", runtime.surface_ids)
        self.assertEqual(runtime.settings_page, "draft")
        self.assertEqual(runtime.models["settings"]["page"], "draft")
        values = runtime.models["settings"]["values"]
        self.assertEqual(values["manual_text"], "")
        self.assertTrue(values["manual_available"])
        self.assertTrue(settings_id)
        self.assertEqual(set(runtime.surface_ids), {"settings"})

    def test_old_finish_and_offline_demo_do_not_enable_draft(self):
        core, shell, runtime = self.make_runtime(live=False, config={"language": "en", "candidates": 1})
        for _ in range(4):
            shell.emit("intent", surface_id=runtime.surface_ids["onboarding"], name="onboarding_next", args={})
        self.assertFalse(runtime.models["onboarding"]["manual_available"])
        shell.emit("intent", surface_id=runtime.surface_ids["onboarding"], name="onboarding_finish",
                   args={"draft": True})
        self.assertEqual(core.get_scenario(), "development")
        self.assertNotIn("onboarding", runtime.surface_ids)
        self.assertNotEqual(runtime.settings_page, "draft")
        self.assertNotIn("settings", runtime.surface_ids)
        self.assertIn("notice", runtime.surface_ids)

    def test_draft_flag_true_before_last_step_keeps_old_finish(self):
        core, shell, runtime = self.make_runtime(live=True, config={"language": "en", "candidates": 1})
        shell.emit("intent", surface_id=runtime.surface_ids["onboarding"], name="onboarding_finish",
                   args={"draft": True})
        self.assertEqual(core.get_scenario(), "development")
        self.assertNotEqual(runtime.settings_page, "draft")
        self.assertEqual(runtime.settings_page, "providers")
        self.assertNotIn("onboarding", runtime.surface_ids)
