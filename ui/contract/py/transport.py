"""Validated JSON-RPC 2.0/NDJSON and the transport interfaces used by M3."""

from collections.abc import Callable, Mapping
from copy import deepcopy
import json
from pathlib import Path
from typing import Any, Literal, Protocol, cast

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from .models import Message

_DIR = Path(__file__).resolve().parents[1]
_SCHEMAS = {name: json.loads((_DIR / f"{name}.schema.json").read_text(encoding="utf-8"))
            for name in ("bridge", "intents", "views")}
_REGISTRY = Registry().with_resources((schema["$id"], Resource.from_contents(schema))
                                      for schema in _SCHEMAS.values())
_VALIDATOR = Draft202012Validator(_SCHEMAS["bridge"], registry=_REGISTRY)
CONTRACT_VERSIONS = _SCHEMAS["bridge"]["$defs"]["Message"]["oneOf"][0]["properties"]["contract_version"]["enum"]
CONTRACT_VERSION = CONTRACT_VERSIONS[0]
COMMANDS = frozenset({"surface.show", "surface.update", "surface.hide", "surface.activate", "theme.set", "locale.set"})
EVENTS = frozenset({"intent", "surface.closed", "surface.focus_changed", "display.changed", "shell.ready"})
MAX_FRAME = 4 * 1024 * 1024
Direction = Literal["to_shell", "from_shell"]


class ContractError(ValueError):
    """A bridge failure whose public text contains no message contents."""


def validate_view(surface: str, model: object) -> None:
    schema = _SCHEMAS["views"]
    name = surface[:1].upper() + surface[1:]
    if name not in schema["$defs"] or surface not in schema["properties"]:
        raise ContractError("Unknown surface")
    validator = Draft202012Validator({"$ref": f'{schema["$id"]}#/$defs/{name}'}, registry=_REGISTRY)
    if not validator.is_valid(model):
        raise ContractError("Invalid view model")


def validate(message: object, direction: Direction | None = None) -> Message:
    if not isinstance(message, dict) or message.get("contract_version") not in CONTRACT_VERSIONS:
        raise ContractError("Unsupported bridge contract version")
    if not _VALIDATOR.is_valid(message):
        raise ContractError("Invalid bridge message")
    method = message.get("method")
    if method and ((direction == "to_shell" and method not in COMMANDS)
                   or (direction == "from_shell" and method not in EVENTS)):
        raise ContractError("Unexpected bridge message direction")
    return cast(Message, message)


def notification(method: str, params: Mapping[str, Any], direction: Direction) -> Message:
    return validate({"jsonrpc": "2.0", "contract_version": CONTRACT_VERSION,
                     "method": method, "params": dict(params)}, direction)


def encode(message: Message, direction: Direction | None = None) -> bytes:
    validated = validate(message, direction)
    try:
        frame = (json.dumps(validated, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ContractError("Invalid bridge frame") from None
    if len(frame) > MAX_FRAME:
        raise ContractError("Bridge frame too large")
    return frame


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ContractError("Duplicate bridge field")
    return result


def _nonfinite(_value):
    raise ContractError("Non-finite number in bridge frame")


class NDJSONCodec:
    """Incrementally decode bounded UTF-8 lines. A malformed stream must be discarded."""

    def __init__(self, direction: Direction | None = None):
        self.direction = direction
        self._buffer = bytearray()
        self._failed = False

    def feed(self, chunk: bytes) -> list[Message]:
        if self._failed:
            raise ContractError("Bridge stream has failed")
        output = []
        try:
            for index, part in enumerate(chunk.split(b"\n")):
                if index:
                    message = json.loads(self._buffer.decode("utf-8"), object_pairs_hook=_object,
                                         parse_constant=_nonfinite)
                    output.append(validate(message, self.direction))
                    self._buffer.clear()
                if len(self._buffer) + len(part) >= MAX_FRAME:
                    raise ContractError("Bridge frame too large")
                self._buffer.extend(part)
        except (ValueError, UnicodeError, RecursionError):
            self._failed = True
            self._buffer.clear()
            raise ContractError("Invalid bridge frame") from None
        return output

    def finish(self) -> None:
        if self._buffer or self._failed:
            raise ContractError("Incomplete bridge stream")


class ShellTransport(Protocol):
    """TODO(M1): implement the native transport, process lifecycle and handshake."""

    def send(self, message: Message) -> None: ...
    def on_message(self, callback: Callable[[Message], None]) -> None: ...
    def close(self) -> None: ...


class FakeShell:
    """Offline transport double. Both ends round-trip through the real codec."""

    def __init__(self):
        self.messages: list[Message] = []
        self._surfaces: dict[str, tuple[str, dict]] = {}
        self._receive: Callable[[Message], None] | None = None
        self.closed = False

    def send(self, message: Message) -> None:
        if self.closed:
            raise ConnectionError("Shell closed")
        decoded = NDJSONCodec("to_shell").feed(encode(message, "to_shell"))[0]
        method, params = decoded.get("method"), decoded.get("params", {})
        if method == "surface.show":
            if params["id"] in self._surfaces:
                raise ContractError("Duplicate surface ID")
            if "replaces" in params:
                self._surfaces.pop(params["replaces"], None)
            self._surfaces[params["id"]] = params["type"], deepcopy(params["view_model"])
        elif method == "surface.update":
            current = self._surfaces.get(params["id"])
            if current is None:
                raise ContractError("Unknown surface ID")
            surface, model = current
            candidate = {**model, **params["patch"]}
            validate_view(surface, candidate)
            self._surfaces[params["id"]] = surface, candidate
        elif method == "surface.hide":
            self._surfaces.pop(params["id"], None)
        self.messages.append(decoded)

    def on_message(self, callback: Callable[[Message], None]) -> None:
        self._receive = callback

    def emit(self, method: str, **params) -> None:
        if self.closed or self._receive is None:
            raise ConnectionError("Shell closed")
        message = notification(method, params, "from_shell")
        self._receive(NDJSONCodec("from_shell").feed(encode(message, "from_shell"))[0])

    def close(self) -> None:
        self.closed = True
        self._receive = None
        self.messages.clear()
        self._surfaces.clear()

    def model(self, surface: str) -> dict | None:
        return next((deepcopy(model) for kind, model in self._surfaces.values() if kind == surface), None)
