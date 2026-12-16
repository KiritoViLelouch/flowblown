"""Exercise wire failures with strict byte streams and no provider traffic."""

from http.client import IncompleteRead, RemoteDisconnected
from io import BytesIO
import json
from pathlib import Path
import socket
import ssl
import sys
from unittest import TestCase
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from model_client import Client, MODELS, ModelError, Operation, model_failure_log


LUNA = "opencode:gpt-6-luna"
PRIVATE = "fixture-value-never-log"


def event(data, name=None):
    kind = f"event: {name}\n" if name else ""
    return (kind + "data: " + json.dumps(data) + "\n\n").encode()


def chunk(text=None, finish=None, usage=None):
    data = {"choices": [{"delta": {"content": text}, "finish_reason": finish}]}
    if usage is not None:
        data["usage"] = usage
    return event(data)


class Response(BytesIO):
    status = 200

    def __init__(self, data, failure=None):
        super().__init__(data)
        self.failure = failure

    def __next__(self):
        try:
            return super().__next__()
        except StopIteration:
            if self.failure is not None:
                raise self.failure
            raise


class ErrorBody(BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.reads = []

    def read(self, size=-1):
        if not 0 < size <= 16384:
            raise AssertionError("HTTP error response must have a bounded read")
        self.reads.append(size)
        return super().read(size)


class Wire:
    def __init__(self, *outcomes):
        self.outcomes = iter(outcomes)
        self.requests = []

    def __call__(self, req, *, timeout):
        self.requests.append(json.loads(req.data))
        outcome = next(self.outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class SocketFixture:
    def __init__(self, *reads, send_error=None):
        self.reads = iter(reads)
        self.sent = []
        self.send_error = send_error
        self.closed = False

    def setsockopt(self, *_args):
        pass

    def makefile(self, mode):
        if mode != "rb":
            raise AssertionError(mode)
        outcome = next(self.reads)
        if isinstance(outcome, Exception):
            raise outcome
        return BytesIO(outcome)

    def sendall(self, data):
        self.sent.append(data)
        if self.send_error is not None:
            raise self.send_error

    def close(self):
        self.closed = True


def http_response(payload, status=b"200 OK", extra=b""):
    return (b"HTTP/1.1 " + status + b"\r\nConnection: close\r\nContent-Length: " + str(len(payload)).encode()
            + b"\r\n" + extra + b"\r\n" + payload)


class TransportTests(TestCase):
    def failure(self, wire, *, identity=LUNA, task="quick", client_options=None, **options):
        client = Client(lambda _: PRIVATE, open_request=wire, **(client_options or {}))
        with self.assertRaises(ModelError) as caught:
            client.generate(identity, task, PRIVATE, PRIVATE, **options)
        self.assertNotIn(PRIVATE, str(caught.exception))
        return caught.exception

    def test_local_rewrite_runtime_error_stays_local_without_retry_or_leak(self):
        from model_client import provider_failure_reason
        logs = []
        wire = Wire(RuntimeError(PRIVATE))
        client = Client(lambda _: PRIVATE, open_request=wire, diagnostics=logs.append)
        with self.assertRaises(ModelError) as caught:
            client.generate(LUNA, "quick", PRIVATE, PRIVATE)
        failure = caught.exception
        self.assertEqual(failure.code, "rewrite_error")
        self.assertEqual(provider_failure_reason(failure), "local_processing")
        self.assertEqual(len(wire.requests), 1)
        self.assertNotIn(PRIVATE, str(failure))
        log, = logs
        self.assertNotIn(PRIVATE, log)
        self.assertIn("type=RuntimeError", log)
        self.assertIn("code=rewrite_error", log)

    def test_dns_tls_and_stream_disconnect_have_distinct_causes(self):
        for exception, expected in ((URLError(socket.gaierror(socket.EAI_NONAME, PRIVATE)), "connection_failed"),
                                    (URLError(ssl.SSLCertVerificationError(1, PRIVATE)), "connection_failed"),
                                    (RemoteDisconnected(PRIVATE), "connection_interrupted"),
                                    (Response(chunk(PRIVATE), IncompleteRead(PRIVATE.encode())),
                                     "connection_interrupted")):
            with self.subTest(exception=type(exception).__name__):
                wire = Wire(exception)
                self.assertEqual(self.failure(wire, client_options={"retry": False}).code, expected)
                self.assertEqual(len(wire.requests), 1)

    def test_http_and_sse_errors_distinguish_quota_rate_parameters_and_auth(self):
        details = {"message": PRIVATE, "type": "rate_limit_error", "code": "insufficient_quota"}
        body = ErrorBody(json.dumps({"error": details}).encode())
        http = HTTPError("https://fixture.invalid/" + PRIVATE, 429, PRIVATE, {}, body)
        self.assertEqual(self.failure(Wire(http), client_options={"retry": False}).code, "quota_exhausted")
        self.assertEqual(len(body.reads), 1)
        self.assertTrue(body.closed)
        for name, body, expected in (
            (None, {"error": details}, "quota_exhausted"),
            (None, {"type": "error", "code": "usage_limit_reached", "message": PRIVATE}, "quota_exhausted"),
            ("error", {"type": "error", "error": {"type": "rate_limit_error", "message": PRIVATE}}, "rate_limit"),
            ("error", {"code": "invalid_request_error", "message": PRIVATE}, "request_parameters"),
            (None, {"error": {"status": "UNAUTHENTICATED", "message": PRIVATE}}, "authentication"),
            ("error", {"type": PRIVATE, "message": "rate limit"}, "provider_error"),
        ):
            with self.subTest(expected=expected):
                error = self.failure(Wire(Response(event(body, name))), client_options={"retry": False})
                self.assertEqual(error.code, expected)
        diagnostics = []
        error = self.failure(Wire(Response(json.dumps({"error": details}).encode())), stream=False,
                             client_options={"diagnostics": diagnostics.append})
        self.assertEqual(error.code, "quota_exhausted")
        self.assertIn("http_status=200", diagnostics[0])
        self.assertIn("upstream=quota_exhausted", diagnostics[0])
        self.assertNotIn(PRIVATE, diagnostics[0])

    def test_post_send_failure_and_partial_output_are_never_automatically_resent(self):
        for outcome, code in ((TimeoutError(PRIVATE), "timeout"),
                              (Response(chunk(PRIVATE), TimeoutError(PRIVATE)), "timeout"),
                              (Response(chunk(PRIVATE, "stop") + event({"usage": {"completion_tokens": 2}}),
                                        ConnectionResetError(PRIVATE)), "connection_interrupted")):
            with self.subTest(outcome=type(outcome).__name__):
                wire = Wire(outcome, Response(chunk("unexpected", "stop") + b"data: [DONE]\n\n"))
                self.assertEqual(self.failure(wire).code, code)
                self.assertEqual(len(wire.requests), 1)

    def test_attempt_diagnostics_are_correlated_and_contain_only_safe_fields(self):
        diagnostics = []
        response = Response(chunk(PRIVATE) + chunk(finish="stop", usage={
            "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
        }), TimeoutError(PRIVATE))
        failure = self.failure(Wire(response), client_options={"diagnostics": diagnostics.append})
        line, = diagnostics
        self.assertNotIn(PRIVATE, line)
        self.assertRegex(line, r"\battempt_id=[0-9a-f]{32}-1\b")
        for field in ("model=opencode:gpt-6-luna", "task=quick", "depth=quick", "stage=stream",
                      "type=TimeoutError", "code=timeout", "http_status=200", "finish=stop", "attempt=1",
                      "retry=no", "will_retry=no", "input_tokens=10", "output_tokens=2", "total_tokens=12",
                      "local_input_byte_limit=16384", "local_output_token_limit=8192",
                      "request_output_tokens=900", "first_token_ms="):
            self.assertIn(field, line)
        correlation = next(field for field in line.split() if field.startswith("attempt_id="))
        self.assertIn(correlation, model_failure_log("candidate_initial", failure))

    def test_preflight_diagnostics_keep_unadmitted_values_out_of_logs(self):
        diagnostics = []
        wire = Wire()
        options = {"diagnostics": diagnostics.append}
        self.assertEqual(self.failure(wire, identity=PRIVATE, task=PRIVATE,
                                      depth=PRIVATE, client_options=options).code, "model_not_admitted")
        client = Client(lambda _: PRIVATE, open_request=wire, **options)
        with self.assertRaises(ModelError) as caught:
            client.generate(LUNA, "quick", "fixture", "稿" * MODELS[LUNA].inputs[0])
        self.assertEqual(caught.exception.code, "input_budget")
        self.assertEqual(wire.requests, [])
        self.assertNotIn(PRIVATE, "\n".join(diagnostics))
        self.assertIn("attempt=0", diagnostics[0])
        self.assertIn("local_input_byte_limit=16384", diagnostics[1])

    def test_explicit_output_guard_rejects_invalid_values_before_post(self):
        for invalid in (True, 1.5, 0, 901):
            with self.subTest(output=invalid):
                wire = Wire(Response(chunk("fixture", "stop") + b"data: [DONE]\n\n"))
                self.assertEqual(self.failure(wire, output_limit=invalid, operation=Operation()).code, "output_budget")
                self.assertEqual(wire.requests, [])

    def test_long_multilingual_text_increases_only_eligible_local_budgets(self):
        cases = [
            (LUNA, "quick", "short fixture", None, 900),
            (LUNA, "quick", "字" * 2500, None, 4006),
            (LUNA, "quick", "A" * 7500, None, 3069),
            (LUNA, "quick", "字" * 5400, None, 8192),
            (LUNA, "predict", "字" * 2500, None, 600),
            (LUNA, "continuation", "字" * 2500, 400, 400),
            ("gemini:gemini-3.1-flash-lite", "continuation", "字" * 2500, 400, 400),
        ]
        for identity, task, user, explicit, expected in cases:
            with self.subTest(identity=identity, task=task, size=len(user), explicit=explicit):
                wire = Wire(Response(chunk("fixture", "stop") + b"data: [DONE]\n\n"))
                result = Client(lambda _: PRIVATE, open_request=wire).generate(
                    identity, task, "fixture", user, output_limit=explicit)
                self.assertEqual(result.text, "fixture")
                sent, = wire.requests
                self.assertEqual(sent["max_tokens"], expected)
                self.assertEqual(sent["messages"][-1]["content"], user)

    def test_retry_is_only_for_proven_before_send_and_live_remains_single_attempt(self):
        acceptable = chunk("fixture", "stop") + b"data: [DONE]\n\n"
        diagnostics = []
        first = URLError(socket.gaierror(socket.EAI_AGAIN, PRIVATE))
        wire = Wire(first, Response(acceptable))
        result = Client(lambda _: PRIVATE, open_request=wire, diagnostics=diagnostics.append).generate(
            LUNA, "quick", PRIVATE, PRIVATE)
        self.assertEqual(result.attempts, 2)
        ids = [line.split()[1].split("=", 1)[1] for line in diagnostics]
        self.assertEqual(ids[0][:-1], ids[1][:-1])
        self.assertTrue(ids[0].endswith("-1"))
        self.assertTrue(ids[1].endswith("-2"))
        self.assertIn("will_retry=yes", diagnostics[0])
        self.assertIn("retry=yes", diagnostics[1])
        live_wire = Wire(first, Response(acceptable))
        self.assertEqual(self.failure(live_wire, client_options={"retry": False}).code, "connection_failed")
        self.assertEqual(len(live_wire.requests), 1)

    def test_cancel_and_truncated_or_unrecognized_finish_yield_no_complete_result(self):
        cancelled = []
        wire = Wire(Response(chunk("fixture", "stop") + b"data: [DONE]\n\n"))
        error = self.failure(wire, cancelled=lambda: bool(cancelled), on_delta=cancelled.append)
        self.assertEqual(error.code, "cancelled")
        self.assertEqual(cancelled, ["fixture"])
        self.assertEqual(len(wire.requests), 1)
        cases = [("length", "truncated", "length"), (PRIVATE, "incomplete_stream", "unknown")]
        for finish, code, logged in cases:
            with self.subTest(code=code):
                diagnostics = []
                wire = Wire(Response(chunk("fixture", finish) + b"data: [DONE]\n\n"))
                self.assertEqual(self.failure(wire, client_options={"diagnostics": diagnostics.append}).code, code)
                line, = diagnostics
                self.assertIn("finish=" + logged, line)
                self.assertNotIn(PRIVATE, line)
                self.assertEqual(len(wire.requests), 1)

    def test_http_error_body_is_bounded_and_opaque_data_does_not_replace_status(self):
        for malformed in (b"x" * 20000 + PRIVATE.encode(), b"[" * 3000 + b"]" * 3000):
            with self.subTest(size=len(malformed)):
                body = ErrorBody(malformed)
                http = HTTPError("https://fixture.invalid/" + PRIVATE, 429, PRIVATE, {}, body)
                diagnostics = []
                error = self.failure(Wire(http), client_options={"diagnostics": diagnostics.append})
                self.assertEqual(error.code, "rate_limit")
                self.assertEqual(len(body.reads), 1)
                self.assertTrue(body.closed)
                self.assertIn("http_status=429", diagnostics[0])
                self.assertNotIn(PRIVATE, diagnostics[0])


class ProductionTransportTests(TestCase):
    def test_default_urllib_path_preserves_proxy_tls_and_refuses_redirect(self):
        dialed, handshakes, diagnostics = [], [], []
        redirect = http_response(b"", b"307 Temporary Redirect", b"Location: https://fixture.invalid/next\r\n")
        sock = SocketFixture(b"HTTP/1.1 200 Connection Established\r\n\r\n", redirect)

        def dial(address, timeout, source_address):
            dialed.append((address, timeout, source_address))
            return sock

        def tls(context, incoming, *, server_hostname):
            self.assertIs(incoming, sock)
            handshakes.append((server_hostname, context.verify_mode, context.check_hostname))
            return incoming

        proxies = {"https": "http://px-user:px-password@proxy.fixture.invalid:8080"}
        with (patch("urllib.request.getproxies", return_value=proxies),
              patch("urllib.request.proxy_bypass", return_value=False),
              patch("socket.create_connection", new=dial), patch.object(ssl.SSLContext, "wrap_socket", new=tls)):
            client = Client(lambda _: PRIVATE, diagnostics=diagnostics.append)
            with self.assertRaises(ModelError) as caught:
                client.generate(LUNA, "quick", PRIVATE, PRIVATE)
        self.assertEqual(caught.exception.status, 307)
        self.assertEqual(dialed, [(("proxy.fixture.invalid", 8080), 45, None)])
        self.assertEqual(handshakes, [("opencode.ai", ssl.CERT_REQUIRED, True)])
        proxy, header, _body = sock.sent
        self.assertTrue(proxy.startswith(b"CONNECT opencode.ai:443 "))
        self.assertIn(b"proxy-authorization: basic ", proxy.lower())
        self.assertNotIn(PRIVATE.encode(), proxy)
        self.assertTrue(header.startswith(b"POST /inference/go/openai/v1/chat/completions "))
        self.assertNotIn(b"proxy-authorization:", header.lower())
        self.assertIn("stage=headers", diagnostics[0])
        self.assertIn("headers_ms=", diagnostics[0])
        self.assertNotIn(PRIVATE, diagnostics[0])

    def test_default_urllib_reports_request_header_first_token_and_tls_failures(self):
        cases = [
            ("request", SocketFixture(send_error=BrokenPipeError(PRIVATE)), None, "connection_interrupted"),
            ("headers", SocketFixture(TimeoutError(PRIVATE)), None, "timeout"),
            ("first_token", SocketFixture(b"HTTP/1.1 200 OK\r\nContent-Length: 4\r\n\r\n"), None,
             "incomplete_stream"),
            ("tls", SocketFixture(), ssl.SSLCertVerificationError(1, PRIVATE), "connection_failed"),
        ]
        for stage, sock, handshake_error, code in cases:
            with self.subTest(stage=stage):
                dialed, diagnostics = [], []

                def dial(address, _timeout, _source_address):
                    dialed.append(address)
                    return sock

                def tls(_context, incoming, *, server_hostname):
                    self.assertEqual(server_hostname, "opencode.ai")
                    if handshake_error is not None:
                        raise handshake_error
                    return incoming

                with (patch("urllib.request.getproxies", return_value={}), patch("socket.create_connection", new=dial),
                      patch.object(ssl.SSLContext, "wrap_socket", new=tls)):
                    client = Client(lambda _: PRIVATE, diagnostics=diagnostics.append)
                    with self.assertRaises(ModelError) as caught:
                        client.generate(LUNA, "quick", PRIVATE, PRIVATE)
                self.assertEqual(caught.exception.code, code)
                self.assertEqual(len(dialed), 1)
                line, = diagnostics
                self.assertIn("stage=" + stage, line)
                self.assertNotIn(PRIVATE, line)
