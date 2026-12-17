"""Local, explicitly reviewed impressions. Only approved style IDs can leave this module."""

import json
import re
import unicodedata
from uuid import uuid4

from . import portrait
from .store import checksum, json_text, now


SOURCES = ("chatgpt", "claude")
FIELDS = (*portrait.FIELDS, "style")
PASTE_LIMIT = 6000
ROW_LIMIT = 200
BATCH_LIMIT = 24
SCOPE_LIMIT = 80
PROFILE_LIMIT = 400

HEADINGS = {
    "identity": ("身份", "自述", "身份印象", "identity", "self-description", "about me"),
    "domain": ("领域", "常用领域", "工作领域", "domain", "domains", "areas of work"),
    "goal": ("长期工作", "目标", "长期工作与目标", "长期目标", "goals", "goal", "ongoing work", "ongoing work and goals"),
    "avoid": ("想避免的事", "避免事项", "边界", "avoid", "avoidances", "boundaries", "things to avoid"),
    "style": ("表达习惯", "表达风格", "发言习惯", "风格", "writing style", "style", "expression traits", "communication style"),
    "preference": ("长期偏好", "偏好", "long-term preferences", "preferences", "other impressions"),
}
SECTION_KEYS = {heading.casefold(): field for field, headings in HEADINGS.items() for heading in headings}
LIST_PREFIX = re.compile(r"^(?:[-+*•·]\s+|\(?\d{1,2}[.)、）]\s*)")
FENCE = re.compile(r"^(?:\x60{3}|~~~)")
MARKUP_START = re.compile(r"(?i)<(script|style|iframe|system|assistant|tool)\b")
ROLE_OR_MARKUP = re.compile(
    r"(?i)<[^>\n]*>|&(?:lt|gt|#x0*3c|#0*60);|\]\s*\(|"
    r"(?:^|\s)(?:user|assistant|developer|tool|system(?: prompt)?|系统消息|用户|助手)\s*[:：]|"
    r"(?:^|\s)(?:\w+://|@[A-Z0-9_]{2,})|\b(?:ssh-rsa|ssh-ed25519)\b|"
    r"^(?:you are now|act as (?:an? |the )|run (?:this|the) command|你现在是|执行(?:以下|此)命令)|"
    r"(?:\x60{3}|~~~|BEGIN [A-Z ]*PRIVATE KEY|END [A-Z ]*PRIVATE KEY)"
)
PERSONAL_DETAILS = re.compile(
    r"(?i)\b(?:full name|legal name|real name|named|my name is|date of birth|birth ?date|"
    r"postal code|street address|contact details|e-?mail(?: address)?)\b|"
    r"真实姓名|真实名字|出生日期|出生于|邮政编码|电子邮箱|电子邮件地址|联系方式|"
    r"\b\d{1,6}\s+(?:[A-Z0-9-]+\s+){0,4}(?:street|avenue|lane|boulevard|road|drive|court)\b|"
    r"(?:省|市|区|县).{0,18}(?:路|街|号楼).{0,5}\d+\s*(?:号|栋|室)"
)
STYLE_HINT = re.compile(r"(?i)\b(?:writ(?:ing|es)|tone|phrasing|sentences|wording|concise|register|compact)\b|"
                        r"措辞|口吻|语气|文风|句式|字句|表达|简洁|简明")
SENTENCES = re.compile(r"(?<=[。！？])\s*|(?<=[.!?])\s+(?=[A-Z])")


def question(source, chinese):
    if source not in SOURCES:
        raise ValueError("impression_input")
    product = "ChatGPT" if source == "chatgpt" else "Claude"
    if chinese:
        return (f"{product}，仅从你已看到的对话总结你对我的长期印象。"
                "你观察到哪些身份或角色、常用领域、长期工作与目标、想避免的事和表达习惯？\n"
                "按“身份”“领域”“长期工作与目标”“想避免的事”“表达习惯”分组，每行写一条简短观察。"
                "没有依据就跳过，不把推测写成事实，不引用原始对话，不写真实姓名、联系信息、地址、账号、密钥或其他敏感信息。")
    return (f"{product}, based only on the conversations you have already seen, what lasting patterns have you noticed "
            "in my roles, areas of work, ongoing goals, boundaries, and writing style?\n"
            "Group them under Identity, Areas of work, Ongoing work and goals, Things to avoid, and Writing style. "
            "Use one short observation per line. Skip uncertain details, do not quote conversations, and leave out full names, "
            "contact information, addresses, account details, credentials, and other sensitive information.")


def checked_text(text, *, limit=ROW_LIMIT):
    if not isinstance(text, str) or not 0 < len(text.strip()) <= limit \
            or any(unicodedata.category(ch).startswith("C") or ch in "\n\r" for ch in text):
        raise ValueError("impression_input")
    text = text.strip()
    checked = unicodedata.normalize("NFKC", text)
    if portrait.unsafe(checked) or ROLE_OR_MARKUP.search(checked) or PERSONAL_DETAILS.search(checked):
        raise ValueError("impression_private")
    if not any(ch.isalpha() for ch in checked):
        raise ValueError("impression_input")
    return text


def impression_key(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return checksum(" ".join(re.findall(r"[^\W_]+", normalized)))


def section(line):
    """Recognize Markdown headings and optional same-line text."""
    candidate = re.sub(r"^#{1,6}\s*", "", line).strip("*#_ ")
    head, separator, remainder = candidate.partition("：" if "：" in candidate else ":")
    field = SECTION_KEYS.get(head.strip("*#_ ").casefold())
    if field:
        return field, remainder.strip() if separator else ""
    return None, line


def preview(text):
    if not isinstance(text, str) or not text.strip() or len(text) > PASTE_LIMIT:
        raise ValueError("impression_input")
    field, fenced, private_block, markup_block = None, "", False, ""
    rows, seen, blocked = [], set(), 0
    for individual in text.split("\n"):
        line = individual.removesuffix("\r").strip(" \t")
        if not line or re.fullmatch(r"[-*_]{3,}", line):
            continue
        if private_block or re.match(r"(?i)^-+BEGIN .+PRIVATE KEY", line):
            private_block = not bool(re.match(r"(?i)^-+END .+PRIVATE KEY", line))
            blocked += 1
            continue
        opening = MARKUP_START.search(line)
        if markup_block or opening:
            markup_block = markup_block or opening[1].lower()
            if re.search(rf"(?i)</{markup_block}\s*>", line):
                markup_block = ""
            blocked += 1
            continue
        if fenced:
            if line.startswith(fenced):
                fenced = ""
            blocked += 1
            continue
        if FENCE.match(line):
            fenced = line[:3]
            blocked += 1
            continue
        line = LIST_PREFIX.sub("", line).strip()
        next_field, line = section(line)
        if next_field:
            field = next_field
        elif line.startswith("#"):
            field = None
            continue
        if not line:
            continue
        try:
            # Check privacy before splitting, so punctuation cannot break up
            # private text into fragments that would otherwise be saved.
            checked_text(line, limit=PASTE_LIMIT)
        except ValueError:
            blocked += 1
            continue
        proposals = SENTENCES.split(line) if not field else [line]
        for proposal in proposals:
            try:
                safe = checked_text(proposal)
            except ValueError:
                blocked += 1
                continue
            key = impression_key(safe)
            if key not in seen:
                seen.add(key)
                category = field or ("style" if STYLE_HINT.search(safe) else "preference")
                rows.append(dict(id=str(len(rows) + 1), field=category, text=safe))
    if len(rows) > BATCH_LIMIT:
        raise ValueError("impression_input")
    if not rows:
        raise ValueError("impression_private" if blocked else "impression_input")
    return rows, blocked


def verify_revision(db, revision):
    if db.execute("SELECT portrait_revision FROM portrait_policy WHERE id=1").fetchone()[0] != revision:
        raise ValueError("impression_stale")


def import_rows(store, scope, revision, source, rows, *, current):
    portrait.verify_scope(scope)
    if source not in SOURCES or not 1 <= len(rows) <= BATCH_LIMIT:
        raise ValueError("impression_input")
    data = [(row["field"], checked_text(row["text"])) for row in rows]
    if any(field not in FIELDS for field, _text in data):
        raise ValueError("impression_input")
    with store.write() as db:
        if not current():
            raise ValueError("impression_stale")
        verify_revision(db, revision)
        total = db.execute("SELECT count(*) FROM portrait_impressions").fetchone()[0]
        scoped = db.execute("SELECT count(*) FROM portrait_impressions WHERE scope=?", (scope,)).fetchone()[0]
        changed = False
        for field, text in data:
            key = impression_key(text)
            previous = db.execute("SELECT id,sources FROM portrait_impressions WHERE scope=? AND fingerprint=?",
                                  (scope, key)).fetchone()
            date = now()
            if previous is None:
                if scoped >= SCOPE_LIMIT or total >= PROFILE_LIMIT:
                    raise ValueError("impression_limit")
                db.execute("INSERT INTO portrait_impressions(id,scope,field,text,fingerprint,sources) VALUES(?,?,?,?,?,?)",
                           (uuid4().hex, scope, field, text, key, json_text({source: date})))
                scoped += 1
                total += 1
            else:
                sources = json.loads(previous["sources"])
                if source in sources:
                    continue
                sources[source] = date
                db.execute("UPDATE portrait_impressions SET sources=? WHERE id=?", (json_text(sources), previous["id"]))
            changed = True
        if changed:
            portrait.bump(db)


def update(store, scope, revision, uid, operation, *, current, text=None, field=None, style=None):
    portrait.verify_scope(scope)
    with store.write() as db:
        if not current():
            raise ValueError("impression_stale")
        verify_revision(db, revision)
        row = db.execute("SELECT * FROM portrait_impressions WHERE id=? AND scope=?", (uid, scope)).fetchone()
        if row is None:
            raise ValueError("impression_stale")
        arguments = (uid, scope)
        if operation == "edit":
            safe = checked_text(text)
            if field not in FIELDS:
                raise ValueError("impression_input")
            key = impression_key(safe)
            if row["text"] == safe and row["field"] == field:
                return
            if db.execute("SELECT 1 FROM portrait_impressions WHERE scope=? AND fingerprint=? AND id<>?",
                          (scope, key, uid)).fetchone():
                raise ValueError("impression_duplicate")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("UPDATE portrait_impressions SET text=?,field=?,fingerprint=?,confirmed=0,style=NULL "
                       "WHERE id=? AND scope=?", (safe, field, key, *arguments))
        elif operation == "forget":
            db.execute("PRAGMA secure_delete=ON")
            db.execute("DELETE FROM portrait_impressions WHERE id=? AND scope=?", arguments)
        elif operation == "confirm":
            if row["confirmed"]:
                return
            checked_text(row["text"])
            db.execute("UPDATE portrait_impressions SET confirmed=1 WHERE id=? AND scope=?", arguments)
        elif operation in ("pause", "resume"):
            paused = operation == "pause"
            if bool(row["paused"]) == paused:
                return
            db.execute("UPDATE portrait_impressions SET paused=? WHERE id=? AND scope=?", (paused, *arguments))
        elif operation in ("adopt", "unapprove"):
            picked = style if operation == "adopt" else None
            if operation == "adopt":
                if style not in portrait.STYLES or not row["confirmed"] or row["field"] != "style" or row["paused"]:
                    raise ValueError("impression_input")
                checked_text(row["text"])
            if row["style"] == picked:
                return
            db.execute("UPDATE portrait_impressions SET style=? WHERE id=? AND scope=?", (picked, *arguments))
        else:
            raise ValueError("impression_input")
        portrait.bump(db)


def records(db, scope):
    for row in db.execute("SELECT id,field,text,sources,confirmed,paused,style FROM portrait_impressions "
                          "WHERE scope=? ORDER BY rowid", (scope,)):
        yield dict(id=row["id"], field=row["field"], text=row["text"], sources=json.loads(row["sources"]),
                   confirmed=bool(row["confirmed"]), paused=bool(row["paused"]), style=row["style"] or "")


def approved_keys(db, scope):
    return tuple(row["style"] for row in db.execute(
        """SELECT style FROM portrait_impressions WHERE scope=? AND field='style'
           AND confirmed=1 AND paused=0 AND style IS NOT NULL ORDER BY rowid""", (scope,))
        if row["style"] in portrait.STYLES)
