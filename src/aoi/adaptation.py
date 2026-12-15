"""Deterministic, scoped, revocable augmentation for ordinary optimization."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import re
import sqlite3
from uuid import uuid4

from .evidence import PRIVATE, UNTRUSTED
from .learning import OPEN_PREFIX, TEMPORARY, directions, open_conflict, open_relevance, open_topic, qualifying_groups, suppressed
from .store import checksum, json_text, now, scope


COMPILER = "aoi-1"
BYTE_LIMIT = 1900
KEYWORDS = {
    "english_terms": r"\b(?:api|code|technical|English|function|SDK|terms|terminology|debug|JSON|SQLite)\b"
                     r"|代码|技术|术语|中英|英文|接口|函数|调试",
    "conclusion_first": r"\b(?:explain|compare|summari[sz]e|report|describe|steps?|review)\b"
                        r"|解释|比较|总结|报告|描述|结论|步骤|审查",
    "natural_tone": r"\b(?:write|rewrite|tone|message|email|letter|draft)\b|写|改写|语气|措辞|邮件|回复",
    "conciseness": r"\b(?:explain|write|summary|summari[sz]e|draft|rewrite|brief)\b|解释|写|总结|改写|简洁",
    "scope_discipline": r"\b(?:implement|change|edit|modify|plan|code|requirements)\b|实现|修改|改动|边界|需求|代码",
    "paragraphs": r"\b(?:write|draft|article|report|paragraphs)\b|写|报告|段落|文章",
    # Behaviour rules describe how every answer should be shaped, so any non-empty
    # draft is relevant. Without an entry here the keyword gate drops them.
    "no_opening_filler": r".",
    "no_closing_offer": r".",
    "no_headings": r".",
    "no_lists": r".",
}
SAFE_EXAMPLE = {
    "conclusion": ("Explain the approach.", "Give the conclusion first, then explain the steps.", "explain 解释 结论"),
    "terms": ("Clarify these technical terms.", "Explain the terms and keep their English names.", "technical terms 技术 术语"),
    "concise": ("Rewrite this message.", "State the request in one concise sentence.", "rewrite message 改写 简洁"),
}

EXAMPLE_TOPICS = {"conclusion":"conclusion_first","terms":"english_terms","concise":"conciseness"}


@dataclass(frozen=True)
class Item:
    identity: int
    version: int
    text: str
    output: str = ""
    topic: str = ""
    polarity: int = 1


@dataclass(frozen=True)
class Snapshot:
    revision: int
    scenario: str
    project: str | None
    target: str | None
    rules: tuple[Item, ...]
    examples: tuple[Item, ...]

    @property
    def content(self):
        result = {"preferences":[item.text for item in self.rules]}
        if self.examples:
            result["writing_examples"] = [{"draft":item.text,"rewrite":item.output} for item in self.examples]
        return json_text(result)

    @property
    def identity(self):
        return checksum(COMPILER, self.content, [(i.identity,i.version) for i in self.rules],
                        [(i.identity,i.version) for i in self.examples])


def respect_feedback(snapshot, feedback):
    if not snapshot or not feedback:
        return snapshot
    current = dict(directions(TEMPORARY.sub("",feedback)))
    def allowed(item):
        return (current.get(item.topic,item.polarity) == item.polarity
                and not open_conflict(item.output or item.text, feedback))

    rules = tuple(item for item in snapshot.rules if allowed(item))
    examples = tuple(item for item in snapshot.examples if allowed(item))
    return replace(snapshot,rules=rules,examples=examples) if rules or examples else None


def keys_for(scenario, project, target):
    keys = []
    if project:
        keys.append(scope("project",project)[1])
    if target:
        keys.append(scope("target_ai",target)[1])
    keys.extend((scope("scenario",scenario)[1],"global"))
    return keys


def eligible_rule(db, row, policy, at):
    if (row["status"] != "active" or not row["allow_send"] or row["user_paused"] or row["conflict_hold"]
            or PRIVATE.search(row["rule_text"]) or UNTRUSTED.search(row["rule_text"])):
        return False
    if suppressed(db,row["scope_key"],row["category"],row["topic"],row["polarity"],row["rule_text"]):
        return False
    if row["source"] == "manual":
        return True
    cutoff = (datetime.fromisoformat(at)-timedelta(days=policy["retain_days"])).isoformat()
    qualified = [g for g in qualifying_groups(db, row["id"], at, cutoff=cutoff)
                 if g["polarity"] == "support" and g["day"]]
    if len(qualified) >= 3 and len({item["day"] for item in qualified}) >= 2:
        return True
    # A rule learned purely from repeated edits has auxiliary evidence only. Once it has
    # earned activation on the auxiliary bar it must actually reach the next request,
    # otherwise the whole edit-learning path would be inert.
    auxiliary = [g for g in qualifying_groups(db, row["id"], at, "auxiliary", cutoff=cutoff)
                 if g["polarity"] == "support" and g["day"]]
    return len(auxiliary) >= 5 and len({item["day"] for item in auxiliary}) >= 3


def eligible_example(db, row, policy, at):
    if not policy["external_examples"] or row["disabled"] or not row["allow_external_send"] or row["expires_at"]<=at:
        return False
    if row["event_id"] is None:
        return bool(row["curated_source"])
    cutoff = (datetime.fromisoformat(at)-timedelta(days=policy["retain_days"])).isoformat()
    return db.execute("""SELECT 1 FROM optimization_events e JOIN source_grants g
                         ON e.source_namespace=g.namespace AND e.grant_revision=g.revision
                         WHERE e.id=? AND g.allow_local=1 AND e.signal_type='user_edited'
                         AND e.author_kind='human_verified' AND e.provenance='confirmed_editor'
                         AND e.imported_at>=? AND e.content_version=?""",
                      (row["event_id"],cutoff,row["auth_revision"])).fetchone() is not None


def query_terms(draft):
    terms = re.findall(r"[a-zA-Z][a-zA-Z0-9_-]{2,36}|[\u3400-\u9fff]{1,10}",draft.casefold())
    # Short Chinese tags remain discoverable when the input contains no spaces.
    han = [term[i:i+2] for term in terms if re.match(r"[\u3400-\u9fff]",term) for i in range(len(term)-1)]
    return tuple(dict.fromkeys(terms+han))[:36]


def matching_examples(db, keys, draft, at, policy, fts=True, project=None, target=None):
    terms = query_terms(draft)
    if not terms or not policy["external_examples"]:
        return []
    placeholders = ",".join("?" for _ in keys)
    condition = f"f.scope_key IN ({placeholders}) AND f.disabled=0 AND f.allow_external_send=1 AND f.expires_at>?"
    values = [*keys,at]
    ids = set()
    long_terms = [term for term in terms if len(term)>=3]
    if long_terms and fts:
        match = " OR ".join('"' + term.replace('"','""') + '"' for term in long_terms)
        try:
            ids.update(row[0] for row in db.execute(
                f"""SELECT f.id FROM few_shot_fts JOIN few_shot_examples f ON f.id=few_shot_fts.rowid
                    WHERE {condition} AND few_shot_fts MATCH ?""", (*values,match)))
        except sqlite3.OperationalError:
            pass
    contains = " OR ".join("instr(lower(f.search_text),?)>0" for _ in terms)
    source = (", e.project_id AS source_project, e.target_ai AS source_target"
              " FROM few_shot_examples f LEFT JOIN optimization_events e ON e.id=f.event_id")
    rows = db.execute(f"SELECT f.*{source} WHERE {condition} AND ({contains})",
                      (*values,*terms)).fetchall()
    # A scenario example was authorized for the whole scenario, but the words in it may
    # still belong to one project. Never carry that project's material into another.
    kept = []
    for row in rows:
        if not eligible_example(db,row,policy,at):
            continue
        # A project request may only use material from that same project: an unscoped
        # example is not a wildcard, it is a different scope.
        if project and row["source_project"] != project:
            continue
        if target and row["source_target"] not in (None, target):
            continue
        kept.append(row)
    ranked = sorted(kept, key=lambda row:(keys.index(row["scope_key"]),row["id"] not in ids,row["id"]))
    # One example per distinct content; several scopes can hold the same remembered pair.
    seen, unique = set(), []
    for row in ranked:
        if row["content_hash"] in seen:
            continue
        seen.add(row["content_hash"])
        unique.append(row)
    return unique


def compile_snapshot(store, draft, scenario, project=None, target=None, *, at=None, examples=True,
                     confirmed_style=False):
    if not store.path.is_file():
        return None
    at = at or now()
    try:
        with store.read() as db:
            db.execute("BEGIN")
            policy = db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone()
            if not policy or not (policy["enabled"] and policy["apply"]):
                return None
            if confirmed_style:
                if not policy["learn"]:
                    return None
                target = None
                keys = [scope("project", project)[1]] if project else keys_for(scenario, None, None)
            else:
                target = target if target is not None else policy["target_ai"]
                keys = keys_for(scenario,project,target)
            bindings = ",".join("?" for _ in keys)
            rows = db.execute(f"""SELECT * FROM preference_rules WHERE scope_key IN ({bindings})
                                  AND status='active' AND allow_send=1 AND conflict_hold=0 AND user_paused=0""",keys)
            def topic_of(row):
                if row["topic"] == "manual":
                    return row["normalized_text"]
                if row["topic"].startswith(OPEN_PREFIX):
                    return open_topic(row["rule_text"]) or row["topic"]
                return row["topic"]

            holds = {topic_of(row) for row in db.execute(
                f"""SELECT topic,rule_text,normalized_text FROM preference_rules
                    WHERE scope_key IN ({bindings}) AND conflict_hold=1""",keys)}
            current = dict(directions(TEMPORARY.sub("",draft)))

            def relevant(row):
                if confirmed_style and (row["source"] != "manual" or row["category"] == "constraint"):
                    return False
                if row["source"] == "manual":
                    return not open_conflict(row["rule_text"], draft)
                if row["topic"] in KEYWORDS:
                    return bool(re.search(KEYWORDS[row["topic"]], draft, re.I))
                # A topic outside the curated table is decided locally from its own words.
                return open_relevance(row["rule_text"], row["polarity"], row["scope_type"], draft) == "match"

            candidates = sorted((row for row in rows if
                                 relevant(row)
                                 and (row["source"]=="manual" or topic_of(row) not in holds)
                                 and current.get(row["topic"],row["polarity"])==row["polarity"]
                                 and eligible_rule(db,row,policy,at)),
                                key=lambda row:(not row["is_pinned"],row["source"]!="manual",
                                                keys.index(row["scope_key"]),row["id"]))
            rules, shots, used = [], [], set()
            def fits(memory, examples):
                return len(Snapshot(policy["revision"],scenario,project,target,tuple(memory),tuple(examples))
                           .content.encode("utf-8"))<=BYTE_LIMIT
            for row in candidates:
                topic = topic_of(row)
                if topic in used:
                    continue
                item = Item(row["id"],row["version"],row["rule_text"],topic=row["topic"],polarity=row["polarity"])
                if fits([*rules,item],shots):
                    rules.append(item); used.add(topic)
                if len(rules)==5:
                    break
            if examples and not confirmed_style:
                for row in matching_examples(db,keys,draft,at,policy,store.fts,project,target):
                    tag = row["edited_delta_summary"]
                    # A personal example is a real remembered pair, not a curated template;
                    # its relevance is already decided by the lexical match, so it has no
                    # topic entry to gate on. Curated ones still go through the gate.
                    topic = ""
                    if open_conflict(row["ideal_output"], draft):
                        continue
                    if tag != "personal":
                        topic = EXAMPLE_TOPICS.get(tag)
                        if topic is None or topic in holds or current.get(topic,1) != 1:
                            continue
                    item = Item(row["id"],row["version"],row["user_raw_input"],row["ideal_output"],topic)
                    if fits(rules,[*shots,item]):
                        shots.append(item)
                    if len(shots)==2:
                        break
            if rules or shots:
                return Snapshot(policy["revision"],scenario,project,target,tuple(rules),tuple(shots))
    except (OSError,ValueError,IndexError,sqlite3.Error):
        pass
    return None


def valid_snapshot(store, snapshot, *, at=None, confirmed_style=False):
    at = at or now()
    try:
        with store.read() as db:
            db.execute("BEGIN")
            policy = db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone()
            if (not policy or not (policy["enabled"] and policy["apply"]) or policy["revision"]!=snapshot.revision
                    or (confirmed_style and (not policy["learn"] or snapshot.examples))):
                return False
            if confirmed_style:
                keys = ([scope("project", snapshot.project)[1]] if snapshot.project
                        else keys_for(snapshot.scenario, None, None))
            else:
                keys = keys_for(snapshot.scenario,snapshot.project,snapshot.target)
            for items, table, evaluator in ((snapshot.rules,"preference_rules",eligible_rule),
                                            (snapshot.examples,"few_shot_examples",eligible_example)):
                for item in items:
                    row = db.execute(f"SELECT * FROM {table} WHERE id=? AND version=?",
                                     (item.identity,item.version)).fetchone()
                    if not row or row["scope_key"] not in keys or not evaluator(db,row,policy,at):
                        return False
                    if confirmed_style and (row["source"] != "manual" or row["category"] == "constraint"):
                        return False
            return True
    except (OSError,ValueError,IndexError,sqlite3.Error):
        return False


PERSONAL_MIN_CHARS = 8


def personal_key(event_id, content_hash):
    return "personal:" + checksum(str(event_id), content_hash)[:32]


def personal_candidates(db, *, at, limit=8):
    """Verified edits that can still become a personal style example."""
    rows = db.execute("""SELECT e.id, e.user_raw_input, e.user_final_text, e.ai_selected_output,
                                e.project_id, e.target_ai, e.scenario_id, e.content_version, e.imported_at
                         FROM optimization_events e
                         JOIN source_grants g ON g.namespace=e.source_namespace
                              AND g.revision=e.grant_revision
                         WHERE e.signal_type='user_edited' AND e.author_kind='human_verified'
                           AND e.provenance='confirmed_editor' AND g.allow_local=1
                         ORDER BY e.id DESC LIMIT ?""", (max(1, min(64, limit * 4)),)).fetchall()
    found = []
    for row in rows:
        draft = (row["user_raw_input"] or row["ai_selected_output"] or "").strip()
        final = (row["user_final_text"] or "").strip()
        if len(draft) < PERSONAL_MIN_CHARS or len(final) < PERSONAL_MIN_CHARS or draft == final:
            continue
        if PRIVATE.search(draft) or PRIVATE.search(final) or UNTRUSTED.search(draft) or UNTRUSTED.search(final):
            continue
        found.append(row)
        if len(found) >= limit:
            break
    return tuple(found)


def personal_scope(row):
    """A personal example inherits exactly the scope of the edit it came from."""
    if row["project_id"]:
        return scope("project", row["project_id"])
    if row["target_ai"]:
        return scope("target_ai", row["target_ai"])
    scenario = row["scenario_id"] or "development"
    return scope("scenario", scenario)


def discover_personal(store, *, permit=None, limit=4, days=90):
    """Turn qualifying verified edits into personal examples, at most once each."""
    created = []
    with store.write() as db:
        policy = db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone()
        if not policy or not policy["enabled"] or not policy["personal_examples"]:
            return ()
        at = now()
        if permit is None:
            permit = bool(policy["personal_send"]) if "personal_send" in policy.keys() else False
        for row in personal_candidates(db, at=at, limit=limit):
            draft = (row["user_raw_input"] or row["ai_selected_output"]).strip()
            final = row["user_final_text"].strip()
            content = checksum(draft, final, "personal")
            key = personal_key(row["id"], content)
            if db.execute("SELECT 1 FROM example_tombstones WHERE content_key=?", (key,)).fetchone():
                continue
            existing = db.execute("SELECT disabled FROM few_shot_examples WHERE example_uid=?",
                                  (key,)).fetchone()
            if existing or db.execute("SELECT 1 FROM example_tombstones WHERE content_key=?",
                                      (key,)).fetchone():
                continue
            scope_target = personal_scope(row)
            expiry = (datetime.fromisoformat(at) + timedelta(days=days)).isoformat()
            db.execute("""INSERT INTO few_shot_examples(example_uid,event_id,curated_source,scope_type,scope_key,
                          scenario_id,project_id,target_ai,author_kind,user_raw_input,ideal_output,
                          edited_delta_summary,search_text,content_hash,allow_external_send,auth_revision,
                          expires_at)
                          VALUES(?,?,NULL,?,?,?,?,?,'human_verified',?,?,'personal',?,?,?,?,?)""",
                       (key, row["id"], *scope_target, draft, final,
                        (draft + " " + final)[:2000], content, permit,
                        row["content_version"], expiry))
            created.append(key)
        if created:
            db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
    return tuple(created)


def add_example(store, template, target, *, permit=False, event_id=None, days=90):
    raw, ideal, tags = SAFE_EXAMPLE[template]
    if type(permit) is not bool or type(days) is not int or not 7<=days<=365:
        raise ValueError("example_permissions")
    with store.write() as db:
        version = 1
        source = "curated:"+uuid4().hex if event_id is None else None
        search_tags = tags
        if event_id is not None:
            event = db.execute("""SELECT * FROM optimization_events WHERE id=? AND signal_type='user_edited'
                                  AND author_kind='human_verified' AND provenance='confirmed_editor'""",(event_id,)).fetchone()
            authorized = event and (target[0]=="project" and event["project_id"]==target[3]
                                    or target[0]=="target_ai" and event["target_ai"]==target[4] and not event["project_id"]
                                    or target[0]=="scenario" and event["scenario_id"]==target[2]
                                    and not (event["target_ai"] or event["project_id"]))
            if not authorized:
                raise ValueError("example_scope")
            version = event["content_version"]
            # A style example is only useful if it is the user's own text. The curated
            # template stays as a fallback for retained-nothing events, but a verified
            # edit carries the real draft and the real correction.
            raw = event["user_raw_input"] or event["ai_selected_output"]
            ideal = event["user_final_text"]
            if not raw or not ideal:
                # No real paired text: refuse. The curated template is a separate cold
                # start reference and must never stand in for a personal example.
                raise ValueError("example_no_text")
            if PRIVATE.search(raw) or PRIVATE.search(ideal) or UNTRUSTED.search(raw) or UNTRUSTED.search(ideal):
                raise ValueError("example_private")
            if raw.strip() == ideal.strip() or len(raw.strip()) < 8:
                raise ValueError("example_uninformative")
            # Search over both the real text and the curated tags: the tags carry the
            # Chinese vocabulary a future draft is likely to use, the text carries this
            # user's own words.
            search_tags = (str(raw) + " " + str(tags))[:2000]
        uid = personal_key(event_id, checksum(raw, ideal, template)) if event_id is not None else uuid4().hex
        expiry = (datetime.fromisoformat(now())+timedelta(days=days)).isoformat()
        db.execute("""INSERT INTO few_shot_examples(example_uid,event_id,curated_source,scope_type,scope_key,
                      scenario_id,project_id,target_ai,author_kind,user_raw_input,ideal_output,edited_delta_summary,
                      search_text,content_hash,allow_external_send,auth_revision,expires_at)
                      VALUES(?,?,?,?,?,?,?,?,'human_verified',?,?,?,?,?,?,?,?)""",
                   (uid,event_id,source,*target,raw,ideal,template,search_tags,
                    checksum(raw,ideal,template),permit,version,expiry))
        db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        return uid
