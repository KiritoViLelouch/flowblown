"""Explicit local history imports. No ambient discovery or chat client access."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path

from .evidence import Event, PRIVATE, UNTRUSTED, record, timestamp
from .store import SCENARIOS, checksum, now


MAX_FILE = 4*1024*1024
MAX_RECORDS = 5000
MAX_FILES = 32


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def decode(text):
    def invalid_constant(_):
        raise ValueError("nonfinite_json")
    return json.loads(text, object_pairs_hook=strict_object, parse_constant=invalid_constant)


def read_text(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_FILE+1)
    if len(raw) > MAX_FILE:
        raise ValueError("import_file_limit")
    return raw.decode("utf-8-sig")


@dataclass(frozen=True)
class ImportBatch:
    events: tuple[Event, ...]
    counts: dict
    dates: tuple[str, ...]

    def commit(self, store, *, allow_generalize=False, project_id=None):
        with store.write() as db:
            if not db.execute("SELECT enabled FROM aoi_meta WHERE id=1").fetchone()[0]:
                return 0
            if allow_generalize and project_id:
                raise ValueError("restricted_source")
            for namespace in {e.namespace for e in self.events}:
                db.execute("""INSERT OR IGNORE INTO source_grants(namespace,allow_generalize,project_id)
                               VALUES(?,?,?)""", (namespace, allow_generalize, project_id))
                grant = db.execute("SELECT * FROM source_grants WHERE namespace=?", (namespace,)).fetchone()
                if not grant["allow_local"] or grant["project_id"] != project_id:
                    raise ValueError("source_grant_mismatch")
            imported = now()
            return sum(record(db, event, imported_at=imported) for event in self.events)


def identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 120 and value == value.strip()


def chat_row(row):
    if (not isinstance(row, dict) or type(row.get("schema_version")) is not int or row["schema_version"] != 1
            or not all(identifier(row.get(key)) for key in ("source_id", "event_id", "conversation_id"))
            or not isinstance(row.get("text"), str)):
        raise ValueError("invalid_chat_row")
    namespace = "chat:" + checksum(row["source_id"])
    authors = {"human": "human_verified", "ai": "ai", "tool": "automated", "system": "automated",
               "automated": "automated"}
    author = authors.get(row.get("author") if isinstance(row.get("author"), str) else None, "unknown")
    if author == "human_verified" and row.get("provenance") != "human_message":
        author = "unknown"
    scenario = row.get("scenario")
    scenario = scenario if isinstance(scenario, str) and scenario in SCENARIOS else None
    body = row["text"][:12000]
    if PRIVATE.search(body) or UNTRUSTED.search(body):
        raise ValueError("filtered_message")
    return Event(checksum(namespace,row["conversation_id"]), namespace, checksum(row["event_id"]),
                 "raw_only", "imported_chat", author, "declared_chat_author", row.get("occurred_at"),
                 scenario=scenario, raw=body if author == "human_verified" else None)


def local_iso(value):
    """Read a zone-less stamp as the machine's local time, only when the user says so.

    The offset is attached rather than converted to UTC so the stored event_date stays the
    user's natural day; converting east-of-UTC stamps would otherwise move them back a day.
    """
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed.isoformat()


def legacy_row(row, *, attested=False, local_time=False):
    """One history row. `attested` is the user's own statement that they wrote the drafts.

    Even then the author stays `unknown`: nobody verified it, so the row is attributed as
    `user_attested` and never promoted to `human_verified`. The AI result is kept in its
    own column so it can never be read back as the user's own words.
    """
    if not isinstance(row, dict) or not isinstance(row.get("draft"), str):
        raise ValueError("invalid_legacy_row")
    draft, selected = row["draft"][:2000], row.get("result")
    if PRIVATE.search(draft) or UNTRUSTED.search(draft):
        raise ValueError("filtered_message")
    timestamp_value = row.get("ts")
    if not isinstance(timestamp_value, str):
        timestamp_value = None
    occurred, provenance = timestamp_value, "legacy_author_unverified"
    if attested:
        provenance = "user_attested_history"
        if local_time and timestamp_value:
            assumed = local_iso(timestamp_value)
            if assumed:
                occurred, provenance = assumed, "user_attested_local"
    # Each history row is one optimization session, so it gets its own group. A shared
    # "legacy:unknown-group" made every row count as a single independent evidence group,
    # which silently capped a 66-row import at one group. The identity is a checksum of
    # the row, so a re-import reproduces the same groups instead of adding new ones.
    identity = checksum(timestamp_value, draft, selected)
    return Event("legacy:row:" + identity[:24], "legacy:optimizer", identity,
                 "raw_only", "legacy_history", "unknown", provenance, occurred,
                 raw=draft, ai=selected if isinstance(selected, str) and selected else None,
                 action="adoption" if isinstance(selected, str) and selected else "draft",
                 outcome="legacy_limited",
                 draft_author="user_attested" if attested else None)


def preview(path, *, legacy=False, attested=False, local_time=False):
    path = Path(path)
    if path.is_dir() and not legacy:
        files = sorted(item for item in path.iterdir() if item.is_file() and not item.is_symlink()
                       and item.suffix.lower() in (".json", ".jsonl"))
        if len(files) > MAX_FILES:
            raise ValueError("import_directory_limit")
    elif path.is_file():
        files = (path,)
    else:
        raise ValueError("import_source_unavailable")
    rows, dates = [], set()
    # Every counter is present even when its value is zero, so a preview always reports the
    # same fields and no caller has to guess which keys happened to be incremented.
    counts = Counter({key: 0 for key in (
        "seen", "filtered", "eligible", "unknown_author", "non_human", "human_verified",
        "user_attested", "user_selected_draft", "unknown", "trusted_date", "unknown_date")})
    for item in files:
        content = read_text(item)
        if item.suffix.lower() == ".json" and not legacy:
            document = decode(content)
            if not isinstance(document, list):
                raise ValueError("expected_message_array")
            entries = iter(document)
        else:
            def parse_lines():
                for line in content.splitlines():
                    if line.strip():
                        try:
                            yield decode(line)
                        except ValueError:
                            yield None
            entries = parse_lines()
        for raw in entries:
            counts["seen"] += 1
            if counts["seen"] > MAX_RECORDS:
                raise ValueError("import_record_limit")
            try:
                event = legacy_row(raw, attested=attested, local_time=local_time) if legacy else chat_row(raw)
            except ValueError:
                counts["filtered"] += 1
                continue
            counts["eligible"] += int(event.author == "human_verified")
            counts["unknown_author"] += int(event.author == "unknown")
            counts["non_human"] += int(event.author in ("ai", "automated"))
            # Reported separately so an attested draft is never displayed as a verified one.
            counts["human_verified"] += int(event.author == "human_verified")
            counts["user_attested"] += int(event.draft_author == "user_attested")
            counts["user_selected_draft"] += int(event.draft_author == "user_selected_draft")
            counts["unknown"] += int(event.author == "unknown" and not event.draft_author)
            date = timestamp(event.occurred)[1]
            if date:
                dates.add(date)
                counts["trusted_date"] += 1
            else:
                counts["unknown_date"] += 1
            rows.append(event)
    counts["attested"] = int(bool(attested))
    counts["local_time_assumed"] = int(bool(attested and local_time))
    return ImportBatch(tuple(rows), dict(counts), tuple(sorted(dates)))
