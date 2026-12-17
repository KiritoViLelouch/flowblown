"""Bounded undo state for a replacement an editor adapter has independently read back."""

from dataclasses import dataclass, replace
import hashlib
from threading import RLock
from time import monotonic
from uuid import uuid4


def utf16(text):
    return text.encode("utf-16-le")


def fingerprint(text):
    return hashlib.sha256(utf16(text)).digest()


@dataclass(frozen=True)
class EditorState:
    identity: tuple
    text: str
    selection: tuple[int, int]

    def selected_text(self):
        start, end = self.selection
        data = utf16(self.text)
        if 0 <= start < end <= len(data) // 2:
            return data[start * 2:end * 2].decode("utf-16-le")

    def stamp(self):
        """Bind a pending choice to one occurrence, without keeping the rest of the document."""
        return self.identity, self.selection, fingerprint(self.text)


@dataclass(frozen=True)
class Replacement:
    identity: tuple
    original: str
    replacement: str
    original_hash: bytes
    result_hash: bytes
    original_selection: tuple[int, int]
    replacement_span: tuple[int, int]
    caret_after: int | None = None
    append: bool = False
    at_selection_end: bool = False

    @classmethod
    def prepare(cls, state, original, replacement, *, caret_at_field_end=False):
        if state is None or not original or not replacement or original == replacement:
            return None
        value = utf16(state.text)
        start, end = state.selection
        if not 0 <= start < end <= len(value)//2 or value[start*2:end*2] != utf16(original):
            return None
        changed = utf16(replacement)
        before, after = value[:start*2], value[end*2:]
        digest = hashlib.sha256(before+changed+after).digest()
        return cls(state.identity, original, replacement, fingerprint(state.text), digest,
                   state.selection, (start, start+len(changed)//2),
                   (len(before)+len(changed)+len(after))//2 if caret_at_field_end else None)

    @classmethod
    def prepare_append(cls, state, suffix):
        if not suffix:
            return None
        source = utf16(state.text)
        start, end = state.selection
        offset = len(source) // 2
        if not 0 <= start <= end <= offset:
            return None
        addition = utf16(suffix)
        return cls(state.identity, state.text, suffix, fingerprint(state.text),
                   hashlib.sha256(source + addition).digest(), state.selection,
                   (offset, offset + len(addition)//2), append=True)

    @classmethod
    def prepare_selection_append(cls, state, original, suffix, *, caret_at_field_end=False):
        if state is None or not original or not suffix:
            return None
        source, addition = utf16(state.text), utf16(suffix)
        start, end = state.selection
        if not 0 <= start < end <= len(source)//2 or source[start*2:end*2] != utf16(original):
            return None
        before, after = source[:end*2], source[end*2:]
        return cls(state.identity, original, suffix, fingerprint(state.text),
                   hashlib.sha256(before + addition + after).digest(), state.selection,
                   (end, end + len(addition)//2),
                   (len(source) + len(addition))//2 if caret_at_field_end else None,
                   append=True, at_selection_end=True)

    def matches_before(self, state):
        return (state is not None and state.identity == self.identity
                and state.selection == self.original_selection and fingerprint(state.text) == self.original_hash)

    def matches_after(self, state):
        end = self.replacement_span[1] if self.caret_after is None else self.caret_after
        return (state is not None and state.identity == self.identity
                and state.selection == (end, end) and fingerprint(state.text) == self.result_hash)

    def matches_restored(self, state, end):
        return (state is not None and state.identity == self.identity
                and state.selection == (end, end) and fingerprint(state.text) == self.original_hash)


@dataclass(frozen=True)
class UndoRecord:
    token: str
    target: tuple
    replacement: Replacement
    expires: float
    copy_only: bool = False


class UndoState:
    def __init__(self, *, clock=monotonic, lifetime=30):
        self._clock, self.lifetime = clock, lifetime
        self._lock = RLock()
        self._record = None

    def clear(self, token=None):
        with self._lock:
            if token is None or (self._record and self._record.token == token):
                self._record = None

    def confirm(self, target, replacement, readback):
        if replacement is None or not replacement.matches_after(readback):
            return None
        with self._lock:
            token = uuid4().hex
            self._record = UndoRecord(token, target, replacement, self._clock()+self.lifetime)
            return token

    def _live(self, token):
        record = self._record
        if record and self._clock() >= record.expires:
            self.clear(record.token)
            return None
        return record if record and record.token == token else None

    def remaining(self, token):
        with self._lock:
            record = self._live(token)
            return max(0, record.expires-self._clock()) if record else 0

    def undo(self, token, editor_for):
        with self._lock:
            record = self._live(token)
            if record is None or record.copy_only:
                return "undo_expired"
            self._record = replace(record, copy_only=True)
            plan = record.replacement
            editor = editor_for(plan)
            if editor is None or not plan.matches_after(editor.read(record.target, identity=plan.identity)):
                return "undo_refused"
            if self._live(token) is None:
                return "undo_expired"
            if not editor.restore(record.target, plan, lambda: self._live(token) is not None):
                return "undo_refused"
            self.clear(token)
            return "undo_restored"

    def copy_original(self, token, copy):
        with self._lock:
            record = self._live(token)
            if record is None or not record.copy_only:
                return False
            copy(record.replacement.original)
            self.clear(token)
            return True
