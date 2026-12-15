"""Conservative language rules and local evidence governance."""

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import json
import re
import unicodedata
from uuid import uuid4

from .evidence import LIVE, PRIVATE, TEMPORARY, visible_human_lines
from .store import DRAFT_AUTHORS, now, scope


@dataclass(frozen=True)
class Vocabulary:
    category: str
    positive: str
    opposite: str
    trigger: str
    negative: str


VOCABULARY = {
    "english_terms": Vocabulary("language", "Keep English technical terms in English.",
                                "Translate English technical terms when appropriate.",
                                r"(?:保留|保持|retain|keep|preserve).{0,35}(?:英文.{0,6}术语|英语.{0,6}术语|English technical terms)",
                                r"(?:翻译|译成|translate).{0,35}(?:英文.{0,6}术语|英语.{0,6}术语|English technical terms)"),
    "conclusion_first": Vocabulary("structure", "Lead with the conclusion before describing steps.",
                                  "Present the reasoning or steps before the conclusion.",
                                  r"先(?:给|说|写|列|讲)(?:出)?结论|(?:lead|start|begin) with (?:the )?conclusion|conclusion first",
                                  r"先(?:给|说|写|列|讲)(?:出)?(?:分析|过程|步骤).{0,18}(?:再|后).{0,8}结论|"
                                  r"(?:steps|reasoning) (?:first|before the conclusion)"),
    "natural_tone": Vocabulary("tone", "Use a natural, conversational tone.",
                               "Use a formal tone rather than a conversational tone.",
                               r"自然.{0,6}口语|语气.{0,8}自然|(?:natural|conversational) tone",
                               r"正式.{0,6}语气|(?:formal|professional) tone"),
    "conciseness": Vocabulary("tone", "Keep wording concise.",
                              "Provide a detailed explanation when the task permits.",
                              r"简洁|(?:be|keep (?:it|wording)) concise|concise wording",
                              r"详细解释|充分展开|(?:detailed|thorough) explanation|explain in detail"),
    "scope_discipline": Vocabulary("constraint", "Avoid adding tasks or requirements the user did not request.",
                                   "",
                                   r"(?:不要|不得|不)(?:擅自)?(?:添加|增加|扩大|扩展).{0,18}(?:任务|范围|要求)|"
                                   r"(?:avoid adding|do not add|don't add|never add).{0,24}(?:tasks|scope|requirements)",
                                   r"(?!)"),
    "paragraphs": Vocabulary("formatting", "Prefer short paragraphs when several points are needed.",
                             "Use continuous prose when several points are needed.",
                             r"短段落|short paragraphs", r"连续段落|continuous prose"),
    # Behaviour topics. They are never matched by directions(); they only come from a
    # repeated structural edit, so their triggers are deliberately unmatchable.
    "no_opening_filler": Vocabulary("tone", "Skip the opening pleasantry and answer directly.",
                                    "", r"(?!)", r"(?!)"),
    "no_closing_offer": Vocabulary("tone", "End after the answer without offering further help.",
                                   "", r"(?!)", r"(?!)"),
    "no_headings": Vocabulary("formatting", "Answer without section headings.",
                              "", r"(?!)", r"(?!)"),
    "no_lists": Vocabulary("formatting", "Prefer running prose over bullet lists.",
                           "", r"(?!)", r"(?!)"),
}
def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split()).strip("。.!！")


def directions(text):
    """Map limited, readable human formulations to known policy topics."""
    if PRIVATE.search(text) or TEMPORARY.search(text):
        return ()
    found = {}
    clauses = tuple(human_clauses(text))
    for clause in clauses:
        sign = open_polarity(clause)
        for topic, spec in VOCABULARY.items():
            if sign is None:
                continue
            if re.search(spec.negative, clause, re.I) and spec.opposite:
                found.setdefault(topic, set()).add(-sign)
            elif re.search(spec.trigger, clause, re.I) and (sign == 1 or topic == "scope_discipline" or spec.opposite):
                found.setdefault(topic, set()).add(1 if topic == "scope_discipline" else sign)
    for first, second in zip(clauses, clauses[1:]):
        if (second.startswith("再") and open_polarity(first) == open_polarity(second) == 1
                and re.search(VOCABULARY["conclusion_first"].negative, f"{first} {second}", re.I)):
            found.setdefault("conclusion_first", set()).add(-1)
    return tuple((topic, signs.pop()) for topic, signs in found.items() if len(signs) == 1)


def canonical(topic, polarity):
    item = VOCABULARY[topic]
    return item.positive if polarity == 1 else item.opposite


CATEGORIES = frozenset(("tone", "structure", "language", "constraint", "formatting"))
# A preference outside the curated vocabulary still needs a stable identity so repeats
# merge, opposites collide and suppression keeps working. The slug is derived from the
# text with the negation stripped, so "不要用 emoji" and "用 emoji" land on one topic and
# can be held against each other as conflicting rules.
OPEN_PREFIX = "open:"
DIRECTIVE_PREFIX = re.compile(
    r"^(?:(?:以后|今后|每次|一律|请|都|就)\s*|"
    r"(?:改写|润色|优化)(?:时|的时候)?\s*(?=请|都|就|不要|不得|禁止|别|勿|不再|不用)|"
    r"(?:from now on|going forward|in future|always|please|when rewriting)\b\s*)+")
NEGATION_PREFIX = re.compile(
    r"^(?:不要|不得|禁止|不再|别|勿|不(?=用)|(?:never|do not|don't|dont|no)\b)\s*")
# Outside a direct leading prohibition, negation can belong to a qualifier, a
# different predicate, or reported speech. Do not guess which one it governs.
UNRESOLVED = re.compile(r"不|不得|禁止|勿|忘记|忘了|[“”「」『』‘’\"\x60]"
                        r"|\b(?:not|never|without|no|don't|dont|avoid|forget|prohibit)\b")
CLAUSE_BREAK = re.compile(r"[,，;；。！？!?\n]|\.(?:\s|$)|\b(?:but|rather than|instead of)\b|而不是")


def human_clauses(text):
    for line in visible_human_lines(text):
        for clause in CLAUSE_BREAK.split(unicodedata.normalize("NFKC", line).casefold()):
            if clause.strip():
                yield clause.strip()


def open_directive(text):
    """A single attributable action and its direction, or no safe interpretation."""
    value = DIRECTIVE_PREFIX.sub("", normalize(text).replace("’", "'"))
    if not value or CLAUSE_BREAK.search(value) or TEMPORARY.search(value):
        return None
    sign = -1 if NEGATION_PREFIX.match(value) else 1
    subject = DIRECTIVE_PREFIX.sub("", NEGATION_PREFIX.sub("", value))
    subject = re.sub(r"(?:\s+please|\s*(?:吧|就行))$", "", subject)
    if not subject or NEGATION_PREFIX.match(subject) or UNRESOLVED.search(subject):
        return None
    # Normalize the narrow equivalent verb form without treating partial word overlap
    # or a different verb on the same object as evidence of the same preference.
    if subject.startswith("使用"):
        subject = "用" + subject[2:]
    subject = re.sub(r"(?<=[\u3400-\u9fff])\s+|\s+(?=[\u3400-\u9fff])", "", subject)
    return subject, sign


def open_topic(text):
    parsed = open_directive(text)
    return OPEN_PREFIX + hashlib.sha1(parsed[0].encode("utf-8")).hexdigest()[:16] if parsed else None


def open_polarity(text):
    parsed = open_directive(text)
    return parsed[1] if parsed else None


def open_evidence(rule_text, quote, expected):
    rule = open_directive(rule_text)
    if not rule or not isinstance(quote, str) or TEMPORARY.search(quote):
        return False
    signs = {parsed[1] for clause in human_clauses(quote)
             if (parsed := open_directive(clause)) and parsed[0] == rule[0]}
    return signs == {expected}


def stored_open_evidence(rule_text, quote, sign, polarity):
    return (open_polarity(rule_text) == sign
            and open_evidence(rule_text, quote, sign if polarity == "support" else -sign))


def open_conflict(preference, request):
    """Test only opposing directions of the same action, even inside mixed feedback."""
    def explicit(text):
        for clause in human_clauses(TEMPORARY.sub("", text)):
            if parsed := open_directive(re.sub(r"^这段\s*(?=就|请|用|不)", "", clause)):
                yield parsed

    current = set(explicit(request))
    return any((subject, -sign) in current for subject, sign in explicit(preference))


def word_tokens(text):
    value = normalize(text)
    latin = set(re.findall(r"[a-z0-9_]{2,}", value))
    han = re.findall(r"[\u3400-\u9fff]", value)
    # Single Han characters are shared by almost any two Chinese sentences, so only
    # bigrams count as real wording overlap.
    return latin | {"".join(han[i:i + 2]) for i in range(len(han) - 1)}


def overlaps(rule_text, quote):
    """A proposal must be substantially carried by the quote it claims to come from.

    Sharing one word is not enough — "表格宽度压到两列" and "用表格比较" share 表格 but ask
    for different things. At least half of the rule's own wording has to appear in the
    quote before the local validator will treat it as evidence.
    """
    rule, quoted = word_tokens(rule_text), word_tokens(quote)
    if not rule or not quoted:
        return False
    return len(rule & quoted) / len(rule) >= .5


# A general expression preference (tone, formatting, language) is about how any answer is
# written; a subject-bound one (constraint, structure) is about a particular thing. The
# gate below decides locally which of the two a request is, without a model call.
WRITING = re.compile(r"(?i)\b(?:write|rewrite|draft|polish|translate|reply|email|summar\w+)\b"
                     r"|写|改写|润色|优化|总结|翻译|回复|邮件|文案|措辞")


def open_relevance(rule_text, polarity, scope_type, draft):
    """Is an open rule relevant to this request, and does it still point the same way?

    Applicability comes from the scope the user granted, never from the rule's category or
    from guessing whether its wording looks technical. A globally scoped preference is
    global — 用自然段而不是列表 is as general as 不要用 emoji — and a project or target
    scoped one is already filtered by the scope keys before this runs. The rule is
    suppressed only when the request talks about the same subject and asks for the other
    direction.
    """
    text = draft or ""
    if open_conflict(rule_text, text):
        return "opposite"
    if scope_type in ("project", "target_ai"):
        return "match"
    return "match" if WRITING.search(text) else "silent"


def rule_identity(topic, polarity, text=None, category=None):
    """Resolve the stored (text, category) for a topic, curated or open."""
    if topic in VOCABULARY:
        return canonical(topic, polarity), VOCABULARY[topic].category
    if (not isinstance(text, str) or not 0 < len(text) <= 160
            or category not in CATEGORIES or not isinstance(topic, str) or not topic.startswith(OPEN_PREFIX)):
        return None, None
    return text, category


def event_scope(row, grant):
    if row["project_id"] or grant["project_id"]:
        return scope("project", row["project_id"] or grant["project_id"])
    if row["target_ai"]:
        return scope("target_ai", row["target_ai"])
    if grant["allow_generalize"]:
        return scope("global")
    if row["scenario_id"]:
        return scope("scenario", row["scenario_id"])
    return None


def event_details(row):
    if row["author_kind"] == "human_verified":
        if row["signal_type"] == "raw_only":
            return ("imported_chat" if row["source_origin"] == "imported_chat" else "raw_input", "user_raw_input")
        if row["signal_type"] == "user_edited" and row["provenance"] == "confirmed_editor":
            return "user_edit", "validated_diff"
        if row["signal_type"] == "regen_feedback":
            return "regen_feedback", "regen_feedback"
        return None
    # Drafts the user handed to the optimizer, or history they attested to. These are real
    # evidence of how the user writes, but nobody verified them, so they stay auxiliary.
    draft = row["draft_author"] if "draft_author" in row.keys() else None
    if draft in DRAFT_AUTHORS and row["signal_type"] == "raw_only":
        return draft, "user_raw_input"
    return None


def behavior_evidence(row):
    """Structural edits that reveal a habit. Always auxiliary: intent was never confirmed."""
    if row["author_kind"] != "human_verified" or row["signal_type"] != "user_edited":
        return ()
    features = json.loads(row["features_json"] or "{}")
    found = []
    for item in features.get("behaviors", ()):
        if not isinstance(item, dict):
            continue
        topic, sign = item.get("topic"), item.get("sign")
        if topic in VOCABULARY and sign in (1, -1) and canonical(topic, sign):
            found.append((topic, sign, (item.get("sample") or "deleted span")[:120]))
    return tuple(found)


# A choice is only ever corroboration: it says what shape the reader preferred when two
# finished cards were side by side, never what they want written in future.
CHOICE_SHAPE = {
    "no_opening_filler": lambda item: not item.get("opening_filler"),
    "no_closing_offer": lambda item: not item.get("closing_offer"),
    "no_lists": lambda item: item.get("lists") == 0,
}


def choice_supports(row):
    """Which existing preference a real pairwise choice is consistent with."""
    if row["signal_type"] not in ("candidate_choice", "unmodified_accept"):
        return ()
    features = json.loads(row["features_json"] or "{}")
    comparison = features.get("comparison") or {}
    if not comparison.get("reliable"):
        return ()
    seen = {item.get("id"): item for item in features.get("candidates", ())}
    chosen = seen.get(comparison.get("selected"))
    others = [seen[key] for key in comparison.get("comparable", ()) if seen.get(key)]
    if not chosen or not others or chosen.get("truncated") or chosen.get("failures"):
        return ()
    found = []
    for topic, test in CHOICE_SHAPE.items():
        if test(chosen) and not any(test(item) for item in others):
            found.append(topic)
    if chosen.get("latin_ratio", 0) > max(item.get("latin_ratio", 0) for item in others):
        found.append("english_terms")
    return tuple(found)


def evidence_grade(row):
    """Only a confirmed author can produce qualified evidence."""
    return "qualified" if row["author_kind"] == "human_verified" else "auxiliary"


def skip_reason(row, grant):
    """Why an event will not become evidence. Kept explicit so the UI can explain it."""
    if not event_details(row):
        return "unverified_author"
    if not grant:
        return "source_grant_revoked"
    if not event_scope(row, grant):
        return "missing_scope"
    if not supported_quotes(row):
        return "insufficient_evidence"
    if not direction_evidence(row):
        return "unsupported_signal"
    return None


def valid_grant(db, row):
    return db.execute("""SELECT * FROM source_grants WHERE namespace=? AND allow_local=1
                         AND revision=? AND (project_id IS NULL OR project_id=?)""",
                      (row["source_namespace"], row["grant_revision"], row["project_id"])).fetchone()


def supported_quotes(row):
    if not event_details(row):
        return ()
    return tuple(json.loads(row["features_json"]).get("excerpts", ()))


def direction_evidence(row):
    signals = [(topic, sign, quote) for quote in supported_quotes(row) for topic, sign in directions(quote)]
    polarities = {}
    for topic, sign, _ in signals:
        polarities.setdefault(topic, set()).add(sign)
    return tuple(item for item in signals if len(polarities[item[0]]) == 1)


def suppressed(db, found_scope, category, topic, polarity, text):
    rows = db.execute("""SELECT topic,polarity,normalized_text FROM suppressed_rules
                         WHERE scope_key=? AND category=? AND withdrawn=0""", (found_scope, category))
    normalized = normalize(text)
    directive = open_directive(text) if topic.startswith(OPEN_PREFIX) else None
    for item in rows:
        if item["normalized_text"] == normalized:
            return True
        if item["polarity"] == polarity and (item["topic"] == topic
                or (directive and item["topic"].startswith(OPEN_PREFIX)
                    and open_directive(item["normalized_text"]) == directive)):
            return True
    return False


def put_rule(db, target, topic, polarity, at, text=None, category=None):
    text, category = rule_identity(topic, polarity, text, category)
    if not text or suppressed(db, target[1], category, topic, polarity, text):
        return None
    if topic.startswith(OPEN_PREFIX):
        existing = db.execute("""SELECT * FROM preference_rules WHERE scope_key=? AND category=?
                                 AND polarity=? AND topic LIKE 'open:%' ORDER BY id""",
                              (target[1], category, polarity))
        directive = open_directive(text)
        for row in existing:
            if directive and open_directive(row["rule_text"]) == directive:
                return row
    db.execute("""INSERT INTO preference_rules(rule_uid,scope_type,scope_key,scenario_id,project_id,target_ai,
                category,rule_text,normalized_text,source,status,topic,polarity,allow_send,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?,'auto','candidate',?,?,1,?,?)
                ON CONFLICT(scope_key,category,normalized_text) DO NOTHING""",
               (uuid4().hex, *target, category, text, normalize(text), topic, polarity, at, at))
    return db.execute("""SELECT * FROM preference_rules WHERE scope_key=? AND category=? AND normalized_text=?""",
                      (target[1], category, normalize(text))).fetchone()


def attach(db, rule_id, event_id, polarity, details, quote, grade="qualified"):
    db.execute("""INSERT INTO rule_evidence(rule_id,event_id,polarity,evidence_type,source_field,source_excerpt,
                evidence_grade) VALUES(?,?,?,?,?,?,?) ON CONFLICT(rule_id,event_id) DO NOTHING""",
               (rule_id, event_id, polarity, *details, quote, grade))


def add_event_evidence(db, row, target, topic, polarity, quote, details, at, text=None, category=None,
                       grade=None, *, rule_id=None):
    grade = grade or evidence_grade(row)
    rule = (put_rule(db, target, topic, polarity, at, text, category) if rule_id is None else
            db.execute("SELECT * FROM preference_rules WHERE id=?", (rule_id,)).fetchone())
    # Counterevidence is attached to the opposing rule even when the new rule is suppressed.
    if topic.startswith(OPEN_PREFIX):
        identity = open_directive(text)
        opposite = [item for item in db.execute(
            """SELECT id,rule_text FROM preference_rules WHERE scope_key=? AND topic LIKE 'open:%'
               AND polarity=? AND source='auto'""", (target[1], -polarity))
                    if identity and open_directive(item["rule_text"]) == (identity[0], -polarity)]
    else:
        opposite = db.execute("""SELECT id FROM preference_rules WHERE scope_key=? AND topic=? AND polarity=?
                                 AND source='auto'""", (target[1], topic, -polarity)).fetchall()
    for other in opposite:
        attach(db, other["id"], row["id"], "contradict", details, quote, grade)
    if rule is None or rule["source"] != "auto":
        return
    attach(db, rule["id"], row["id"], "support", details, quote, grade)
    # Include the opposite's earlier support when this is the first event in the new direction.
    for other in opposite:
        db.execute("""INSERT OR IGNORE INTO rule_evidence SELECT ?,event_id,'contradict',evidence_type,
                      source_field,source_excerpt,evidence_grade FROM rule_evidence WHERE rule_id=? AND polarity='support'""",
                   (rule["id"], other["id"]))


def qualifying_groups(db, rule_id, at, grade="qualified", *, cutoff=None):
    # Older rows remain available for audit. Recheck attribution before counting them.
    return db.execute("""SELECT e.optimization_group_id, min(e.event_date) day,
                         min(CASE WHEN e.event_date IS NOT NULL THEN e.occurred_at END) occurred,
                         max(CASE WHEN e.event_date IS NOT NULL THEN e.occurred_at END) latest,
                         group_concat(DISTINCT r.polarity) polarity
                         FROM rule_evidence r
                         JOIN preference_rules p ON p.id=r.rule_id
                         JOIN optimization_events e ON r.event_id=e.id
                         JOIN source_grants g ON e.source_namespace=g.namespace AND e.grant_revision=g.revision
                         WHERE r.rule_id=? AND r.evidence_grade=? AND g.allow_local=1
                         AND r.evidence_type<>'candidate_choice'
                         AND (p.topic NOT LIKE 'open:%' OR aoi_open_evidence(
                              p.rule_text,r.source_excerpt,p.polarity,r.polarity))
                         AND (? IS NULL OR e.imported_at>=?)
                         AND (e.timestamp_quality='unknown' OR e.occurred_at<=?)
                         GROUP BY e.optimization_group_id""", (rule_id, grade, cutoff, cutoff, at)).fetchall()


def govern(db, at=None):
    at = at or now()
    recent = (datetime.fromisoformat(at)-timedelta(days=30)).isoformat()
    for rule in db.execute("SELECT * FROM preference_rules WHERE source='auto' AND is_pinned=0").fetchall():
        groups = qualifying_groups(db, rule["id"], at)
        weak_groups = qualifying_groups(db, rule["id"], at, "auxiliary")
        since = rule["updated_at"] if rule["status"] == "deprecated" else ""
        support = [g for g in groups if g["polarity"] == "support" and g["occurred"] and g["occurred"] > since]
        oppose = [g for g in groups if g["polarity"] == "contradict" and (not g["latest"] or g["latest"] >= recent)]
        weak_support = [g for g in weak_groups if g["polarity"] == "support" and g["occurred"] and g["occurred"] > since]
        weak_oppose = [g for g in weak_groups if g["polarity"] == "contradict"
                       and (not g["latest"] or g["latest"] >= recent)]
        mixed = any("," in g["polarity"] and (not g["latest"] or g["latest"] >= recent) for g in groups)
        blocked = suppressed(db, rule["scope_key"], rule["category"], rule["topic"], rule["polarity"], rule["rule_text"])
        manual = db.execute("""SELECT 1 FROM preference_rules WHERE topic=? AND polarity<>?
                              AND status='active' AND user_paused=0 AND (source='manual' OR is_pinned=1)
                              AND scope_key IN ('global',?)""",
                            (rule["topic"], rule["polarity"], rule["scope_key"])).fetchone()
        # Auxiliary counter-evidence is too weak to deprecate a rule and must never
        # outvote a manual or pinned one, but it still has to block promotion: otherwise a
        # habit learned from edits would quietly ignore the user's later correction.
        auxiliary_conflict = len(weak_oppose) >= 2 and len({g["day"] for g in weak_oppose}) >= 2
        hold = bool(oppose or mixed or blocked or manual or auxiliary_conflict)
        status, activation = rule["status"], rule["activated_at"]
        # Qualified evidence (a confirmed author) can promote on its own. Auxiliary
        # evidence — drafts the user handed over, attested history — has to clear a
        # higher bar so unattended text cannot quietly define a long-term preference.
        eligible = len(support) >= 3 and len({g["day"] for g in support}) >= 2
        if not eligible:
            eligible = len(weak_support) >= 5 and len({g["day"] for g in weak_support}) >= 3
        if status == "active":
            post_activation = [g for g in oppose if activation and g["occurred"] and g["occurred"] > activation]
            if len(post_activation) >= 2 and len({g["day"] for g in post_activation}) >= 2:
                status = "deprecated"
            elif not eligible and not hold:
                status = "candidate"
        elif eligible and not hold and not rule["user_paused"]:
            status, activation = "active", at
        if (status, int(hold)) != (rule["status"], rule["conflict_hold"]):
            changed_at = rule["updated_at"] if status == "deprecated" and rule["status"] == "deprecated" else at
            db.execute("""UPDATE preference_rules SET status=?,activated_at=?,conflict_hold=?,
                          updated_at=?,version=version+1 WHERE id=?""",
                       (status, activation, hold, changed_at, rule["id"]))


def learn(store, *, at=None, limit=80):
    at = at or now()
    with store.write() as db:
        policy = db.execute("SELECT enabled,learn FROM aoi_meta WHERE id=1").fetchone()
        if not (policy["enabled"] and policy["learn"]):
            return 0
        rows = db.execute("""SELECT * FROM optimization_events WHERE local_status='pending'
                             AND (occurred_at IS NULL OR timestamp_quality='unknown' OR occurred_at<=?)
                             ORDER BY id LIMIT ?""", (at, min(200,max(1,limit)))).fetchall()
        for row in rows:
            details, grant = event_details(row), valid_grant(db, row)
            target = event_scope(row, grant) if grant else None
            if target and row["signal_type"] in ("candidate_choice", "unmodified_accept"):
                for topic in choice_supports(row):
                    for rule in db.execute("""SELECT id FROM preference_rules
                                              WHERE topic=? AND scope_key=? AND source='auto'""",
                                           (topic, target[1])).fetchall():
                        attach(db, rule["id"], row["id"], "support",
                               ("candidate_choice", "candidates_json"), "pairwise choice", "auxiliary")
            behaviours = behavior_evidence(row) if details else ()
            if details and target:
                for topic, sign, quote in direction_evidence(row):
                    add_event_evidence(db, row, target, topic, sign, quote, details, at)
                for topic, sign, quote in behaviours:
                    add_event_evidence(db, row, target, topic, sign, quote,
                                       ("deleted_ai_span", "ai_selected_output"), at, grade="auxiliary")
            reason = None if (details and target and (direction_evidence(row) or behaviours)) else skip_reason(row, grant)
            if details and target and not reason:
                db.execute("UPDATE optimization_events SET local_status='done',skip_reason=NULL WHERE id=?",
                           (row["id"],))
            else:
                db.execute("UPDATE optimization_events SET local_status='skipped',skip_reason=? WHERE id=?",
                           (reason or "unsupported_signal", row["id"]))
        govern(db, at)
        if rows:
            db.execute("UPDATE aoi_meta SET last_learned=? WHERE id=1", (at,))
        return len(rows)


def forget(store, identity, *, suppress=True):
    with store.write() as db:
        row = db.execute("SELECT * FROM preference_rules WHERE id=?", (identity,)).fetchone()
        if row is None:
            return False
        if suppress:
            columns = ("scope_type","scope_key","scenario_id","project_id","target_ai","category",
                       "normalized_text","topic","polarity")
            db.execute("""INSERT INTO suppressed_rules(id,scope_type,scope_key,scenario_id,project_id,target_ai,
                           category,normalized_text,topic,polarity,reason_code,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,'user',?)
                           ON CONFLICT(scope_key,category,normalized_text) DO UPDATE SET withdrawn=0""",
                       (uuid4().hex, *(row[key] for key in columns), now()))
        db.execute("DELETE FROM preference_rules WHERE id=?", (identity,))
        db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        return True


def remove_source(store, namespace):
    with store.write() as db:
        jobs = db.execute("""SELECT DISTINCT j.id,j.status FROM learning_jobs j
                             JOIN learning_job_events m ON m.job_id=j.id JOIN optimization_events e ON e.id=m.event_id
                             WHERE j.status IN ('claimed','sending') AND e.source_namespace=?""",(namespace,)).fetchall()
        for job in jobs:
            in_flight = job["status"] == "sending"
            db.execute("""UPDATE learning_jobs SET status=?,error_code='source_revoked',finished_at=? WHERE id=?""",
                       ("uncertain" if in_flight else "cancelled",now(),job["id"]))
            db.execute("""UPDATE optimization_events SET distill_status=?,claimed_job_id=NULL WHERE claimed_job_id=?""",
                       ("quarantined" if in_flight else "pending",job["id"]))
        if namespace == LIVE:
            # Keep a disabled grant row so the evidence worker's live-source bootstrap
            # (INSERT OR IGNORE) cannot silently re-authorize a revoked live source and
            # resume learning. The events still go away with the revocation.
            db.execute("DELETE FROM optimization_events WHERE source_namespace=?", (namespace,))
            db.execute("""UPDATE source_grants SET allow_local=0,allow_cloud=0,allow_generalize=0,
                          revision=revision+1 WHERE namespace=?""", (namespace,))
        else:
            db.execute("DELETE FROM source_grants WHERE namespace=?", (namespace,))
        db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        govern(db)
