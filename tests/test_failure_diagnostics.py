"""Exercise generation failure handling with synthetic text and in-memory transport."""
from copy import deepcopy
from io import BytesIO
import json
from unittest import TestCase
from unittest.mock import Mock
from urllib.error import HTTPError, URLError

from ui_fixture import UIFixture
from enhancement import Session, Settings
from model_client import Client, ModelError, Result, Usage, model_failure_log, provider_failure_reason
from ui.contract.py.transport import ContractError, FakeShell, validate_view
from ui.web_runtime import ContinuationState, WebRuntime


LUNA = "opencode:gpt-6-luna"
FLASH = "opencode:deepseek-v4.1-flash"
ORIGINAL = "Synthetic draft for an editor."
MARKER = "fixture-private-value"


def result(text):
    return Result(text, Usage(), 10, 0.1, 0.2, 1)


def http_error(status):
    return HTTPError("https://example.invalid/" + MARKER, status, MARKER, {}, BytesIO(MARKER.encode()))


class FailureDiagnosticsTests(TestCase):
    def setUp(self):
        fixture = UIFixture(config={"scenario": "writing", "language": "en", "history_enabled": False},
                            portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.aoi_post = Mock()
        self.core.log = Mock()
        self.shell = FakeShell()
        self.jobs = []
        self.runtime = WebRuntime(self.core, self.shell, submit=self.jobs.append, post=lambda fn: fn())
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        self.session = Session(ORIGINAL, [Settings(model, "writing", "quick", "") for model in (LUNA, FLASH)])

    def intent(self, surface, action, **args):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids[surface], name=action, args=args)

    def logs(self):
        lines = [call.args[0] for call in self.core.log.call_args_list]
        self.assertNotIn(MARKER, "\n".join(lines))
        return lines

    def test_initial_exception_clears_its_preview_and_keeps_other_slot(self):
        def generate(_system, _user, *, model, on_delta, **_options):
            if model == LUNA:
                on_delta(MARKER)
                raise RuntimeError(MARKER)
            return result("Successful sibling.")

        def broken_callback(ids, state, _text):
            if ids.candidate_id == self.session.candidate_ids[0] and state == "rewrite_error":
                raise type(MARKER, (RuntimeError,), {})(MARKER)

        self.core._call_model_stream = Mock(side_effect=generate)
        candidates = self.core.generate_candidates_streaming(
            ORIGINAL, None, session=self.session, on_event=broken_callback)
        self.assertEqual(candidates, ["Successful sibling."])
        self.assertEqual(self.core._call_model_stream.call_count, 2)
        failed, successful = self.session.candidate_ids
        self.assertEqual(self.session.status(failed), (False, "", "rewrite_error"))
        self.assertEqual(self.session.selected(successful).text, "Successful sibling.")
        self.runtime._open_picker(ORIGINAL, None, object(), session=self.session, source="manual")
        card = self.shell.model("result")["candidates"][0]
        self.assertEqual((card["status"], card["text"], card["failure"]["reason"]),
                         ("failed", "", "local_processing"))
        self.assertTrue(card["failure"]["can_retry"])
        self.assertIn("model_failure stage=candidate_initial type=RuntimeError code=rewrite_error task=quick", self.logs())
        self.assertIn("model_failure stage=candidate_callback type=Exception code=rewrite_error task=quick", self.logs())

    def test_regenerate_and_refine_keep_versions_and_only_retry_the_selected_attempt(self):
        for index, key in enumerate(self.session.candidate_ids):
            initial = self.session.start_initial(key)
            self.session.finish(initial.ids, f"Version one, candidate {index}.")
        self.runtime._open_picker(ORIGINAL, None, object(), session=self.session, source="manual")
        self.core.run_enhancement = Mock(
            side_effect=[RuntimeError(MARKER), ModelError("provider_http", status=400), ModelError("truncated")])
        old_cards = self.shell.model("result")["candidates"]
        self.runtime._regenerate(self.runtime.picker)
        self.jobs.pop(0)()
        self.jobs.pop(0)()
        cards = self.shell.model("result")["candidates"]
        self.assertEqual([card["text"] for card in cards], [card["text"] for card in old_cards])
        self.assertEqual([card["candidate_token"] for card in cards], [card["candidate_token"] for card in old_cards])
        self.assertEqual([card["failure"]["reason"] for card in cards], ["local_processing", "request_parameters"])
        self.assertEqual([card["iteration"] for card in cards], ["failed", "failed"])
        failure = cards[1]["failure"]
        self.intent("result", "retry", index=1, candidate_token=cards[1]["candidate_token"], attempt=failure["attempt"])
        self.intent("result", "retry", index=1, candidate_token=cards[1]["candidate_token"], attempt=failure["attempt"])
        self.assertEqual(len(self.jobs), 1)
        self.jobs.pop(0)()
        self.assertEqual(self.core.run_enhancement.call_args.args[2].max_attempts, 1)
        retried = self.shell.model("result")["candidates"][1]
        self.assertEqual(retried["failure"]["reason"], "truncated")
        self.assertNotEqual(retried["failure"]["attempt"], failure["attempt"])
        self.assertEqual(retried["text"], cards[1]["text"])
        self.core.run_enhancement.side_effect = ModelError("rate_limit", status=429)
        self.runtime._iterate(self.runtime.picker, 0, cards[0], feedback="Use a more direct tone.")
        self.jobs.pop(0)()
        self.assertEqual(self.shell.model("result")["candidates"][0]["failure"]["reason"], "rate_limit")
        failure_logs = [line for line in self.logs() if "stage=candidate_" in line]
        self.assertEqual(len(failure_logs), 4)
        self.assertIn("stage=candidate_regenerate type=ModelError code=request_parameters task=regenerate http_status=400",
                      failure_logs[1])
        self.assertIn("stage=candidate_retry type=ModelError code=truncated", failure_logs[2])
        self.assertIn("stage=candidate_refine type=ModelError code=rate_limit task=refine http_status=429",
                      failure_logs[3])
        self.core.set_clipboard_text.assert_not_called()

    def test_late_failure_cannot_settle_new_attempt_or_clear_its_preview(self):
        key = self.session.candidate_ids[0]
        first = self.session.start_initial(key)
        self.session.cancel(first.ids)
        retry = self.session.retry_failed(key, first.ids.request_id)
        self.session.progress(retry.ids, "New preview")
        callback = Mock()
        self.core.fail_enhancement(self.session, first, "candidate_initial", RuntimeError(MARKER), on_event=callback)
        callback.assert_not_called()
        self.assertEqual(self.session.status(key), (True, "New preview", None))
        self.assertTrue(self.session.is_current_attempt(retry.ids))
        self.logs()

    def test_provider_http_and_transport_failures_keep_safe_classification(self):
        cases = [
            (http_error(400), "request_parameters"), (http_error(422), "request_parameters"),
            (http_error(401), "authentication"), (http_error(403), "authentication"),
            (http_error(404), "model_unavailable"), (http_error(429), "rate_limit"),
            (http_error(502), "provider_service"), (http_error(504), "timeout"),
            (http_error(418), "provider"), (TimeoutError(MARKER), "timeout"),
            (URLError(MARKER), "network"),
        ]
        for failure, expected in cases:
            with self.subTest(failure=type(failure).__name__, expected=expected):
                transport = Mock(side_effect=failure)
                client = Client(lambda _: "fixture-key", open_request=transport, retry=False)
                with self.assertRaises(ModelError) as raised:
                    client.generate(LUNA, "quick", "fixture instruction", ORIGINAL)
                self.assertEqual(provider_failure_reason(raised.exception), expected)
                transport.assert_called_once()
                self.assertNotIn(MARKER, model_failure_log("provider_connection", raised.exception))
        for code, reason in (("missing_credential", "missing_credential"),
                             ("invalid_credential", "invalid_credential"),
                             ("secure_storage_read_failed", "credential_store"),
                             ("model_not_admitted", "model_unavailable")):
            self.assertEqual(provider_failure_reason(ModelError(code)), reason)
        self.assertEqual(model_failure_log(MARKER, ModelError(MARKER, status=MARKER), task=MARKER),
                         "model_failure stage=unknown type=ModelError code=unknown_model_error")

    def test_provider_test_clears_pending_after_unexpected_error(self):
        self.runtime._show_settings("providers")
        self.core.test_provider_connection = Mock(side_effect=RuntimeError(MARKER))
        self.runtime._test_provider("openai", "fixture-key")
        self.assertEqual(self.runtime._provider("openai")["status"], "connection_pending")
        self.jobs.pop(0)()
        report = self.runtime._provider("openai")
        self.assertEqual((report["trial"], report["reason"]), ("connection_failed", "local_processing"))
        model = deepcopy(self.shell.model("settings"))
        validate_view("settings", model)
        self.assertIn("model_failure stage=provider_connection type=RuntimeError code=rewrite_error", self.logs())

    def test_continuation_failure_keeps_draft_and_allows_manual_retry(self):
        state = self.runtime.continuation = ContinuationState((1, 2), None, 0, settings=self.core.continuation_settings(),
                                                             phase="input")
        self.core.run_continuation = Mock(side_effect=[RuntimeError(MARKER), ModelError("continuation_perspective")])
        for expected in ("local_processing", "continuation_perspective"):
            self.runtime._send_continuation(state, ORIGINAL)
            self.jobs.pop(0)()
            self.jobs.pop(0)()
            model = deepcopy(self.shell.model("review"))
            view = model["continuation"]
            self.assertIsNone(self.runtime.continuation_request)
            self.assertEqual((view["phase"], view["prefix"], view["suffix"], view["failure"]),
                             ("input", ORIGINAL, "", expected))
            validate_view("review", model)
            model["continuation"]["failure"] = MARKER
            with self.assertRaises(ContractError):
                validate_view("review", model)
        self.assertEqual(self.core.run_continuation.call_count, 2)
        self.assertIn("model_failure stage=continuation_generate type=RuntimeError code=rewrite_error task=continuation",
                      self.logs())
        self.core.set_clipboard_text.assert_not_called()

    def test_continuation_parser_diagnoses_clear_perspective_changes(self):
        self.core._model_client.generate = Mock(return_value=result(json.dumps({"suffix": " I can help with that."})))
        settings = self.core.continuation_settings()
        for prefix, expected in (("I'm editing a draft.", "continuation_perspective"),
                                 ("Could you edit my draft?", "invalid_response")):
            with self.subTest(prefix=prefix):
                with self.assertRaises(ModelError) as raised:
                    self.core.run_continuation(prefix, settings, None, lambda: False)
                self.assertEqual(raised.exception.code, expected)

    def test_guard_records_only_safe_fields_and_clears_busy(self):
        request = object()
        self.core._ui_post = Mock()
        self.core._guarded_request(request, Mock(side_effect=ValueError(MARKER)))
        calls = self.core._ui_post.call_args_list
        self.assertEqual(calls[0].args[0], ("chip_busy", request, True))
        self.assertEqual(calls[-1].args[0], ("chip_busy", request, False))
        self.assertIn("model_failure stage=request_guard type=ValueError code=rewrite_error", self.logs())
