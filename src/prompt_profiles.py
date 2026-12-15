"""Versioned, opt-in project instructions stored beside the local application config."""

from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from uuid import UUID, uuid4


class PreferenceError(ValueError):
    """The store cannot be read or saved without risking existing data."""


def atomic_text(path, text):
    temp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                prefix=f".{path.name}.", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except OSError as exc:
        raise PreferenceError("write_failed") from exc
    finally:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass


def digest(*fields):
    content = json.dumps(fields, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    description: str
    instructions: str
    enabled: bool
    content_hash: str
    updated_at: str

    def __post_init__(self):
        if (UUID(self.id).hex != self.id or type(self.enabled) is not bool
                or not self.name.strip() or len(self.name) > 100
                or len(self.description) > 1000 or not self.instructions.strip()
                or len(self.instructions) > 8000
                or self.content_hash != digest(self.name, self.description, self.instructions)
                or datetime.fromisoformat(self.updated_at).utcoffset() is None):
            raise ValueError("invalid_profile")


@dataclass(frozen=True)
class ProfileList:
    profiles: tuple[Profile, ...] = ()
    active_profile_id: str | None = None

    @property
    def active(self):
        return next((p for p in self.profiles if p.id == self.active_profile_id and p.enabled), None)


class ProfileStore:
    def __init__(self, path, *, preserve_body=False, capacity=None):
        self.path = Path(path)
        self.preserve_body = preserve_body
        self.capacity = capacity
        self._lock = RLock()

    def read(self):
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if type(raw["schema_version"]) is not int or raw["schema_version"] != 1:
                    raise ValueError("schema_version")
                if not isinstance(raw["profiles"], list):
                    raise ValueError("profiles")
                profiles = tuple(Profile(**item) for item in raw["profiles"])
                state = ProfileList(profiles, raw["active_profile_id"])
                if (len({p.id for p in profiles}) != len(profiles)
                        or (state.active_profile_id is not None and state.active is None)):
                    raise ValueError("invalid_selection")
                return state
            except FileNotFoundError:
                return ProfileList()
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
                raise PreferenceError("profiles_unreadable") from exc

    @staticmethod
    def _check_revision(state, profile_id, expected):
        if expected is not None and not any(p.id == profile_id and p.content_hash == expected
                                            for p in state.profiles):
            raise PreferenceError("profile_changed")

    def save(self, name, description, instructions, enabled, profile_id=None, *, expected=None):
        name, description = name.strip(), description.strip()
        if not self.preserve_body:
            instructions = instructions.strip()
        with self._lock:
            state = self.read()
            self._check_revision(state, profile_id, expected)
            if profile_id is not None and not any(p.id == profile_id for p in state.profiles):
                raise PreferenceError("profile_missing")
            if profile_id is None and self.capacity is not None and len(state.profiles) >= self.capacity:
                raise PreferenceError("profile_limit")
            try:
                profile = Profile(profile_id or uuid4().hex, name, description, instructions, enabled,
                                  digest(name, description, instructions), datetime.now(timezone.utc).isoformat())
            except ValueError as exc:
                raise PreferenceError("invalid_profile") from exc
            profiles = tuple(profile if p.id == profile.id else p for p in state.profiles)
            if profile_id is None:
                profiles += (profile,)
            active = None if state.active_profile_id == profile.id and not enabled else state.active_profile_id
            self._write(ProfileList(profiles, active))
            return profile

    def select(self, profile_id):
        with self._lock:
            state = replace(self.read(), active_profile_id=profile_id)
            if profile_id is not None and state.active is None:
                raise PreferenceError("profile_unavailable")
            self._write(state)

    def delete(self, profile_id, *, expected=None):
        with self._lock:
            state = self.read()
            self._check_revision(state, profile_id, expected)
            profiles = tuple(p for p in state.profiles if p.id != profile_id)
            active = None if state.active_profile_id == profile_id else state.active_profile_id
            self._write(ProfileList(profiles, active))

    def _write(self, state):
        data = {"schema_version": 1, "profiles": [asdict(profile) for profile in state.profiles],
                "active_profile_id": state.active_profile_id}
        atomic_text(self.path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
