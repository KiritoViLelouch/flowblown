"""Provider protocols and the single outbound generation policy."""
from dataclasses import dataclass, field
from http.client import HTTPException
import json
import threading
import time
from urllib import error, request


MODEL_ERROR_CODES = frozenset("""
    attempt_budget authentication cancelled connection_failed continuation_perspective distill_response_limit empty_edit
    empty_feedback empty_response inactive_candidate incomplete_response incomplete_stream
    initial_already_started input_budget invalid_credential invalid_response legacy_endpoint_unverified
    managed_credential_missing managed_credential_present missing_credential model_not_admitted
    no_complete_version not_found output_budget preferences_changed provider_confirmation_required
    provider_error provider_http provider_service rate_limit request_parameters rewrite_error secure_storage_read_failed
    secure_storage_unavailable secure_storage_write_failed settings_write_failed stale_iteration
    timeout transport_error truncated unknown_depth unknown_provider unknown_model_error
""".split())


def safe_http_status(value):
    return value if type(value) is int and 100 <= value <= 599 else None


def safe_model_error(value):
    return value if type(value) is str and value in MODEL_ERROR_CODES else "unknown_model_error"


class ModelError(RuntimeError):
    def __init__(self, code, *, retryable=False, status=None):
        self.code, self.retryable, self.status = safe_model_error(code), retryable, safe_http_status(status)
        super().__init__(f"{self.code} (HTTP {self.status})" if self.status else self.code)


def _http_failure_code(status):
    if status in (400, 422):
        return "request_parameters"
    if status is not None and 500 <= status <= 599 and status != 504:
        return "provider_service"
    return {401: "authentication", 403: "authentication", 404: "not_found",
            408: "timeout", 429: "rate_limit", 504: "timeout"}.get(status, "provider_http")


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
    model = MODELS.get(identity)
    if model is None or task not in model.tasks:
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
        if data == "[DONE]":
            return Packet(terminal=True)
        body = json.loads(data)
        if not isinstance(body, dict):
            raise ModelError("invalid_response")
        if body.get("error"):
            raise ModelError("provider_error")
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
        body = json.loads(data)
        kind = body.get("type")
        names = {"input_tokens": "input_tokens", "output_tokens": "output_tokens"}
        if kind == "error" or event == "error":
            raise ModelError("provider_error")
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


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_trusted(req, *, timeout):
    return request.build_opener(NoRedirect()).open(req, timeout=timeout)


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


class Client:
    def __init__(self, credential, *, open_request=open_trusted, session="prompt-optimizer", retry=True):
        self.retry = retry
        self.credential = credential
        self.open_request = open_request
        self.session = session

    def connection(self, provider, *, pending=None, timeout=15):
        adapter = ADAPTERS.get(provider)
        if adapter is None:
            raise ModelError("unknown_provider")
        if adapter.models_endpoint is None:
            return "not_run"
        key = validate_key(pending.strip() if isinstance(pending, str) else (
            self.credential(provider) if pending is None else pending
        ))
        req = adapter.connection(key, self.session)
        try:
            with self.open_request(req, timeout=min(max(timeout, 1), 30)) as response:
                body = json.load(response)
                if not isinstance(body, dict):
                    raise ModelError("invalid_response")
                if body.get("error"):
                    raise ModelError("provider_error")
                if not isinstance(body.get("data", body.get("models")), list):
                    raise ModelError("invalid_response")
        except (ValueError, OSError, HTTPException) as exc:
            raise self._error(exc) from None
        return "ok"

    def verify_generation(self, identity):
        """Run one explicitly confirmed, fixed-input check on a provider without a metadata endpoint."""
        model = admitted(identity, "quick")
        if ADAPTERS[model.provider].models_endpoint is not None:
            raise ModelError("model_not_admitted")
        self.generate(identity, "quick", "Keep the response short.", "Reply with OK.",
                      stream=False, operation=Operation(timeout=15), output_limit=64)

    @staticmethod
    def _error(exc):
        if isinstance(exc, error.HTTPError):
            status = safe_http_status(exc.code)
            exc.close()
            return ModelError(_http_failure_code(status),
                              retryable=status in (502, 503, 504), status=status)
        if isinstance(exc, error.URLError):
            exc = exc.reason
        if isinstance(exc, TimeoutError):
            return ModelError("timeout", retryable=True)
        if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, ConnectionRefusedError)):
            return ModelError("connection_failed", retryable=True)
        return ModelError("invalid_response" if isinstance(
            exc, (ValueError, KeyError, TypeError, AttributeError, IndexError, HTTPException)) else "transport_error")

    def generate(self, identity, task, system, user, *, depth="quick", stream=True,
                 on_delta=None, operation=None, cancelled=None, output_limit=None, temperature=0.45,
                 response_format=None):
        model = admitted(identity, task)
        if depth not in ("quick", "deep"):
            raise ModelError("unknown_depth")
        options = {}
        if response_format is not None:
            if model.provider != "gemini" or task != "memory_distill" or stream:
                raise ModelError("invalid_response")
            options["response_format"] = response_format
        op = operation if operation is not None else Operation(max_attempts=2)
        op.logical()
        # UTF-8 bytes plus envelope headroom provide a conservative local input bound.
        # The separate estimate is for display only and is never recorded as API usage.
        size = len(system.encode("utf-8")) + len(user.encode("utf-8")) + 128
        if options:
            size += len(json.dumps(options, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        budget_index = 2 if task == "predict" else int(depth == "deep" or task in ("deep", "more_complete"))
        if size > model.inputs[budget_index]:
            raise ModelError("input_budget")
        estimated = (size + 3) // 4
        output = model.outputs[budget_index]
        if output_limit is not None and not 0 < output_limit <= output:
            raise ModelError("output_budget")
        if output_limit is not None and (model.provider != "gemini" or task in ("memory_distill", "continuation")):
            output = output_limit
        adapter = ADAPTERS[model.provider]
        started = time.monotonic()
        first = None
        attempt_deadline = None

        def check():
            if cancelled and cancelled():
                raise ModelError("cancelled")
            op.remaining()
            if attempt_deadline is not None and time.monotonic() >= attempt_deadline:
                raise ModelError("timeout", retryable=True)

        check()
        key = validate_key(self.credential(model.provider))
        req = adapter.generation(model, system, user, output, temperature, stream, key, self.session, **options)
        for attempt in (1, 2):
            parts, usage, finish = [], {}, None
            terminal = False
            try:
                attempt_deadline = None
                check()
                timeout = op.attempt()
                attempt_deadline = time.monotonic() + timeout
                with self.open_request(req, timeout=timeout) as response:
                    if stream:
                        events = sse_events(response, check)
                    else:
                        data = response.read(65537) if task == "memory_distill" else response.read()
                        if task == "memory_distill" and len(data) > 65536:
                            raise ModelError("distill_response_limit")
                        events = [("", data.decode("utf-8"))]
                    for event, data in events:
                        check()
                        packet = adapter.packet(event, data, stream)
                        usage.update(packet.usage)
                        if packet.finish is not None:
                            finish = packet.finish
                        if packet.text:
                            parts.append(packet.text)
                            if stream and first is None:
                                first = time.monotonic() - started
                            if stream and on_delta:
                                on_delta(packet.text)
                        if packet.terminal:
                            terminal = True
                            break
                check()
                if finish in ("length", "max_tokens"):
                    raise ModelError("truncated")
                if not terminal or finish not in ("stop", "end_turn", "stop_sequence"):
                    raise ModelError("incomplete_stream" if stream else "incomplete_response")
                text = "".join(parts).strip()
                if not text:
                    raise ModelError("empty_response")
                return Result(text, Usage(**usage), estimated, first,
                              time.monotonic() - started, attempt)
            except (ValueError, OSError, KeyError, TypeError, AttributeError, IndexError, HTTPException) as exc:
                failure = self._error(exc)
            except ModelError as exc:
                failure = exc
            if not self.retry or attempt == 2 or parts or not failure.retryable or op.attempts >= op.max_attempts:
                raise failure from None
        raise AssertionError("attempt loop must return or raise")
