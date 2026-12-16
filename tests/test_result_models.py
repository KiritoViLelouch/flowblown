"""Exercise picker-local model routing over the offline Windows bridge."""
from unittest import TestCase
from unittest.mock import Mock

from ui_fixture import UIFixture
from enhancement import Session, Settings
from ui.contract.py.transport import ContractError, FakeShell, notification
from ui.web_runtime import WebRuntime


LUNA = "opencode:gpt-6-luna"
FLASH = "opencode:deepseek-v4.1-flash"
GEMINI = "gemini:gemini-3.1-flash-lite"


class ResultModelTests(TestCase):
    def setUp(self):
        fixture = UIFixture(config={"scenario": "writing", "language": "en", "history_enabled": False},
                            portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.aoi_post = Mock()
        self.core.run_enhancement = Mock()
        self.now = 400.0
        self.jobs = []
        self.shell = FakeShell()
        self.runtime = WebRuntime(self.core, self.shell, submit=self.jobs.append, post=lambda callback: callback(),
                                  clock=lambda: self.now)
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})

    def open_result(self, *models, failed=()):
        original = "Synthetic draft for a weekly review."
        self.session = Session(original, [Settings(model, "writing", "quick", "") for model in models])
        for index, key in enumerate(self.session.candidate_ids):
            request = self.session.start_initial(key)
            if index in failed:
                self.session.fail(request.ids, "timeout")
            else:
                self.session.finish(request.ids, f"Synthetic candidate {index + 1}.")
        self.runtime._open_picker(original, None, object(), session=self.session, source="manual")

    def intent(self, surface, name, **args):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids[surface], name=name, args=args)

    def args(self, index=0, surface="result"):
        card = self.shell.model(surface)["candidates"][index]
        return dict(index=index, candidate_token=card["candidate_token"], generation_token=card["generation_token"])

    def select_model(self, model, index=0, surface="result"):
        self.intent(surface, "set_next_model", model=model, **self.args(index, surface))

    def payloads(self):
        while self.jobs:
            self.jobs.pop(0)()
        return [call.args[1] for call in self.core.run_enhancement.call_args_list]

    def test_override_survives_candidates_views_versions_and_reopening(self):
        self.open_result(LUNA, GEMINI)
        config = self.core._cfg.copy()
        request = self.session.regenerate(self.session.candidate_ids[0])
        self.session.finish(request.ids, "Second version from Luna.")
        self.runtime.dispatch(("session_event", request.ids, "success"))
        self.select_model(FLASH)
        result = self.shell.model("result")
        self.assertEqual([card["model"] for card in result["candidates"]], [LUNA, GEMINI])
        self.assertEqual([card["next_model"] for card in result["candidates"]], [FLASH, FLASH])
        self.intent("result", "review", mode="refine", index=0, candidate_token=self.args()["candidate_token"])
        self.intent("review", "version", index=0, change=-1)
        self.assertEqual(self.shell.model("review")["candidates"][0]["next_model"], FLASH)
        self.intent("review", "select_candidate", index=1)
        review = self.shell.model("review")
        self.assertEqual(review["sel"], 1)
        self.assertEqual(review["candidates"][1]["next_model"], FLASH)
        self.intent("review", "back_compact")
        self.intent("result", "dismiss")
        self.runtime._reopen()
        self.assertEqual(self.shell.model("result")["candidates"][1]["next_model"], FLASH)
        self.select_model(None, index=1)
        self.assertTrue(all("next_model" not in card for card in self.shell.model("result")["candidates"]))
        self.assertEqual(self.core._cfg, config)
        self.assertEqual(self.payloads(), [])

    def test_single_regenerate_uses_visible_override_and_rejects_stale_or_double_intents(self):
        self.open_result(LUNA)
        stale = self.args()
        self.select_model(FLASH)
        current = self.args()
        self.intent("result", "regenerate_candidate", **stale)
        self.assertEqual(self.payloads(), [])
        self.intent("result", "regenerate_candidate", **current)
        self.intent("result", "regenerate_candidate", **current)
        (request,) = self.payloads()
        self.assertEqual(request.settings.model, FLASH)
        self.assertEqual(self.shell.model("result")["candidates"][0]["iteration"], "updating")
        self.session.fail(request.ids, "timeout")
        self.runtime.dispatch(("session_event", request.ids, "error"))
        self.intent("result", "regenerate_candidate", **current)
        self.assertEqual(self.payloads(), [request])

    def test_cross_provider_regenerate_asks_and_failure_retry_uses_failed_route(self):
        self.open_result(LUNA)
        self.select_model(GEMINI)
        baseline = self.shell.model("result")
        original_id = self.runtime.surface_ids["result"]
        offset = len(self.shell.messages)
        self.intent("result", "regenerate_candidate", **self.args())
        self.assertIsNotNone(self.shell.model("confirm"))
        self.assertIsNone(self.shell.model("result"))
        hide, show = self.shell.messages[offset:]
        self.assertEqual((hide["method"], hide["params"]["id"]), ("surface.hide", original_id))
        self.assertEqual(show["method"], "surface.show")
        self.assertTrue(show["params"]["defer_focus"])
        self.intent("confirm", "dismiss")
        self.assertEqual(self.shell.model("result"), baseline)
        self.assertNotEqual(self.runtime.surface_ids["result"], original_id)
        self.assertEqual(self.payloads(), [])
        self.intent("result", "regenerate_candidate", **self.args())
        confirm_id = self.runtime.surface_ids["confirm"]
        self.intent("confirm", "accept")
        self.shell.emit("intent", surface_id=confirm_id, name="accept", args={})
        self.assertEqual(self.shell.model("result")["candidates"][0]["iteration"], "updating")
        (request,) = self.payloads()
        self.assertEqual(request.settings.model, GEMINI)
        self.session.fail(request.ids, "timeout")
        self.runtime.dispatch(("session_event", request.ids, "error"))
        self.select_model(FLASH)
        card = self.shell.model("result")["candidates"][0]
        self.assertEqual(card["failure"]["model"], GEMINI)
        self.intent("result", "retry", index=0, candidate_token=card["candidate_token"],
                    attempt=card["failure"]["attempt"])
        self.intent("confirm", "accept")
        self.assertEqual([request.settings.model for request in self.payloads()], [GEMINI, GEMINI])

    def test_pending_results_stay_hidden_until_native_close_or_expiry(self):
        self.open_result(LUNA, LUNA)
        self.select_model(GEMINI, index=1)
        ongoing = self.session.regenerate(self.session.candidate_ids[0])
        self.runtime.dispatch(("session_event", ongoing.ids, "streaming"))
        self.intent("result", "select_candidate", index=1)
        self.intent("result", "regenerate_candidate", **self.args(1))
        self.session.finish(ongoing.ids, "Updated candidate while waiting.")
        self.runtime.dispatch(("session_event", ongoing.ids, "success"))
        self.assertIsNone(self.shell.model("result"))
        self.shell.emit("surface.closed", id=self.runtime.surface_ids["confirm"])
        result = self.shell.model("result")
        self.assertEqual(result["sel"], 1)
        self.assertEqual(result["candidates"][0]["text"], "Updated candidate while waiting.")
        self.assertEqual(result["candidates"][1]["next_model"], GEMINI)
        self.intent("result", "regenerate_candidate", **self.args(1))
        confirm_id = self.runtime.surface_ids["confirm"]
        self.now += 120
        self.shell.emit("intent", surface_id=confirm_id, name="accept", args={})
        self.assertIsNone(self.shell.model("confirm"))
        self.assertEqual(self.shell.model("result"), result)
        self.assertEqual(self.payloads(), [])

    def test_picker_replacement_retires_confirmation_and_its_late_accept(self):
        self.open_result(LUNA)
        self.select_model(GEMINI)
        self.intent("result", "regenerate_candidate", **self.args())
        confirm_id = self.runtime.surface_ids["confirm"]
        self.open_result(FLASH)
        self.assertIsNone(self.shell.model("confirm"))
        self.shell.emit("intent", surface_id=confirm_id, name="accept", args={})
        self.assertEqual(self.shell.model("result")["candidates"][0]["model"], FLASH)
        self.assertEqual(self.payloads(), [])

    def test_advanced_start_with_no_ready_result_stays_hidden_during_confirmation(self):
        self.core.get_overlay_mode = Mock(return_value="adjust")
        self.open_result(LUNA, LUNA, failed=(0, 1))
        self.select_model(GEMINI)
        ongoing = self.session.regenerate(self.session.candidate_ids[1])
        self.runtime.dispatch(("session_event", ongoing.ids, "streaming"))
        self.intent("result", "regenerate_candidate", **self.args())
        self.session.finish(ongoing.ids, "A second candidate became ready.")
        self.runtime.dispatch(("session_event", ongoing.ids, "success"))
        self.assertIsNone(self.shell.model("result"))
        self.assertIsNone(self.shell.model("review"))
        self.intent("confirm", "dismiss")
        self.assertEqual(self.shell.model("review")["candidates"][1]["text"], "A second candidate became ready.")
        self.assertTrue(self.shell.messages[-1]["params"]["defer_focus"])
        self.assertEqual(self.payloads(), [])

    def test_confirmation_focus_is_guarded_by_the_foreground_at_the_click(self):
        self.open_result(LUNA)
        self.select_model(GEMINI)
        self.core._is_visible_shell_window = Mock(return_value=True)
        self.core._restore_focus = Mock()
        for current in (912, 711):
            with self.subTest(foreground=current):
                request = notification("intent", {
                    "surface_id": self.runtime.surface_ids["result"], "name": "regenerate_candidate", "args": self.args(),
                }, "from_shell")
                self.runtime.receive({**request, "source_window": 711})
                activate = self.shell.messages[-1]
                self.assertEqual(activate["method"], "surface.activate")
                self.assertEqual(activate["params"]["source_window"], 711)
                self.core.user32.GetForegroundWindow.return_value = current
                self.shell.emit("surface.focus_changed", id=self.runtime.surface_ids["confirm"], focused=False,
                                window=817, activation=activate["params"]["activation"])
                if current == 711:
                    self.core._restore_focus.assert_called_once()
                    self.assertEqual(self.core._restore_focus.call_args.args, (817,))
                    self.assertEqual(self.core._restore_focus.call_args.kwargs["source"], 711)
                else:
                    self.core._restore_focus.assert_not_called()
                self.intent("confirm", "dismiss")
        self.assertEqual(self.payloads(), [])

    def test_batch_keeps_each_slots_route_including_failed_candidates(self):
        self.open_result(LUNA, GEMINI, failed=(1,))
        self.assertEqual(self.shell.model("result")["state"], "partial")
        self.select_model(FLASH, index=1)
        token = self.shell.model("result")["batch_token"]
        self.intent("result", "regenerate", batch_token=token)
        self.intent("result", "regenerate", batch_token=token)
        self.assertIsNone(self.shell.model("confirm"))
        requests = self.payloads()
        self.assertEqual([request.settings.model for request in requests], [LUNA, GEMINI])
        self.assertEqual([request.ids.candidate_id for request in requests], list(self.session.candidate_ids))

    def test_refine_gets_route_from_picker_and_keeps_feedback_and_depth(self):
        self.open_result(LUNA, LUNA)
        self.intent("result", "review", mode="refine", index=0, candidate_token=self.args()["candidate_token"])
        self.select_model(FLASH, surface="review")
        self.intent("review", "select_candidate", index=1)
        self.intent("review", "refine", feedback="Keep the action specific.", depth="deep", **self.args(1, "review"))
        (request,) = self.payloads()
        self.assertEqual((request.settings.model, request.settings.depth), (FLASH, "deep"))
        self.assertEqual(request.feedback, "Keep the action specific.")
        self.assertEqual(request.ids.candidate_id, self.session.candidate_ids[1])

    def test_generation_contract_rejects_missing_bindings_and_client_supplied_route_on_send(self):
        self.open_result(LUNA)
        args = self.args()
        for name, invalid in (
            ("set_next_model", {**args, "model": {"id": FLASH}}),
            ("set_next_model", {"index": 0, "model": None}),
            ("regenerate_candidate", {**args, "model": FLASH}),
            ("regenerate", {}),
            ("refine", {**args, "feedback": "Synthetic feedback", "confirm_provider": "opencode"}),
        ):
            with self.subTest(name=name), self.assertRaises(ContractError):
                notification("intent", {"surface_id": "result-1", "name": name, "args": invalid}, "from_shell")
