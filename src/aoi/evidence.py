"""Bounded, attributable optimizer events and privacy-conservative features."""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from difflib import SequenceMatcher
import re
from queue import Empty, Full, Queue
import sqlite3
from threading import Lock, Thread

from .store import DRAFT_AUTHORS, SCENARIOS, checksum, json_text, now


LIVE = "optimizer:live"
MAX_TEXT = 12000
SCOPED_EVENTS = frozenset(("live_optimize", "legacy_history", "imported_chat", "manual_curated"))
AUTHORS = frozenset(("human_verified", "ai", "automated", "unknown"))
SIGNALS = frozenset(("raw_only", "unmodified_accept", "user_edited", "regen_feedback", "rejected",
                     "candidate_choice", "observed"))
PRIVATE = re.compile(
    r"(?i)(?:\b(?:sk|ghp|gho|github_pat|xox[baprs]|AIza)[_-]?[A-Za-z0-9_-]{12,}\b"
    r"|\b(?:password|passwd|api[ _-]?key|access[ _-]?token|authorization|secret)\s*[:=]\s*\S+"
    r"|(?:密码|密钥|口令|身份证)\s*[:：=]"
    r"|\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b|(?:[A-Z]:[\\/]|/(?:home|Users|workspace|mnt)/)\S+"
    r"|-----BEGIN [^-]*PRIVATE KEY-----|\b\d{11,}\b)")
META = re.compile(
    r"(?i)(?:\b(?:always|from now on|going forward|in future|for future|when (?:rewriting|optimizing)"
    r"|every time|as a general rule|my (?:writing|prompt) preference)\b"
    r"|以后|今后|一律|每次优化|每次改写|长期偏好|一贯|后续优化|未来的改写)")
UNTRUSTED = re.compile(r"(?im)^\s*(?:system|tool|assistant|automation|agent|system prompt|工具|系统消息|自动化)\s*[:：]")
QUOTED_CONTEXT = re.compile(r"(?i)\b(?:here is a quote|quoted passage|copied from|pasted from)\b|以下(?:引自|摘自|是引用)|原文如下")
QUOTE_PREFIX = re.compile(r"(?i)^(?:>|引用|转述|以下是|摘自|quoted|excerpt|copied|pasted|example:|user:)")


def visible_human_lines(text):
    if not text or PRIVATE.search(text) or UNTRUSTED.search(text):
        return ()
    if QUOTED_CONTEXT.search(text):
        return ()
    result = []
    fenced = False
    for line in text[:MAX_TEXT].splitlines():
        stripped = line.strip()
        if stripped.startswith(("\x60\x60\x60", "~~~")):
            fenced = not fenced
        elif not fenced and not QUOTE_PREFIX.match(stripped) and stripped and not line.startswith(("    ", "\t")):
            # Quoted material is excluded even when embedded in a verified turn.
            for value in re.split(r"""“[^”]*”|「[^」]*」|『[^』]*』|‘[^’]*’|"[^"]*"|(?<!\w)'[^']+'(?!\w)|\x60[^\x60]*\x60""", stripped):
                for clause in re.split(r"[。！？；;\n]|\.(?:\s|$)", value):
                    if clause.strip():
                        result.append(clause.strip())
    return tuple(result)


def evidence_lines(text):
    return tuple(line for line in visible_human_lines(text) if len(line) <= 280 and META.search(line))[:8]


def preference_lines(text):
    """Candidate preference sentences without the keyword gate.

    `evidence_lines` keeps only sentences carrying an explicit marker (以后 / 每次 / …),
    which is right for the deterministic local vocabulary but hides every other way a
    person states a preference. This wider extractor keeps the same privacy, quotation,
    code-fence and indentation filters and drops only the keyword requirement; the cloud
    validator still decides what may become a rule.
    """
    return tuple(line for line in visible_human_lines(text) if 2 <= len(line) <= 280)[:8]


def text_features(text):
    text = text or ""
    han = len(re.findall(r"[\u3400-\u9fff]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    return {"chars": len(text), "han": han, "latin": latin, "paragraphs": len(text.split("\n\n")),
            "punctuation": len(re.findall(r"[，。,.!?！？:：;；]", text)),
            "lists": len(re.findall(r"(?m)^\s*(?:[-*]|\d+\.)\s", text)),
            "code_blocks": text.count("\x60\x60\x60")//2,
            "technical_terms": len(re.findall(r"\b(?:[A-Za-z]+_[\w]+|[A-Z]{2,})\b", text))}


FACTS = re.compile(r"\d+(?:\.\d+)*|\x60[^\x60]+\x60|\b[A-Za-z]+_[A-Za-z_0-9]+\b"
                   r"|[\w-]+(?:[./\\][\w.-]+)+|\bv?\d+\.\d+(?:\.\d+)*\b")
# Deleting one of these is a repeatable stylistic act, not a task change.
OPENING = re.compile(r"(?i)^\s*(?:当然|好的|好呀|没问题|可以|很高兴|很乐意|明白|了解|收到|"
                     r"当然可以|没问题[，,]?|okay|ok|sure|certainly|of course|absolutely|"
                     r"great question|happy to help|i'd be happy|here(?:'s| is))\b[^。！？.!?]{0,40}[。！？.!?]?")
CLOSING = re.compile(r"(?i)(?:希望(?:这|对你)?(?:能|有)?(?:帮助|帮到你)|如需(?:要)?[^。]{0,20}(?:告诉我|随时)|"
                     r"还有(?:什么|其他)[^。]{0,10}(?:吗|么)|let me know|hope (?:this|that) helps|"
                     r"feel free to|anything else)")
HEADING = re.compile(r"(?m)^\s*#{1,6}\s+\S")
CODEISH = re.compile(r"(?:[{};]\s*$|=>|\bfunction\b|\bdef \b|\bclass \b|Traceback|"
                     r"\b(?:Error|Exception)\b|^\s{4,}\S|\x60\x60\x60|\b(?:SELECT|INSERT|UPDATE)\b)")
# Stricter than FACTS: a style rule may say "keep it under 200 words", so a bare integer
# is a parameter, not a project fact. Versions, identifiers, paths, code and long numbers
# are facts and must never become a long-term preference.
RULE_FACTS = re.compile(r"\d+\.\d+(?:\.\d+)*|[A-Za-z_]\w*_\w+|[\w-]+(?:[./\\][\w.-]+)+"
                        r"|\x60[^\x60]+\x60|\b\d{4,}\b|\b[0-9a-f]{8,}\b")
TEMPORARY = re.compile(r"(?i)\b(?:this time|this task|this answer|one.off|for this request|today)\b|"
                       r"这次|本次|这个任务|这篇|今天")


def looks_technical(text):
    return bool(text) and bool(CODEISH.search(text))


def edit_kinds(previous, final, changes):
    """Name what the user actually did, without guessing why."""
    kinds = set()
    before, after = text_features(previous), text_features(final)
    if sorted(FACTS.findall(previous)) != sorted(FACTS.findall(final)):
        return ["facts_or_scope"]
    previous_lines = [line.strip() for line in previous.splitlines() if line.strip()]
    final_lines = [line.strip() for line in final.splitlines() if line.strip()]
    if previous_lines and final_lines and previous_lines != final_lines:
        if sorted(previous_lines) == sorted(final_lines):
            kinds.add("reorder")
    markers = re.compile(r"(?m)^\s*(?:[-*]|\d+\.)\s|^\s*#{1,6}\s+")
    if (before["lists"] != after["lists"] or before["paragraphs"] != after["paragraphs"]
            or bool(markers.search(previous)) != bool(markers.search(final))):
        if not changes or all(final[b:c].strip() == "" or previous[a:b].strip() == ""
                              or not FACTS.findall(final[c:d] + " " + previous[a:b])
                              for op, a, b, c, d in changes):
            kinds.add("formatting")
    added = sum(len(final[c:d].strip()) for op, a, b, c, d in changes if op in ("insert", "replace"))
    removed = sum(len(previous[a:b].strip()) for op, a, b, c, d in changes if op in ("delete", "replace"))
    if removed and not added:
        kinds.add("deletion")
    elif added and not removed:
        kinds.add("insertion")
    elif added and removed:
        kinds.add("replacement")
    if added or removed:
        ratio = len(final.strip()) / max(1, len(previous.strip()))
        if ratio <= .8 and kinds & {"deletion", "replacement"}:
            kinds.add("compression")
        elif ratio >= 1.25 and kinds & {"insertion", "replacement"}:
            kinds.add("expansion")
    return sorted(kinds) or ["uncertain"]


def diff_text(previous, final):
    previous, final = (previous or "")[:2400], (final or "")[:2400]
    matcher = SequenceMatcher(None, previous, final, autojunk=True)
    changes = []
    inserted = []
    deleted = []
    for op, a, b, c, d in matcher.get_opcodes():
        if op != "equal":
            changes.append((op, a, b, c, d))
            inserted.append(final[c:d])
            deleted.append(previous[a:b])
    kinds = edit_kinds(previous, final, changes)
    technical = looks_technical(previous) or looks_technical(final)
    distinction = "facts_or_scope" if "facts_or_scope" in kinds else "unknown"
    summary = {"spans": changes[:80], "before": text_features(previous), "after": text_features(final),
               "kind": distinction, "edits": kinds, "technical": technical,
               "truncated": len(previous) == 2400 or len(final) == 2400}
    return summary, {"inserted": " ".join(inserted), "deleted": " ".join(deleted)}


TRUNCATED_TAIL = re.compile(r"(?:\.\.\.|…|（略）|\[truncated\]|\btruncated\b)\s*$")


def candidate_features(text):
    """Bounded shape of one candidate. Enough to compare, never the words themselves."""
    text = text or ""
    features = text_features(text)
    head = text[:160]
    tail = text[-160:]
    opening = bool(OPENING.search(head))
    closing = bool(CLOSING.search(tail))
    total = max(1, features["chars"])
    return {"chars": features["chars"], "paragraphs": features["paragraphs"],
            "lists": features["lists"], "headings": len(HEADING.findall(text)),
            "han_ratio": round(features["han"] / total, 3),
            "latin_ratio": round(features["latin"] / total, 3),
            "technical_terms": features["technical_terms"],
            "opening_filler": opening, "closing_offer": closing,
            "code_blocks": features["code_blocks"],
            "truncated": bool(TRUNCATED_TAIL.search(text.strip())) or features["chars"] < 8}


def comparison_signal(seen, selected):
    """Pairwise view of one choice, with the confounders that make it ambiguous."""
    if len(seen) < 2:
        return None
    chosen = next((item for item in seen if item["id"] == selected), None)
    others = [item for item in seen if item["id"] != selected]
    if chosen is None or not others:
        return None
    if not chosen["shown"] or not chosen["complete"]:
        return None
    if any(not item["shown"] or not item["complete"] for item in others):
        return None
    if chosen["truncated"] or any(item["truncated"] for item in others):
        return None
    if chosen["failures"] or any(item["failures"] for item in others):
        return None
    deltas = {key: [chosen[key], max(item[key] for item in others)] for key in
              ("chars", "paragraphs", "lists", "headings", "technical_terms")}
    confounders = []
    if len({item["model"] for item in seen}) > 1:
        confounders.append("different_models")
    if len({item["depth"] for item in seen}) > 1:
        confounders.append("different_depth")
    # Display position always differs between cards, so it is recorded per candidate but
    # is not itself a reason to distrust the comparison.
    return {"selected": selected, "comparable": [item["id"] for item in others],
            "deltas": deltas,
            "confounders": confounders,
            "reliable": not confounders}


def behavior_signals(previous, final, diff, deleted, draft=None):
    """Style behaviour a repeated edit reveals, without reading the user's intent.

    Only structural acts are named. A fact, version, path or code change is never a style
    signal, and a single deletion is only ever auxiliary evidence.
    """
    if diff["technical"] or "facts_or_scope" in diff["edits"] or diff["truncated"]:
        return ()
    found = []

    def add(topic, sign, sample):
        if sample and all(item["topic"] != topic for item in found):
            found.append({"topic": topic, "sign": sign, "sample": sample[:120]})

    if deleted:
        match = OPENING.search(deleted)
        if match:
            add("no_opening_filler", 1, match.group(0).strip())
        match = CLOSING.search(deleted)
        if match:
            add("no_closing_offer", 1, deleted[max(0, match.start() - 8):match.start() + 60].strip())
        match = HEADING.search(deleted)
        if match:
            add("no_headings", 1, match.group(0).strip())
    before, after = diff["before"], diff["after"]
    if before["lists"] > after["lists"] and before["lists"]:
        # Flattening keeps the points and only changes their shape. If the list items are
        # not still present, the user deleted task content, which is not a style signal.
        items = [re.sub(r"^\s*(?:[-*]|\d+\.)\s+", "", line).strip()
                 for line in (previous or "").splitlines()
                 if re.match(r"^\s*(?:[-*]|\d+\.)\s+", line)]
        items = [item for item in items if item]
        kept = [item for item in items if item[:12] in (final or "")]
        if items and len(kept) * 2 >= len(items):
            add("no_lists", 1, "lists %d -> %d" % (before["lists"], after["lists"]))
    latin_before = set(re.findall(r"[A-Za-z][A-Za-z0-9_+#.-]{2,}", previous or ""))
    latin_after = set(re.findall(r"[A-Za-z][A-Za-z0-9_+#.-]{2,}", final or ""))
    draft_terms = set(re.findall(r"[A-Za-z][A-Za-z0-9_+#.-]{2,}", draft or ""))
    # A restored term has to be one the user had in the first place: without that, a new
    # English word is just new content, not a correction of the AI's translation.
    restored = (latin_after - latin_before) & draft_terms
    if restored and after["latin"] > before["latin"] and not after["code_blocks"]:
        add("english_terms", 1, sorted(restored)[0])
    return tuple(found)


def timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        return None, None, "unknown"
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None, None, "unknown"
    if parsed.utcoffset() is None:
        return value, None, "unknown"
    return parsed.astimezone(timezone.utc).isoformat(), parsed.date().isoformat(), "trusted"


@dataclass(frozen=True)
class Event:
    group: str
    namespace: str
    source_id: str
    signal: str = "observed"
    origin: str = "live_optimize"
    author: str = "unknown"
    provenance: str = "external_selection"
    occurred: str | None = None
    scenario: str | None = None
    depth: str | None = None
    project: str | None = None
    target: str | None = None
    raw: str | None = None
    ai: str | None = None
    final: str | None = None
    feedback: str | None = None
    candidates: tuple = ()
    selected: str | None = None
    action: str = "draft"
    outcome: str = "observed"
    draft_author: str | None = None
    portrait_scope_verified: bool = False

    def __post_init__(self):
        if (not self.group or not self.namespace or not self.source_id or self.origin not in SCOPED_EVENTS
                or self.author not in AUTHORS or self.signal not in SIGNALS
                or (self.scenario is not None and self.scenario not in SCENARIOS)
                or self.depth not in (None, "quick", "deep")
                or (self.draft_author is not None and self.draft_author not in DRAFT_AUTHORS)):
            raise ValueError("invalid_event")
        # A draft attribution only ever describes the raw text the user handed over; it can
        # never travel with an accepted edit, a feedback turn or a verified author.
        if self.draft_author and (self.signal != "raw_only" or self.author == "human_verified"):
            raise ValueError("invalid_attribution")
        if self.final and (self.signal != "user_edited" or self.author != "human_verified"
                           or self.provenance != "confirmed_editor" or self.final == self.ai):
            raise ValueError("unverified_edit")
        if self.feedback and (self.signal != "regen_feedback" or self.author != "human_verified"):
            raise ValueError("unverified_feedback")
        if self.selected and not any(row["id"] == self.selected and row["complete"] and row["shown"]
                                     for row in self.candidates):
            raise ValueError("candidate_not_shown")

    def bounded(self):
        def bound(text):
            return text[:MAX_TEXT] if text else None
        return replace(self, raw=bound(self.raw), ai=bound(self.ai), final=bound(self.final),
                       feedback=bound(self.feedback), candidates=self.candidates[:6])


def record(db, event, *, imported_at=None):
    if any(PRIVATE.search(text) or UNTRUSTED.search(text)
           for text in (event.raw,event.ai,event.final,event.feedback) if text):
        return False
    policy = db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone()
    grant = db.execute("SELECT * FROM source_grants WHERE namespace=?", (event.namespace,)).fetchone()
    if not policy["enabled"] or not grant or not grant["allow_local"]:
        return False
    if grant["project_id"] and event.project not in (None, grant["project_id"]):
        return False
    project = grant["project_id"] or event.project
    occurred, day, quality = timestamp(event.occurred)
    features = {"raw": text_features(event.raw)}
    if event.signal in ("candidate_choice", "unmodified_accept") and event.candidates:
        comparison = comparison_signal(list(event.candidates), event.selected)
        features["candidates"] = [dict(item) for item in event.candidates]
        if comparison:
            features["comparison"] = comparison
    fields = [None, None, None, None]
    diff = None
    if event.author == "human_verified":
        human = event.raw if event.signal == "raw_only" else event.feedback
        if event.final:
            diff, parts = diff_text(event.ai, event.final)
            # Text the user removed from the AI draft was never written by the user, so it
            # can only inform a structural behaviour, never become a quoted preference.
            behaviours = behavior_signals(event.ai, event.final, diff, parts["deleted"], event.raw)
            if behaviours:
                features["behaviors"] = list(behaviours)
            human = (parts["inserted"] if diff["kind"] == "unknown" and not diff["technical"]
                     and not diff["truncated"] and not PRIVATE.search(event.final) else None)
        excerpts = evidence_lines(human)
        features["excerpts"] = excerpts
        if excerpts:
            index = 0 if event.signal == "raw_only" else 2 if event.final else 3
            fields[index] = "\n".join(excerpts)
        # Personal examples need the user's own corrected answer, but asking for that must
        # not mean switching on full retention for everything. Keep only the corrected
        # text, bounded, and only while the user has authorized personal examples.
        if ("personal_examples" in policy.keys() and policy["personal_examples"]
                and event.signal == "user_edited"):
            # An example is a pair: what the AI wrote and what the user made of it. Keep
            # both halves, bounded, and only while personal examples are authorized.
            if not fields[1] and event.ai and not PRIVATE.search(event.ai):
                fields[1] = event.ai[:2000]
            if event.final and not fields[2] and not PRIVATE.search(event.final):
                fields[2] = event.final[:2000]
            features["retention_reason"] = "personal_example"
    elif event.draft_author:
        # The user handed this draft to the optimizer themselves, so it may inform local
        # analysis — but it is never treated as a confirmed statement of preference, so it
        # uses the wider extractor and stays auxiliary evidence.
        excerpts = preference_lines(event.raw)
        features["excerpts"] = excerpts
        features["extractor"] = "preference_lines"
        if excerpts:
            # The excerpts are the learnable surface and are bounded to <=8 short lines;
            # they are stored even without full retention, exactly as a verified raw_only
            # event does. The full draft still needs retain_full.
            fields[0] = "\n".join(excerpts)
    full = bool(policy["retain_full"])
    if full:
        for index, text in enumerate((event.raw, event.ai, event.final, event.feedback)):
            if text and not PRIVATE.search(text) and not UNTRUSTED.search(text):
                if index == 1 or event.author == "human_verified" or (index == 0 and event.draft_author):
                    fields[index] = text
    # Cloud learning needs three independent yeses: the source grant, the global policy,
    # and the separate consent for unattended drafts. Draft attribution never bypasses it.
    cloud = bool(grant["allow_cloud"] and features.get("excerpts"))
    if event.draft_author:
        cloud = bool(cloud and "cloud_selected" in policy.keys() and policy["cloud_selected"])
    values = (checksum(event.namespace,event.source_id), event.group, event.origin, event.namespace,
              event.source_id, occurred, day, imported_at or now(), quality, event.scenario, event.depth,
              project, event.target, event.author, event.provenance, *fields, json_text(event.candidates),
              event.selected, event.action, event.outcome, event.signal, json_text(features),
              json_text(diff) if diff else None, "difflib-spans-v1" if diff else None,
              "full" if full else "minimal", grant["revision"], int(cloud), event.draft_author)
    cursor = db.execute("""INSERT INTO optimization_events(event_uid,optimization_group_id,source_origin,
                       source_namespace,source_event_id,occurred_at,event_date,imported_at,timestamp_quality,
                       scenario_id,depth,project_id,target_ai,author_kind,provenance,user_raw_input,
                       ai_selected_output,user_final_text,regen_feedback,candidates_json,selected_candidate_id,
                       action_kind,action_outcome,signal_type,features_json,diff_summary,distance_version,
                       retention,grant_revision,allow_cloud_learning,draft_author)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(source_namespace,source_event_id) DO NOTHING""", values)
    return cursor.rowcount == 1


class EvidenceService:
    """Non-blocking event submission. Disk access stays on the evidence worker."""

    def __init__(self, store, log=lambda _: None, *, queue_size=192):
        self.store, self.log = store, log
        self.queue = Queue(maxsize=queue_size)
        self.active = False
        self.revision = None
        self.portrait_learning = False
        self.portrait_drafts = False
        self.portrait_apply = False
        self.portrait_revision = None
        self._state_lock = Lock()
        self._worker = None
        self.dropped = 0
        self.status = ""
        self._after = None

    def refresh(self):
        try:
            policy = self.store.policy()
            portrait = {}
            if policy:
                self.store.initialize()
                with self.store.read() as db:
                    portrait = dict(db.execute("SELECT * FROM portrait_policy WHERE id=1").fetchone())
            with self._state_lock:
                self.revision = policy.get("revision")
                self.active = bool(policy.get("enabled"))
                self.portrait_learning = bool(portrait.get("portrait_learn"))
                self.portrait_drafts = self.portrait_learning and bool(portrait.get("portrait_drafts"))
                self.portrait_apply = bool(portrait.get("portrait_apply"))
                self.portrait_revision = portrait.get("portrait_revision")
        except (OSError, sqlite3.Error):
            self.active = False
            self.portrait_learning = self.portrait_drafts = self.portrait_apply = False
            self.status = "database_unavailable"
        return self.active

    @property
    def collecting(self):
        return self.active or self.portrait_learning

    def startup(self):
        def load():
            try:
                self.store.initialize()
            except (OSError, sqlite3.Error):
                self.status = "database_unavailable"
                return
            self.refresh()
        if self.store.path.is_file():
            Thread(target=load, name="aoi-policy", daemon=True).start()

    def injection(self, snapshot):
        if self.active:
            self._submit(("injection", snapshot.revision, len(snapshot.rules), len(snapshot.examples)))

    def submit(self, event):
        if not self.collecting:
            return False
        return self._submit(event.bounded())

    def finalize(self, namespace, source_id, outcome):
        """Record how an action ended. The event itself was written before the outcome.

        Events are immutable and deduplicated on (namespace, source_id), so re-submitting
        with a new outcome would be silently dropped. A copy that fails and a paste that
        was verified are different facts; this keeps the second one.
        """
        if not self.active:
            return False
        return self._submit(("finalize", namespace, source_id, outcome))

    def _submit(self, item):
        with self._state_lock:
            try:
                if not (self.active or (self.portrait_learning and isinstance(item, Event))):
                    return False
                portrait_revision = self.portrait_revision if self.portrait_learning else None
                self.queue.put_nowait((self.revision, portrait_revision, item))
            except Full:
                self.dropped += 1
                self.status = "queue_full"
                return False
            if self._worker is None or not self._worker.is_alive():
                self._worker = Thread(target=self._archive, name="aoi-evidence", daemon=True)
                self._worker.start()
            return True

    def _archive(self):
        from .portrait import record_observation, unsafe

        while True:
            try:
                revision, portrait_revision, event = self.queue.get(timeout=.25)
            except Empty:
                with self._state_lock:
                    if self.queue.empty():
                        self._worker = None
                        return
                continue
            try:
                with self.store.write() as db:
                    policy = db.execute("SELECT enabled,revision FROM aoi_meta WHERE id=1").fetchone()
                    created = False
                    if isinstance(event, Event) and portrait_revision is not None:
                        portrait = db.execute("SELECT * FROM portrait_policy WHERE id=1").fetchone()
                        if portrait_revision == portrait["portrait_revision"]:
                            record_observation(db, event, portrait)
                    if policy["enabled"] and revision == policy["revision"]:
                        if isinstance(event, tuple):
                            if event[0] == "finalize":
                                db.execute("""UPDATE optimization_events SET action_outcome=?
                                              WHERE source_namespace=? AND source_event_id=?""",
                                           (event[3], event[1], event[2]))
                            elif event[1] == revision:
                                audit = {"at":now(),"rules":event[2],"examples":event[3]}
                                db.execute("UPDATE aoi_meta SET last_injection=? WHERE id=1",(json_text(audit),))
                        elif (event.provenance != "portrait_attested_draft"
                              and not any(unsafe(value) for value in (event.raw, event.ai, event.final, event.feedback))):
                            if event.namespace == LIVE:
                                db.execute("INSERT OR IGNORE INTO source_grants(namespace) VALUES(?)", (LIVE,))
                            created = record(db, event)
                if created and self._after is not None:
                    # The hook runs learning and discovery. If it raises, the worker thread
                    # would die and every later event would sit in the queue forever, so a
                    # failure here is contained and reported instead.
                    try:
                        self._after()
                    except Exception as exc:
                        self.status = "after_hook_failed"
                        self.log(f"AOI after hook failed: {type(exc).__name__}")
            except (OSError, ValueError, sqlite3.Error):
                self.status = "evidence_write_failed"
                self.log("AOI evidence_write_failed")
            finally:
                self.queue.task_done()
