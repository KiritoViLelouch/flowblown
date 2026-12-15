"""Provider-scoped credentials. Runtime state contains only references to Windows entries."""
import ctypes
from ctypes import wintypes
from hashlib import sha256
import os
from pathlib import Path
import sys
from threading import RLock

from model_client import ADAPTERS, ModelError, validate_key


class _Credential(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


class WindowsCredentials:
    """Windows Credential Manager, with independent entries for each local profile and provider."""

    def __init__(self, config_path):
        path = os.path.normcase(os.path.realpath(config_path))
        self.prefix = "PromptOptimizer/v2.1/" + sha256(os.fsencode(path)).hexdigest()

    def _api(self):
        if sys.platform != "win32":
            raise ModelError("secure_storage_unavailable")
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(_Credential))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredWriteW.argtypes = [ctypes.POINTER(_Credential), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        return api

    def read(self, provider):
        api = self._api()
        pointer = ctypes.POINTER(_Credential)()
        if not api.CredReadW(f"{self.prefix}/{provider}", 1, 0, ctypes.byref(pointer)):
            if ctypes.get_last_error() == 1168:  # ERROR_NOT_FOUND
                return None
            raise ModelError("secure_storage_read_failed")
        try:
            record = pointer.contents
            if not record.CredentialBlobSize:
                return ""
            return ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize).decode("utf-8")
        finally:
            api.CredFree(pointer)

    def write(self, provider, value):
        api = self._api()
        raw = value.encode("utf-8")
        if len(raw) > 2560:
            raise ModelError("invalid_credential")
        data = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        try:
            record = _Credential(Type=1, TargetName=f"{self.prefix}/{provider}", Persist=2,
                                 CredentialBlobSize=len(raw), CredentialBlob=data if raw else None,
                                 UserName="Prompt Optimizer")
            if not api.CredWriteW(ctypes.byref(record), 0):
                raise ModelError("secure_storage_write_failed")
        finally:
            ctypes.memset(data, 0, len(data))


class Credentials:
    def __init__(self, store, settings, *, legacy_paths=None, legacy_state=None, save_state=None, managed_only=False):
        self.managed_only = managed_only
        self.store, self.settings = store, settings
        self.legacy_paths = legacy_paths or {}
        self.legacy_state = legacy_state or (lambda _provider: None)
        self.save_state = save_state
        self._lock = RLock()

    def _legacy(self, provider):
        if self.managed_only:
            return ""
        fields = {
            "opencode": ("PROMPT_OPT_API_KEY", "api_key", "PROMPT_OPT_KEY_FILE"),
            "gemini": ("PROMPT_OPT_GEMINI_KEY", "gemini_api_key", "PROMPT_OPT_GEMINI_KEY_FILE"),
        }.get(provider)
        if fields is None:
            return ""
        env, field, path_env = fields
        value = os.environ.get(env, self.settings().get(field, ""))
        if isinstance(value, str) and value.strip():
            return value.strip()
        path = os.environ.get(path_env, self.legacy_paths.get(provider, ""))
        if path:
            try:
                return Path(path).read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError):
                pass
        return ""

    def _stored(self, provider):
        if provider not in ADAPTERS:
            raise ModelError("unknown_provider")
        try:
            return self.store.read(provider)
        except (ModelError, OSError, UnicodeError) as exc:
            # A reference prevents falling back silently when a previously managed entry
            # becomes inaccessible. Profiles that have always used legacy credentials still work.
            if self.legacy_state(provider) in ("managed", "disabled"):
                raise ModelError("secure_storage_unavailable") from None
            if isinstance(exc, ModelError) and exc.code == "secure_storage_unavailable":
                return None
            raise ModelError("secure_storage_read_failed") from None

    def get(self, provider):
        with self._lock:
            stored = self._stored(provider)
            state = self.legacy_state(provider)
            if stored:
                return stored
            if (stored == "" and state != "legacy_enabled") or state == "disabled":
                return ""
            if state == "managed":
                raise ModelError("managed_credential_missing")
            return self._legacy(provider)

    def status(self, provider):
        with self._lock:
            stored = self._stored(provider)
            state = self.legacy_state(provider)
            if stored:
                return "managed"
            legacy = bool(self._legacy(provider))
            if (stored == "" and state != "legacy_enabled") or state == "disabled":
                return "legacy_available_disabled" if legacy else "missing"
            if state == "managed":
                return "missing"
            return "legacy" if legacy else "missing"

    def save(self, provider, value):
        if provider not in ADAPTERS:
            raise ModelError("unknown_provider")
        value = validate_key(value.strip() if isinstance(value, str) else value)
        with self._lock:
            self.store.write(provider, value)
            # An already present credential always wins even if the non-sensitive
            # reference cannot be recorded.
            return self.save_state is None or self.save_state(provider, "managed")

    def delete(self, provider):
        if provider not in ADAPTERS:
            raise ModelError("unknown_provider")
        with self._lock:
            # Atomically replaces the secret with an empty entry, which also suppresses
            # legacy credentials if the settings file update fails.
            self.store.write(provider, "")
            return self.save_state is None or self.save_state(provider, "disabled")

    def enable_legacy(self, provider):
        with self._lock:
            if self._stored(provider):
                raise ModelError("managed_credential_present")
            if not self._legacy(provider):
                raise ModelError("missing_credential")
            if self.save_state is None or not self.save_state(provider, "legacy_enabled"):
                raise ModelError("settings_write_failed")
