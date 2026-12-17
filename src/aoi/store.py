"""Versioned local SQLite. Existing optimizer files remain independent."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import threading


VERSION = 6
SCENARIOS = frozenset(("development", "everyday", "learning", "writing", "work"))
FLAGS = frozenset(("enabled", "learn", "apply", "retain_full", "retain_days", "external_examples", "target_ai",
                   "learn_selected", "learn_attested", "cloud_selected", "local_time_assumed",
                   "personal_examples", "personal_send", "portrait_learn", "portrait_drafts", "portrait_apply"))
# Attribution for drafts the user handed to the optimizer themselves. Kept separate from
# author_kind so `human_verified` keeps meaning "the user confirmed this text".
DRAFT_AUTHORS = frozenset(("user_selected_draft", "user_attested"))
SKIP_REASONS = frozenset(("unverified_author", "missing_scope", "privacy_blocked",
                          "insufficient_evidence", "source_grant_revoked", "unsupported_signal"))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def json_text(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def checksum(*parts):
    return hashlib.sha256(json_text(parts).encode("utf-8")).hexdigest()


def scope(kind, identity=None):
    """Return the checked database tuple; unknown identities never match as wildcards."""
    if kind == "global" and identity is None:
        return kind, "global", None, None, None
    if kind not in ("scenario", "project", "target_ai") or not isinstance(identity, str) or not identity.strip():
        raise ValueError("invalid_scope")
    if len(identity) > 160 or identity != identity.strip() or (kind == "scenario" and identity not in SCENARIOS):
        raise ValueError("invalid_scope")
    return (kind, f"{kind}:{identity}", identity if kind == "scenario" else None,
            identity if kind == "project" else None, identity if kind == "target_ai" else None)


class Store:
    def __init__(self, path, *, fts=True):
        self.fts = fts
        self.path = Path(path).absolute()
        self._migration_lock = threading.Lock()
        self._ready = False
        self.capabilities = {}

    def _connection(self, *, read_only=False, timeout=5):
        from .learning import stored_open_evidence

        if read_only:
            connection = sqlite3.connect(self.path.as_uri()+"?mode=ro", uri=True, timeout=timeout, isolation_level=None)
        else:
            connection = sqlite3.connect(self.path, timeout=timeout, isolation_level=None)
        try:
            connection.row_factory = sqlite3.Row
            connection.create_function("aoi_open_evidence", 4, stored_open_evidence, deterministic=True)
            connection.execute("PRAGMA foreign_keys=ON")
            if not read_only:
                connection.execute("PRAGMA synchronous=NORMAL")
            return connection
        except BaseException:
            connection.close()
            raise

    def initialize(self):
        with self._migration_lock:
            if self._ready:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._connection()) as db:
                if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise sqlite3.DatabaseError("integrity_check")
                version = db.execute("PRAGMA user_version").fetchone()[0]
                if version not in range(VERSION+1):
                    raise sqlite3.DatabaseError("schema_version")
                if version != VERSION:
                    db.execute("BEGIN IMMEDIATE")
                    try:
                        latest = db.execute("PRAGMA user_version").fetchone()[0]
                        if latest == 0 and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
                            raise sqlite3.DatabaseError("unknown_schema")
                        if latest not in range(VERSION+1):
                            raise sqlite3.DatabaseError("schema_version")
                        for next_version in range(latest+1, VERSION+1):
                            filename = "schema.sql" if next_version == 1 else f"migration_{next_version}.sql"
                            schema = Path(__file__).with_name(filename).read_text(encoding="utf-8")
                            for statement in schema.split(";"):
                                if statement.strip():
                                    db.execute(statement)
                            db.execute(f"PRAGMA user_version={next_version}")
                        db.commit()
                    except BaseException:
                        db.rollback()
                        raise
                self._ensure_portrait(db)
                try:
                    journal = db.execute("PRAGMA journal_mode=WAL").fetchone()[0]
                except sqlite3.OperationalError:
                    journal = db.execute("PRAGMA journal_mode").fetchone()[0]
                trigram = self._ensure_fts(db)
                self.capabilities = {"sqlite": sqlite3.sqlite_version, "journal_mode": journal,
                                     "trigram": trigram, "synchronous": db.execute("PRAGMA synchronous").fetchone()[0]}
            self._ready = True

    def _ensure_portrait(self, db):
        present = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='portrait_policy'").fetchone()
        if present:
            version = db.execute("SELECT extension_version FROM portrait_policy WHERE id=1").fetchone()
            if version is None or version[0] != 1:
                raise sqlite3.DatabaseError("portrait_schema_version")
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='portrait_impressions'").fetchone():
                return
        script = Path(__file__).with_name("portrait.sql").read_text(encoding="utf-8")
        try:
            db.executescript("BEGIN IMMEDIATE;\n" + script + "\nCOMMIT;")
        except sqlite3.Error:
            db.rollback()
            raise

    def _ensure_fts(self, db):
        names = ("aoi_example_insert", "aoi_example_delete", "aoi_example_update")
        present = {row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        try:
            if not self.fts:
                raise sqlite3.OperationalError("fts_disabled")
            db.execute("CREATE VIRTUAL TABLE temp.aoi_fts_test USING fts5(text, tokenize='trigram')")
        except sqlite3.OperationalError:
            if present.intersection(names):
                db.executescript("BEGIN IMMEDIATE;" + "".join(f"DROP TRIGGER IF EXISTS {name};" for name in names)
                                 + "COMMIT;")
            return False
        if not set(names).issubset(present):
            schema = Path(__file__).with_name("fts.sql").read_text(encoding="utf-8")
            try:
                db.executescript("BEGIN IMMEDIATE;" + schema + "COMMIT;")
            except sqlite3.Error:
                db.rollback()
                raise
        return True

    @contextmanager
    def read(self, *, timeout=.015):
        with closing(self._connection(read_only=True, timeout=timeout)) as db:
            yield db

    @contextmanager
    def write(self):
        self.initialize()
        with closing(self._connection()) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise

    def policy(self):
        if not self.path.is_file():
            return {}
        with self.read() as db:
            row = db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone()
            if row is None:
                raise sqlite3.DatabaseError("policy_missing")
            return dict(row)

    def configure(self, **changes):
        if changes.keys() - FLAGS:
            raise ValueError("invalid_policy")
        for key, value in changes.items():
            if key == "retain_days":
                if type(value) is not int or not 7 <= value <= 365:
                    raise ValueError("invalid_retention")
            elif key == "target_ai":
                if value is not None:
                    scope("target_ai", value)
            elif type(value) is not bool:
                raise ValueError("invalid_policy")
        with self.write() as db:
            portrait = {key: value for key, value in changes.items() if key.startswith("portrait_")}
            if portrait:
                from .portrait import configure

                configure(db, portrait)
            changes = {key: value for key, value in changes.items() if key not in portrait}
            for key, value in changes.items():
                db.execute(f"UPDATE aoi_meta SET {key}=? WHERE id=1", (value,))
            if changes.get("personal_examples") is False:
                # Pair text kept only for personal examples goes away with the
                # authorization; anything kept under another reason stays.
                db.execute("""UPDATE optimization_events
                              SET ai_selected_output=NULL,user_final_text=NULL,content_version=content_version+1
                              WHERE retention='minimal' AND features_json LIKE '%personal_example%'""")
                # The identity of a personal example is its uid prefix, not its summary tag,
                # and the stored copy has to go with the authorization: empty text, empty
                # search text (which drops the FTS row through the trigger) and sending off.
                # The row itself stays as a text-free tombstone so discovery cannot revive it.
                # The stored copy goes with the authorization. The row is removed and a
                # text-free tombstone keeps it from being rediscovered; clearing the text
                # in place would leave the external-content FTS row holding the words.
                db.execute("""INSERT OR REPLACE INTO example_tombstones(content_key,deleted_at)
                              SELECT example_uid,? FROM few_shot_examples
                              WHERE example_uid LIKE 'personal:%'""", (now(),))
                db.execute("DELETE FROM few_shot_examples WHERE example_uid LIKE 'personal:%'")
            if changes.get("personal_send") is False:
                db.execute("""UPDATE few_shot_examples SET allow_external_send=0
                              WHERE example_uid LIKE 'personal:%'""")
            if changes.get("retain_full") is False:
                db.execute("""UPDATE optimization_events SET user_raw_input=NULL,ai_selected_output=NULL,
                              user_final_text=NULL,regen_feedback=NULL,retention='minimal',
                              content_version=content_version+1 WHERE retention='full'""")
            if changes:
                db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
            return dict(db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone())

    def authorize(self, namespace, *, allow_generalize=False, project_id=None, allow_cloud=False):
        if not isinstance(namespace, str) or not 0 < len(namespace) <= 240:
            raise ValueError("invalid_source")
        if project_id is not None:
            scope("project", project_id)
            if allow_generalize:
                raise ValueError("restricted_source")
        with self.write() as db:
            db.execute("""INSERT INTO source_grants(namespace,allow_generalize,project_id,allow_cloud)
                          VALUES(?,?,?,?)
                          ON CONFLICT(namespace) DO NOTHING""",
                       (namespace, allow_generalize, project_id, allow_cloud))
            row = db.execute("SELECT * FROM source_grants WHERE namespace=?", (namespace,)).fetchone()
            if (not row["allow_local"] or row["project_id"] != project_id
                    or bool(row["allow_generalize"]) != allow_generalize or bool(row["allow_cloud"]) != allow_cloud):
                raise ValueError("source_grant_mismatch")
            return row["revision"]

    def backup(self, destination):
        destination = Path(destination).absolute()
        if destination.resolve() == self.path.resolve():
            raise ValueError("backup_source")
        with destination.open("xb"):
            pass
        try:
            with self.read(timeout=5) as source, closing(sqlite3.connect(destination)) as target:
                source.backup(target)
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return destination
