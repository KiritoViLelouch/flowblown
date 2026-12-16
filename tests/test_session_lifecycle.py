"""Candidate lifecycle regressions using an inert shell and synthetic transport."""
from copy import deepcopy
from io import BytesIO
from queue import Queue
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import Mock

from ui_fixture import UIFixture
from enhancement import Session, Settings
from model_client import ModelError, Operation, Result, Usage
from ui.contract.py.transport import FakeShell, validate_view
from ui.web_runtime import WebRuntime
from ui_fixture import UIFixture


DRAFT = "Synthetic text submitted for a rewrite."
LUNA = "opencode:gpt-6-luna"
FLASH = "opencode:deepseek-v4.1-flash"
GEMINI = "gemini:gemini-3.1-flash-lite"


def response():
    stream = BytesIO(
        b'data: {"choices":[{"delta":{"content":"Synthetic candidate."},"finish_reason":null}]}\n\n'
        b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    )
    stream.status = 200
    return stream


class SessionLifecycleTests(TestCase):
    def setUp(self):
        fixture = UIFixture(config={"scenario": "writing", "language": "en", "history_enabled": False},
                            portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.core.log = Mock()
        self.stream = self.core._call_model_stream
        self.core._call_model_stream = Mock(return_value=Result("Finished draft.", Usage(), 1, 0.01, 0.02, 1))
        self.core._bind_selection = Mock(return_value=None)
        self.core.aoi_post = Mock()
        self.shell = FakeShell()
        self.jobs = []
        self.runtime = WebRuntime(self.core, self.shell, submit=self.jobs.append, post=lambda fn: fn())
        self.shell.emit("shell.ready", versions={"shell": "fixture", "webview": "fixture"})
        self.session = Session(DRAFT, [Settings(model, "writing", "quick", "") for model in (LUNA, FLASH, LUNA)])
        self.core.new_enhancement_session = Mock(return_value=self.session)

    def begin(self, sink=None):
        self.core._ui_sink = self.runtime.dispatch if sink is None else sink
        self.core._run_request(DRAFT, None, object(), (501, 502))

    def intent(self, action, **args):
        self.shell.emit("intent", surface_id=self.runtime.surface_ids["result"], name=action, args=args)

    def test_initial_slots_are_pending_on_first_render(self):
        frames = []

        def sink(event):
            self.runtime.dispatch(event)
            if event[0] == "picker":
                frames.append(deepcopy(self.shell.model("result")))

        self.begin(sink)
        (first,) = frames
        self.assertEqual(first["state"], "generating")
        self.assertTrue(all(card["status"] in {"waiting", "queued"} and "failure" not in card
                            for card in first["candidates"]))

    def test_request_waits_for_picker_and_early_stop_prevents_transport(self):
        events = []
        self.begin(events.append)
        self.core._call_model_stream.assert_not_called()
        self.assertEqual([event[0] for event in events], ["picker"])
        self.runtime.dispatch(events.pop(0))
        requests = self.session.pending_requests()
        self.intent("stop")
        for job in self.jobs:
            job()
        self.core._call_model_stream.assert_not_called()
        view = self.shell.model("result")
        self.assertEqual((view["state"], [card["status"] for card in view["candidates"]]),
                         ("cancelled", ["cancelled"] * 3))
        log = "\n".join(call.args[0] for call in self.core.log.call_args_list)
        for request in requests:
            self.assertIn(f"candidate_event request_id={request.request_id} state=cancelled reason=user_stop", log)

    def test_close_or_replacement_cancels_before_queued_worker_and_records_reason(self):
        for reason in ("window_closed", "replaced"):
            with self.subTest(reason=reason):
                self.session = Session(DRAFT, [Settings(LUNA, "writing", "quick", "")])
                self.core.new_enhancement_session.return_value = self.session
                self.begin()
                (request,) = self.session.pending_requests()
                if reason == "replaced":
                    next_session = Session("Another synthetic draft.", [Settings(FLASH, "writing", "quick", "")])
                    self.runtime._open_picker(next_session.original_draft, None, object(), session=next_session)
                else:
                    self.intent("dismiss")
                    self.assertIsNone(self.shell.model("result"))
                self.jobs.pop(0)()
                self.core._call_model_stream.assert_not_called()
                self.core.log.assert_any_call(
                    f"candidate_event request_id={request.request_id} state=cancelled reason={reason}")

    def test_changed_preferences_cancel_unsent_requests_with_their_own_reason(self):
        self.begin()
        requests = self.session.pending_requests()
        self.core.engineering_mode = "changed"
        self.jobs.pop(0)()
        self.core._call_model_stream.assert_not_called()
        view = self.shell.model("result")
        self.assertEqual(view["state"], "cancelled")
        for request, card in zip(requests, view["candidates"]):
            self.assertEqual((card["status"], card["failure"]["reason"]), ("cancelled", "preferences_changed"))
            self.assertFalse(card["failure"]["can_retry"])
            self.core.log.assert_any_call(
                f"candidate_event request_id={request.request_id} state=cancelled reason=preferences_changed")

    def test_dispatch_failure_settles_each_registered_slot(self):
        self.runtime.submit = Mock(side_effect=RuntimeError("Synthetic worker unavailable."))
        self.begin()
        self.core._call_model_stream.assert_not_called()
        view = self.shell.model("result")
        self.assertEqual(view["state"], "provider")
        self.assertTrue(all(card["status"] == "failed" and card["failure"]["can_retry"]
                            for card in view["candidates"]))

    def test_opencode_only_queues_third_slot_and_delivers_fast_sibling_first(self):
        self.session = Session(DRAFT, [Settings(model, "writing", "quick", "")
                                      for model in (LUNA, FLASH, LUNA, GEMINI)])
        self.core.new_enhancement_session.return_value = self.session
        messages = Queue()
        self.begin(messages.put)
        self.runtime.dispatch(messages.get(timeout=3))
        requests = self.session.pending_requests()
        release = {request.request_id: Event() for request in requests}
        wire = Queue()
        operations = []

        def new_operation(*args, **options):
            operation = Operation(*args, **options)
            operations.append(operation)
            return operation

        def generate(_system, _user, *, request_id, operation, **_options):
            wire.put((request_id, operation))
            if not release[request_id].wait(4):
                raise AssertionError("fixture response timed out")
            if request_id == requests[0].request_id:
                raise ModelError("connection_interrupted")
            return Result("Completed candidate.", Usage(), 1, 0.01, 0.02, 1)

        self.core.Operation = new_operation
        self.core._call_model_stream.side_effect = generate
        worker = Thread(target=self.jobs.pop(0), daemon=True)
        worker.start()
        try:
            first_wave = dict(wire.get(timeout=3) for _ in range(3))
            self.assertEqual(set(first_wave), {requests[i].request_id for i in (0, 1, 3)})
            self.assertCountEqual(operations, first_wave.values())
            self.runtime._render_picker()
            first = deepcopy(self.shell.model("result"))
            self.assertEqual(first["candidates"][2]["status"], "queued")
            self.assertNotIn("failure", first["candidates"][0])

            release[requests[1].request_id].set()
            third_id, third_operation = wire.get(timeout=3)
            self.assertEqual(third_id, requests[2].request_id)
            self.assertNotIn(third_operation, first_wave.values())
            self.assertTrue(all(operation.max_attempts == 1 for operation in first_wave.values()))
            self.assertEqual(third_operation.max_attempts, 1)
            self.runtime._render_picker()
            partial = deepcopy(self.shell.model("result"))
            self.assertEqual((partial["state"], partial["sel"]), ("generating", 1))
            self.assertEqual(partial["candidates"][1]["text"], "Completed candidate.")
        finally:
            for event in release.values():
                event.set()
            worker.join(5)
        self.assertFalse(worker.is_alive())
        self.runtime._render_picker()
        final = self.shell.model("result")
        self.assertEqual((final["state"], final["sel"]), ("partial", 1))
        self.assertEqual(final["candidates"][0]["failure"]["reason"], "connection_interrupted")
        self.assertEqual(final["candidates"][1]["candidate_token"], partial["candidates"][1]["candidate_token"])
        self.assertEqual(self.core._call_model_stream.call_count, 4)

    def test_rewrites_and_retries_use_same_private_route_session_but_new_attempt_ids(self):
        self.core._call_model_stream = self.stream
        client = self.core._model_client
        client.credential = lambda _provider: "synthetic-key"
        client.open_request = Mock(side_effect=[response(), ConnectionResetError(), response(), response(), response()])
        key = self.session.candidate_ids[0]
        first = self.session.start_initial(key)
        self.core.run_enhancement_worker(self.session, first, stage="candidate_initial")
        rewrite = self.session.regenerate(key)
        self.core.run_enhancement_worker(self.session, rewrite, stage="candidate_regenerate")
        retry = self.session.retry_failed(key, rewrite.ids.request_id)
        self.core.run_enhancement_worker(self.session, retry, stage="candidate_retry")
        another_session = Session(DRAFT, [Settings(LUNA, "writing", "quick", "")])
        other = another_session.start_initial(another_session.candidate_ids[0])
        self.core.run_enhancement_worker(another_session, other, stage="candidate_initial")
        client.session = "existing-explicit-route-session"
        explicit = self.session.regenerate(key)
        self.core.run_enhancement_worker(self.session, explicit, stage="candidate_regenerate")
        route_headers = [call.args[0].get_header("X-opencode-session") for call in client.open_request.call_args_list]
        self.assertEqual(route_headers, [self.session.route_session] * 3 +
                         [another_session.route_session, client.session])
        self.assertNotEqual(route_headers[0], route_headers[3])
        self.assertNotEqual(route_headers[0], self.session.id)
        log = "\n".join(call.args[0] for call in self.core.log.call_args_list)
        for attempt in (first, rewrite, retry, other, explicit):
            self.assertIn(f"generation_attempt attempt_id={attempt.ids.request_id}-1 ", log)
            self.assertIn(f"candidate_event request_id={attempt.ids.request_id} ", log)
        for value in {*route_headers, DRAFT, "synthetic-key"}:
            self.assertNotIn(value, log)

    def test_interruption_and_quota_have_distinct_contract_reasons(self):
        errors = ("connection_interrupted", "quota_exhausted", "transport_error")
        for key, error in zip(self.session.candidate_ids, errors):
            request = self.session.start_initial(key)
            self.session.fail(request.ids, error)
        self.runtime._open_picker(DRAFT, None, object(), session=self.session)
        view = self.shell.model("result")
        validate_view("result", view)
        self.assertEqual(view["state"], "provider")
        self.assertEqual([card["failure"]["reason"] for card in view["candidates"]], list(errors))
        self.assertTrue(all(card["failure"]["can_retry"] for card in view["candidates"]))
