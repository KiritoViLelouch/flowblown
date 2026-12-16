"""Provider protocols and the single outbound generation policy."""
from dataclasses import dataclass, field, replace
import errno
from http.client import HTTPException, HTTPSConnection, IncompleteRead, RemoteDisconnected
import json
import re
import socket
import ssl
import threading
import time
from urllib import error, request
from uuid import uuid4


MODEL_ERROR_CODES = frozenset("""
    attempt_budget authentication cancelled connection_failed connection_interrupted continuation_perspective
    distill_response_limit empty_edit
    empty_feedback empty_response inactive_candidate incomplete_response incomplete_stream
    initial_already_started input_budget invalid_credential invalid_response legacy_endpoint_unverified
    managed_credential_missing managed_credential_present missing_credential model_not_admitted
    no_complete_version not_found output_budget preferences_changed provider_confirmation_required
    provider_error provider_http provider_service quota_exhausted rate_limit request_parameters rewrite_error secure_storage_read_failed
    secure_storage_unavailable secure_storage_write_failed settings_write_failed stale_iteration
    timeout transport_error truncated unknown_depth unknown_provider unknown_model_error
""".split())


def safe_http_status(value):
    return value if type(value) is int and 100 <= value <= 599 else None


def safe_model_error(value):
    return value if type(value) is str and value in MODEL_ERROR_CODES else "unknown_model_error"


class ModelError(RuntimeError):
    def __init__(self, code, *, retryable=False, status=None, upstream=None):
        self.code, self.retryable, self.status = safe_model_error(code), retryable, safe_http_status(status)
        self.upstream = upstream if type(upstream) is str and upstream in _UPSTREAM_CODES.values() else None
        self.attempt_id = None
        super().__init__(f"{self.code} (HTTP {self.status})" if self.status else self.code)


def _http_failure_code(status):
    if status in (400, 422):
        return "request_parameters"
    if status is not None and 500 <= status <= 599 and status != 504:
        return "provider_service"
    return {401: "authentication", 402: "quota_exhausted", 403: "authentication", 404: "not_found",
            408: "timeout", 429: "rate_limit", 504: "timeout"}.get(status, "provider_http")


_UPSTREAM_CODES = {
    "insufficient_quota": "quota_exhausted", "quota_exceeded": "quota_exhausted",
    "quota_exhausted": "quota_exhausted", "insufficient_balance": "quota_exhausted",
    "billing_hard_limit_reached": "quota_exhausted", "usage_limit_reached": "quota_exhausted",
    "rate_limit_exceeded": "rate_limit", "rate_limit_error": "rate_limit", "rate_limit": "rate_limit",
    "too_many_requests": "rate_limit",
    "invalid_api_key": "authentication", "authentication_error": "authentication",
    "permission_error": "authentication", "permission_denied": "authentication", "unauthenticated": "authentication",
    "validation_error": "request_parameters", "invalid_request_error": "request_parameters",
    "invalid_argument": "request_parameters", "context_length_exceeded": "request_parameters",
    "model_not_found": "not_found", "not_found_error": "not_found",
    "overloaded_error": "provider_service", "server_error": "provider_service", "api_error": "provider_service",
    "deadline_exceeded": "timeout",
}


def _upstream_failure(body):
    """Only compare structured indicators against a finite list. Never retain upstream prose."""
    details = (body.get("error") or body) if isinstance(body, dict) else body
    if not isinstance(details, dict):
        return _UPSTREAM_CODES.get(details.lower()) if type(details) is str and len(details) <= 64 else None
    for key in ("code", "type", "status"):
        value = details.get(key)
        if type(value) is str and len(value) <= 64 and (code := _UPSTREAM_CODES.get(value.lower())):
            return code
    for key in ("code", "status"):
        if (status := safe_http_status(details.get(key))) is not None and status >= 400:
            code = _http_failure_code(status)
            if code != "provider_http":
                return code
    return None


def _provider_error(body):
    upstream = _upstream_failure(body)
    return ModelError(upstream or "provider_error", upstream=upstream)


def model_failure_code(exc):
    if type(exc) is not ModelError:
        return "rewrite_error"
    code = safe_model_error(exc.code)
    return _http_failure_code(safe_http_status(exc.status)) if code == "provider_http" else code


_FAILURE_STAGES = frozenset("""
    candidate_initial candidate_iteration candidate_refine candidate_more_complete candidate_regenerate
    candidate_retry candidate_callback candidate_finalize candidate_cache_read candidate_cache_write
    request_guard provider_connection provider_generation
    continuation_selection continuation_prepare continuation_generate continuation_finalize
""".split())
_FAILURE_TASKS = frozenset("""
    quick deep predict regenerate refine more_complete switch_model memory_distill continuation
""".split())
_FAILURE_TYPES = (
    ModelError, RuntimeError, ValueError, TypeError, AttributeError, KeyError, IndexError,
    OSError, TimeoutError, ConnectionError, AssertionError,
)
_REQUEST_ID = re.compile(r"[0-9a-f]{32}")
_ATTEMPT_ID = re.compile(r"[0-9a-f]{32}-[012]")


def model_failure_log(stage, exc, *, task=None):
    """Format only approved diagnostic fields; never access an exception message."""
    stage = stage if type(stage) is str and stage in _FAILURE_STAGES else "unknown"
    kind = next((known.__name__ for known in _FAILURE_TYPES if type(exc) is known), "Exception")
    fields = [f"stage={stage}", f"type={kind}", f"code={model_failure_code(exc)}"]
    if type(task) is str and task in _FAILURE_TASKS:
        fields.append(f"task={task}")
    status = safe_http_status(exc.status) if type(exc) is ModelError else None
    if status is not None:
        fields.append(f"http_status={status}")
    attempt_id = exc.attempt_id if type(exc) is ModelError else None
    if type(attempt_id) is str and _ATTEMPT_ID.fullmatch(attempt_id):
        fields.append(f"attempt_id={attempt_id}")
    return "model_failure " + " ".join(fields)


def provider_failure_reason(exc):
    """A display-safe provider failure category with no upstream response details."""
    return {
        "missing_credential": "missing_credential",
        "managed_credential_missing": "missing_credential",
        "invalid_credential": "invalid_credential",
        "secure_storage_unavailable": "credential_store",
        "secure_storage_read_failed": "credential_store",
        "authentication": "authentication",
        "connection_failed": "network",
        "connection_interrupted": "network",
        "transport_error": "network",
        "timeout": "timeout",
        "rate_limit": "rate_limit",
        "request_parameters": "request_parameters",
        "provider_service": "provider_service",
        "rewrite_error": "local_processing",
        "attempt_budget": "local_processing",
        "unknown_depth": "local_processing",
        "unknown_provider": "local_processing",
        "not_found": "model_unavailable",
        "model_not_admitted": "model_unavailable",
        "legacy_endpoint_unverified": "endpoint_unavailable",
        "invalid_response": "invalid_response",
        "empty_response": "invalid_response",
        "incomplete_response": "invalid_response",
        "incomplete_stream": "invalid_response",
        "truncated": "invalid_response",
    }.get(model_failure_code(exc), "provider")


@dataclass(frozen=True)
class Model:
    provider: str
    model_id: str
    api_model_id: str
    inputs: tuple[int, int, int]    # Quick, Deep, prediction
    outputs: tuple[int, int, int]
    effort: str | None = None
    tasks: tuple[str, ...] = (
        "quick", "deep", "predict", "regenerate", "refine", "more_complete", "switch_model", "memory_distill",
        "continuation",
    )

    @property
    def identity(self):
        return f"{self.provider}:{self.model_id}"


MODELS = {model.identity: model for model in (
    Model("opencode", "gpt-6-luna", "gpt-6-luna", (16384, 24576, 12288), (900, 1600, 600)),
    Model("opencode", "deepseek-v4.1-flash", "deepseek-v4.1-flash", (16384, 24576, 12288), (1200, 2000, 750)),
    Model("opencode", "glm-5.3-flash", "glm-5.3-flash", (16384, 24576, 12288), (900, 1600, 600)),
    Model("gemini", "gemini-3.1-flash-lite", "gemini-3.1-flash-lite", (20000, 30000, 12288), (2500, 3200, 2500), "minimal"),
    Model("gemini", "gemini-3.5-flash-lite", "gemini-3.5-flash-lite", (20000, 30000, 12288), (2500, 3200, 2500)),
    Model("gemini", "gemini-3.8-flash", "gemini-3.8-flash", (20000, 30000, 12288), (2500, 3600, 2500), "none"),
    # Direct providers use independent Credential Manager targets. Keep the
    # application's conservative local budgets independent of context limits.
    Model("openai", "gpt-5.4-mini", "gpt-5.4-mini", (20000, 30000, 12288), (2500, 3600, 1200)),
    Model("openai", "gpt-5.4", "gpt-5.4", (20000, 30000, 12288), (2500, 3600, 1200)),
    Model("anthropic", "claude-haiku-5-5", "claude-haiku-5-5", (20000, 30000, 12288), (2500, 3600, 1200)),
    Model("anthropic", "claude-sonnet-5-5", "claude-sonnet-5-5", (20000, 30000, 12288), (2500, 3600, 1200)),
)}
LEGACY_IDS = {model.model_id: model.identity for model in MODELS.values()}


def validate_key(value):
    if not isinstance(value, str) or not value:
        raise ModelError("missing_credential")
    if any(not 33 <= ord(char) <= 126 for char in value):
        raise ModelError("invalid_credential")
    return value


def configured_id(value):
    """Only exact known legacy configuration entries may be migrated."""
    return LEGACY_IDS.get(value, value)


def admitted(identity, task):
    model = MODELS.get(identity) if type(identity) is str else None
    if model is None or type(task) is not str or task not in model.tasks:
        raise ModelError("model_not_admitted")
    return model


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


@dataclass(frozen=True)
class Result:
    text: str
    usage: Usage
    estimated_input_tokens: int
    first_token_sec: float | None
    total_sec: float
    attempts: int


@dataclass(frozen=True)
class Packet:
    text: str = ""
    finish: str | None = None
    terminal: bool = False
    usage: dict = field(default_factory=dict)


def usage_values(raw, names):
    if not isinstance(raw, dict):
        return {}
    return {name: raw[key] for name, key in names.items()
            if type(raw.get(key)) is int and raw[key] >= 0}


class ChatCompletions:
    """The common wire envelope. Providers own their URL, headers and extensions."""

    def generation(self, model, system, user, output, temperature, stream, key, session, *, response_format=None):
        body = {
            "model": model.api_model_id,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "stream": stream,
        }
        body.update(self.parameters(model, output, temperature, stream))
        if response_format is not None:
            body["response_format"] = response_format
        return request.Request(self.endpoint, json.dumps(body).encode("utf-8"),
                               {"Content-Type": "application/json",
                                "Accept": "text/event-stream" if stream else "application/json",
                                **self.headers(key, session)}, method="POST")

    def headers(self, key, session):
        return {"Authorization": "Bearer " + key}

    def parameters(self, model, output, temperature, stream):
        return {"max_tokens": output, "temperature": temperature}

    def packet(self, event, data, stream):
        if data == "[DONE]" and event != "error":
            return Packet(terminal=True)
        body = _packet_json(event, data)
        if not isinstance(body, dict):
            raise ModelError("invalid_response")
        if body.get("error") or body.get("type") == "error":
            raise _provider_error(body)
        usage = usage_values(body.get("usage"), {
            "input_tokens": "prompt_tokens", "output_tokens": "completion_tokens",
            "total_tokens": "total_tokens",
        })
        choices = body.get("choices") or []
        if not choices:
            return Packet(usage=usage)
        choice = choices[0]
        content = (choice.get("delta" if stream else "message") or {}).get("content")
        return Packet(content if isinstance(content, str) else "",
                      choice.get("finish_reason"), not stream, usage)

    def connection(self, key, session):
        if self.models_endpoint is None:
            return None
        return request.Request(self.models_endpoint, headers=self.headers(key, session), method="GET")


class OpenCode(ChatCompletions):
    endpoint = "https://opencode.ai/inference/go/openai/v1/chat/completions"
    models_endpoint = None

    # Identify the application as itself. Presenting a browser user agent and a spoofed
    # Origin to look like a different client is not allowed, and it made every failure
    # ambiguous: an unfamiliar client is indistinguishable from a blocked one.
    application = "prompt-optimizer/2.3f"

    def headers(self, key, session):
        return {**super().headers(key, session),
                "User-Agent": self.application,
                "x-opencode-session": session}


class Gemini(ChatCompletions):
    endpoint = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    models_endpoint = "https://generativelanguage.googleapis.com/v1beta/openai/models"

    def parameters(self, model, output, temperature, stream):
        params = super().parameters(model, output, temperature, stream)
        if model.effort:
            params["reasoning_effort"] = model.effort
        return params


class OpenAI(ChatCompletions):
    endpoint = "https://api.openai.com/v1/chat/completions"
    models_endpoint = "https://api.openai.com/v1/models"

    def parameters(self, model, output, temperature, stream):
        params = {"max_completion_tokens": output, "store": False}
        if stream:
            params["stream_options"] = {"include_usage": True}
        return params


class DeepSeek(ChatCompletions):
    endpoint = "https://api.deepseek.com/chat/completions"
    models_endpoint = "https://api.deepseek.com/models"

    def parameters(self, model, output, temperature, stream):
        params = super().parameters(model, output, temperature, stream)
        if stream:
            params["stream_options"] = {"include_usage": True}
        return params


class Anthropic:
    endpoint = "https://api.anthropic.com/v1/messages"
    models_endpoint = "https://api.anthropic.com/v1/models"

    def headers(self, key, session):
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}

    def generation(self, model, system, user, output, temperature, stream, key, session):
        body = {"model": model.api_model_id, "system": system, "stream": stream,
                "messages": [{"role": "user", "content": user}], "max_tokens": output}
        return request.Request(self.endpoint, json.dumps(body).encode("utf-8"),
                               {"Content-Type": "application/json", **self.headers(key, session)},
                               method="POST")

    def connection(self, key, session):
        return request.Request(self.models_endpoint, headers=self.headers(key, session), method="GET")

    def packet(self, event, data, stream):
        body = _packet_json(event, data)
        if not isinstance(body, dict):
            raise ModelError("invalid_response")
        kind = body.get("type")
        if kind == "error" or body.get("error"):
            raise _provider_error(body)
        names = {"input_tokens": "input_tokens", "output_tokens": "output_tokens"}
        if not stream:
            text = "".join(block["text"] for block in body.get("content", [])
                           if block.get("type") == "text")
            return Packet(text, body.get("stop_reason"), True,
                          usage_values(body.get("usage"), names))
        if kind == "message_start":
            return Packet(usage=usage_values(body["message"].get("usage"), names))
        if kind == "content_block_start":
            block = body.get("content_block") or {}
            return Packet(text=(block.get("text") or "") if block.get("type") == "text" else "")
        if kind == "content_block_delta":
            delta = body.get("delta") or {}
            return Packet(text=(delta.get("text") or "") if delta.get("type") == "text_delta" else "")
        if kind == "message_delta":
            return Packet(finish=(body.get("delta") or {}).get("stop_reason"),
                          usage=usage_values(body.get("usage"), names))
        return Packet(terminal=kind == "message_stop")


ADAPTERS = {"opencode": OpenCode(), "gemini": Gemini(), "openai": OpenAI(),
            "anthropic": Anthropic(), "deepseek": DeepSeek()}


def _packet_json(event, data):
    try:
        body = json.loads(data)
    except (ValueError, RecursionError):
        if event == "error":
            raise ModelError("provider_error") from None
        raise
    if event == "error":
        raise _provider_error(body)
    return body


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _TrackedHTTPSConnection(HTTPSConnection):
    def __init__(self, *args, phase, **kwargs):
        super().__init__(*args, **kwargs)
        self._phase = phase

    def connect(self):
        self._phase("connect")
        try:
            super().connect()
        except socket.gaierror:
            self._phase("dns")
            raise
        except ssl.SSLError:
            self._phase("tls")
            raise
        self._phase("request")

    def request(self, *args, **kwargs):
        self._phase("request")
        return super().request(*args, **kwargs)

    def getresponse(self):
        self._phase("headers")
        response = super().getresponse()
        self._phase("headers_received")
        return response


class _TrackedHTTPSHandler(request.HTTPSHandler):
    def __init__(self, phase):
        super().__init__()
        self._phase = phase

    def https_open(self, req):
        def connection(*args, **kwargs):
            return _TrackedHTTPSConnection(*args, phase=self._phase, **kwargs)

        return self.do_open(connection, req, context=self._context)


def open_trusted(req, *, timeout, phase=None):
    # Keep urllib's default proxy discovery, HTTPS verification and request handling.
    handlers = [NoRedirect()]
    if phase is not None:
        handlers.append(_TrackedHTTPSHandler(phase))
    return request.build_opener(*handlers).open(req, timeout=timeout)


class Operation:
    """Thread-safe attempt and elapsed-time limits shared by every slot in an operation."""

    def __init__(self, timeout=45, max_attempts=1):
        self.timeout = max(1, min(timeout, 90))
        self.deadline = time.monotonic() + self.timeout * 2
        self.max_attempts = max(1, min(max_attempts, 12))
        self.logical_requests = 0
        self.attempts = 0
        self._lock = threading.Lock()

    def remaining(self):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ModelError("timeout")
        return remaining

    def logical(self):
        with self._lock:
            self.logical_requests += 1

    def attempt(self):
        with self._lock:
            left = self.remaining()
            if self.attempts >= self.max_attempts:
                raise ModelError("attempt_budget")
            self.attempts += 1
        return min(left, self.timeout)


def sse_events(response, check):
    event, lines = "", []
    for raw in response:
        check()
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if lines:
                yield event, "\n".join(lines)
            event, lines = "", []
        elif line.startswith("event:"):
            event = line[6:].lstrip(" ")
        elif line.startswith("data:"):
            lines.append(line[5:].lstrip(" "))
    if lines:
        yield event, "\n".join(lines)


_LOCAL_OPENCODE_REWRITE_OUTPUT_LIMIT = 8192
_HTTP_ERROR_BYTES = 8192
_FINISH_REASONS = frozenset("""
    stop end_turn stop_sequence length max_tokens content_filter tool_calls function_call tool_use refusal pause_turn
""".split())
_TRANSPORT_TYPES = (
    error.HTTPError, error.URLError, socket.gaierror, ssl.SSLCertVerificationError, ssl.SSLError,
    RemoteDisconnected, IncompleteRead, HTTPException, ConnectionRefusedError, ConnectionResetError,
    ConnectionAbortedError, BrokenPipeError, json.JSONDecodeError, UnicodeDecodeError, RecursionError,
) + _FAILURE_TYPES


@dataclass
class _GenerationAttempt:
    correlation: str
    number: int
    started: float = field(default_factory=time.monotonic)
    stage: str = "validation"
    model: Model | None = None
    task: str | None = None
    depth: str | None = None
    input_size: int | None = None
    input_limit: int | None = None
    estimate: int | None = None
    output_limit: int | None = None
    output: int | None = None
    operation_attempt_limit: int | None = None
    timeout: float | None = None
    wire_started: bool = False
    status: int | None = None
    headers_sec: float | None = None
    first_sec: float | None = None
    finish: str | None = None
    usage: dict = field(default_factory=dict)

    def phase(self, stage):
        if stage == "headers_received":
            self.headers_sec = time.monotonic() - self.started
        else:
            self.stage = stage

    @property
    def identity(self):
        return f"{self.correlation}-{self.number}"

    def diagnostic(self, failure, cause, will_retry):
        kind = "none" if cause is None else next(
            (known.__name__ for known in _TRANSPORT_TYPES if type(cause) is known), "Exception")
        fields = {
            "attempt_id": self.identity, "stage": self.stage, "attempt": self.number,
            "retry": "yes" if self.number > 1 else "no", "will_retry": "yes" if will_retry else "no",
            "wire_started": "yes" if self.wire_started else "no",
            "type": kind, "code": model_failure_code(failure) if failure is not None else "ok",
            "model": self.model.identity if self.model else None, "task": self.task, "depth": self.depth,
            "elapsed_ms": round((time.monotonic() - self.started) * 1000),
            "headers_ms": round(self.headers_sec * 1000) if self.headers_sec is not None else None,
            "first_token_ms": round(self.first_sec * 1000) if self.first_sec is not None else None,
            "attempt_timeout_ms": round(self.timeout * 1000) if self.timeout is not None else None,
            "local_operation_attempt_limit": self.operation_attempt_limit,
            "input_bytes_with_overhead": self.input_size, "local_input_byte_limit": self.input_limit,
            "estimated_input_tokens": self.estimate, "local_output_token_limit": self.output_limit,
            "request_output_tokens": self.output,
            "http_status": self.status if self.status is not None else (failure.status if failure else None),
            "upstream": failure.upstream if failure else None,
            "finish": (self.finish if type(self.finish) is str and self.finish in _FINISH_REASONS else "unknown")
            if self.finish is not None else None,
        }
        for name in ("input_tokens", "output_tokens", "total_tokens"):
            value = self.usage.get(name)
            if type(value) is int and 0 <= value <= 1_000_000_000:
                fields[name] = value
        return "generation_attempt " + " ".join(f"{key}={value}" for key, value in fields.items() if value is not None)


def _estimated_tokens(text, encoded_size):
    # A rough UTF-8 estimate for budget sizing and diagnostics, never provider usage.
    if text.isascii():
        return (encoded_size + 3) // 4
    return (encoded_size + 2) // 3


def _budget(trace, model, task, depth, system, user, options, explicit):
    user_bytes = len(user.encode("utf-8"))
    system_bytes = len(system.encode("utf-8"))
    overhead = 128
    if options:
        overhead += len(json.dumps(options, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    index = 2 if task == "predict" else int(depth == "deep" or task in ("deep", "more_complete"))
    user_estimate = _estimated_tokens(user, user_bytes)
    trace.input_size = system_bytes + user_bytes + overhead
    trace.input_limit = model.inputs[index]
    trace.estimate = _estimated_tokens(system, system_bytes) + user_estimate + (overhead + 3) // 4
    base_output = model.outputs[index]
    adaptive = explicit is None and model.provider == "opencode" and task not in ("predict", "continuation", "memory_distill")
    trace.output_limit = _LOCAL_OPENCODE_REWRITE_OUTPUT_LIMIT if adaptive else base_output
    if trace.input_size > trace.input_limit:
        raise ModelError("input_budget")
    if explicit is not None and (type(explicit) is not int or not 0 < explicit <= base_output):
        raise ModelError("output_budget")
    if adaptive:
        # Leave room for preserving dense source material and adding implied detail.
        trace.output = min(trace.output_limit, max(base_output, (user_estimate * 3 + 1) // 2 + 256))
    elif explicit is not None and (model.provider != "gemini" or task in ("memory_distill", "continuation")):
        trace.output = explicit
    else:
        trace.output = base_output


def _http_error(exc):
    status = safe_http_status(exc.code)
    upstream = None
    try:
        if status is not None and status >= 400:
            data = exc.read(_HTTP_ERROR_BYTES + 1)
            if len(data) <= _HTTP_ERROR_BYTES:
                upstream = _upstream_failure(json.loads(data))
    except (AttributeError, TypeError, ValueError, RecursionError, OSError, HTTPException):
        pass  # The known HTTP status still applies to unreadable or non-JSON bodies.
    finally:
        try:
            exc.close()
        except OSError:
            pass
    return ModelError(upstream or _http_failure_code(status), status=status, upstream=upstream)


def _transport_error(exc, stage):
    """Return the safe error, actual exception and most precise failure phase we know."""
    if isinstance(exc, error.HTTPError):
        return _http_error(exc), exc, "headers"
    if isinstance(exc, error.URLError) and isinstance(exc.reason, BaseException):
        exc = exc.reason
    opening = stage in ("open_request", "connect", "dns", "tls")
    if isinstance(exc, socket.gaierror) and opening:
        return ModelError("connection_failed", retryable=exc.errno == socket.EAI_AGAIN), exc, "dns"
    if isinstance(exc, ssl.SSLError):
        if opening:
            return ModelError("connection_failed"), exc, "tls"
        return ModelError("connection_interrupted"), exc, stage
    if isinstance(exc, TimeoutError):
        return ModelError("timeout", retryable=stage == "connect"), exc, stage
    if isinstance(exc, ConnectionRefusedError) and stage in ("connect", "open_request"):
        return ModelError("connection_failed", retryable=True), exc, "connect"
    if isinstance(exc, RemoteDisconnected) and stage == "open_request":
        return ModelError("connection_interrupted"), exc, "headers"
    if isinstance(exc, (IncompleteRead, RemoteDisconnected, ConnectionError)):
        code = "connection_failed" if stage in ("connect", "tls") else "connection_interrupted"
        return ModelError(code), exc, stage
    if isinstance(exc, OSError):
        if exc.errno in (errno.ENETUNREACH, errno.EHOSTUNREACH, errno.ENETDOWN, errno.EADDRNOTAVAIL):
            return ModelError("connection_failed"), exc, stage
        return ModelError("transport_error"), exc, stage
    if type(exc) is RuntimeError:
        return ModelError("rewrite_error"), exc, stage
    if isinstance(exc, (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, HTTPException)):
        return ModelError("invalid_response"), exc, stage
    return ModelError("unknown_model_error"), exc, stage


class Client:
    def __init__(self, credential, *, open_request=open_trusted, session="prompt-optimizer", retry=True,
                 diagnostics=None):
        self.retry = retry
        self.credential = credential
        self.open_request = open_request
        self.session = session
        self.diagnostics = diagnostics

    def connection(self, provider, *, pending=None, timeout=15):
        adapter = ADAPTERS.get(provider)
        if adapter is None:
            raise ModelError("unknown_provider")
        if adapter.models_endpoint is None:
            return "not_run"
        key = validate_key(pending.strip() if isinstance(pending, str) else (
            self.credential(provider) if pending is None else pending
        ))
        req = adapter.connection(key, self.session if self.session is not None else "prompt-optimizer")
        try:
            with self.open_request(req, timeout=min(max(timeout, 1), 30)) as response:
                body = json.load(response)
                if not isinstance(body, dict):
                    raise ModelError("invalid_response")
                if body.get("error"):
                    raise _provider_error(body)
                if not isinstance(body.get("data", body.get("models")), list):
                    raise ModelError("invalid_response")
        except (ValueError, OSError, HTTPException) as exc:
            failure, _, _ = _transport_error(exc, "open_request")
            raise failure from None
        return "ok"

    def verify_generation(self, identity):
        """Run one explicitly confirmed, fixed-input check on a provider without a metadata endpoint."""
        model = admitted(identity, "quick")
        if ADAPTERS[model.provider].models_endpoint is not None:
            raise ModelError("model_not_admitted")
        self.generate(identity, "quick", "Keep the response short.", "Reply with OK.",
                      stream=False, operation=Operation(timeout=15), output_limit=64)

    def generate(self, identity, task, system, user, *, depth="quick", stream=True,
                 on_delta=None, operation=None, cancelled=None, output_limit=None, temperature=0.45,
                 response_format=None, request_id=None, route_session=None):
        correlation = request_id if type(request_id) is str and _REQUEST_ID.fullmatch(request_id) else uuid4().hex
        prepared = _GenerationAttempt(correlation, 0)
        options = {}
        op = operation if operation is not None else Operation(max_attempts=2)
        attempt_deadline = None

        def check():
            if cancelled and cancelled():
                raise ModelError("cancelled")
            op.remaining()
            if attempt_deadline is not None and time.monotonic() >= attempt_deadline:
                raise ModelError("timeout")

        try:
            model = prepared.model = admitted(identity, task)
            prepared.task = task
            if type(depth) is not str or depth not in ("quick", "deep"):
                raise ModelError("unknown_depth")
            prepared.depth = depth
            if response_format is not None:
                if model.provider != "gemini" or task != "memory_distill" or stream:
                    raise ModelError("invalid_response")
                options["response_format"] = response_format
            prepared.operation_attempt_limit = op.max_attempts
            op.logical()
            _budget(prepared, model, task, depth, system, user, options, output_limit)
            adapter = ADAPTERS[model.provider]
            check()
            prepared.phase("credential")
            key = validate_key(self.credential(model.provider))
            prepared.phase("request_build")
            session = self.session if self.session is not None else (route_session or "prompt-optimizer")
            req = adapter.generation(model, system, user, prepared.output, temperature, stream,
                                     key, session, **options)
        except Exception as exc:
            failure, cause = self._failure(prepared, exc)
            self._report(prepared, failure, cause)
            raise failure from None

        for number in (1, 2):
            trace = replace(prepared, number=number, started=time.monotonic(), stage="attempt_gate", usage={})
            try:
                attempt_deadline = None
                check()
                trace.timeout = op.attempt()
                attempt_deadline = time.monotonic() + trace.timeout
                check()
                trace.phase("open_request")
                trace.wire_started = True
                if self.open_request is open_trusted:
                    opened = open_trusted(req, timeout=trace.timeout, phase=trace.phase)
                else:
                    opened = self.open_request(req, timeout=trace.timeout)
                with opened as response:
                    if trace.headers_sec is None:
                        trace.phase("headers_received")
                    trace.status = safe_http_status(getattr(response, "status", None))
                    text = self._read_generation(response, adapter, trace, stream, check, on_delta)
                check()
            except Exception as exc:
                failure, cause = self._failure(trace, exc)
                will_retry = (self.retry and number == 1 and failure.retryable and trace.first_sec is None
                              and trace.stage in ("dns", "connect") and op.attempts < op.max_attempts)
                self._report(trace, failure, cause, will_retry)
                if not will_retry:
                    raise failure from None
            else:
                trace.phase("complete")
                first = None if trace.first_sec is None else trace.started - prepared.started + trace.first_sec
                result = Result(text, Usage(**trace.usage), prepared.estimate, first,
                                time.monotonic() - prepared.started, number)
                self._report(trace)
                return result
        raise AssertionError("attempt loop must return or raise")

    @staticmethod
    def _read_generation(response, adapter, trace, stream, check, on_delta):
        parts = []
        terminal = False
        trace.phase("first_token" if stream else "response_body")
        check()
        if stream:
            events = sse_events(response, check)
        else:
            data = response.read(65537) if trace.task == "memory_distill" else response.read()
            if trace.task == "memory_distill" and len(data) > 65536:
                raise ModelError("distill_response_limit")
            trace.phase("parse")
            events = [("", data.decode("utf-8"))]
        for event, data in events:
            check()
            trace.phase("parse")
            packet = adapter.packet(event, data, stream)
            trace.usage.update(packet.usage)
            if packet.finish is not None:
                trace.finish = packet.finish
            if packet.text:
                parts.append(packet.text)
                if stream and trace.first_sec is None:
                    trace.first_sec = time.monotonic() - trace.started
                if stream and on_delta:
                    trace.phase("output_callback")
                    on_delta(packet.text)
            if packet.terminal:
                terminal = True
                break
            if stream:
                trace.phase("stream" if trace.first_sec is not None else "first_token")
        if trace.finish in ("length", "max_tokens"):
            raise ModelError("truncated")
        if not terminal or trace.finish not in ("stop", "end_turn", "stop_sequence"):
            raise ModelError("incomplete_stream" if stream else "incomplete_response")
        text = "".join(parts).strip()
        if not text:
            raise ModelError("empty_response")
        return text

    @staticmethod
    def _failure(trace, exc):
        if isinstance(exc, ModelError):
            failure, cause = exc, exc
        else:
            failure, cause, trace.stage = _transport_error(exc, trace.stage)
        failure.attempt_id = trace.identity
        return failure, cause

    def _report(self, trace, failure=None, cause=None, will_retry=False):
        if self.diagnostics is not None:
            try:
                self.diagnostics(trace.diagnostic(failure, cause, will_retry))
            except Exception:
                pass  # Diagnostic output must not alter any generation outcome.
