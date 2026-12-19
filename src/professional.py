"""Offline terminology suggestions from the bundled bilingual catalog."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re


MODES = ("off", "assist", "brief", "software", "game", "quant")
PACK_FILE = Path(__file__).with_name("knowledge") / "professional.json"
MAX_PREVIEW_UNITS = 12000
_MAX_TERMS = 4
_NEARBY = 96

_DOMAINS = {"assist": "industrial", "brief": "industrial", "software": "software",
            "game": "game", "quant": "quant"}
_ID = re.compile(r"[a-z][a-z0-9]*(?:[._-][a-z0-9]+)+")
_SENTENCE = re.compile(r"[\n\r!?;。；！？]+|\.(?=\s|$)")
_CLAUSE = re.compile(r"[，,、：:]+")
_HAN = re.compile(r"[\u3400-\u9fff]")
_EN_WORD = re.compile(r"[a-zA-Z]{2,}")
_REJECTED = re.compile(
    r"\b(?:no|not|never|without|avoid|omit|exclude|skip|remove|reject|disable|cannot|"
    r"don['’]t|do not|instead of|rather than|turn\s+off|off|disabled)\b|"
    r"不要|别|不得|禁止|不想|不再|不需要|不应|不使用|不启用|不采用|不加|"
    r"不做|不考虑|不用|没有|去掉|移除|关闭|禁用|改掉|排除|避免|拒绝|勿", re.I | re.ASCII,
)
_REFERENCE = re.compile(
    r"\b(?:for example|for illustration|old project|previous project|as a reference|unrelated|"
    r"such as|if applicable|if needed|if appropriate)\b|"
    r"例如|比如|举个例|仅供参考|只是参考|旧工程|旧项目|如果需要|视情况|若适用", re.I | re.ASCII,
)
_DESIRED_OUTCOME = re.compile(
    r"(?:不要|不应|不得|避免|禁止|不能|不让|不再)(?:产生|出现|导致|造成|发生|重复|两次|副作用|错误|泄漏|丢失)"
    r"|\b(?:do not|don't|must not|avoid|prevent|without)\s+(?:creating|causing|producing|duplicat\w*|"
    r"triggering|side effects?|errors?|leaks?|loss)\b", re.I,
)
_STRUCTURED = re.compile(r'\A\s*(?:`{3}|~{3}|[{\[]\s*["{\[])')

# Restrict completion for express editing instructions, not incidental phrases
# such as “不要加糖” / “don't add sugar” in the task being described.
NO_EXPAND = re.compile(
    r"(?:只(?:需|要)?|仅需?)(?:纠错|改错|(?:改|修改|修正|纠正|纠|校对)(?:一下)?"
    r"(?:错别字|错字|笔误|拼写|文字错误|错误|病句|标点))"
    r"|(?:不(?:要|用)?|别|勿|禁止|无需)(?:扩写|增补|多写|发挥|"
    r"(?:扩展|加|添加|补充)(?:了)?(?=\s*(?:任何|新?内容|东西|细节|文字|句子|信息|多余|$|[，。！？；、：,.!?;:])))"
    r"|\b(?:(?:only|just)\s+(?:(?:fix|correct|check)\s+)?(?:the\s+)?(?:typos?|spelling|errors?)"
    r"|(?:typos?|spelling|proofread)\s+only|only\s+proofread|no\s+(?:new\s+)?(?:content|additions?)"
    r"|(?:do not|don['’]?t|never)\s+(?:expand|elaborate|(?:add|include|introduce)\s+"
    r"(?:(?:any|new|extra|more)\s+)?(?:anything|content|details?|material|words?|sentences?|text)))\b",
    re.I,
)

_GUIDANCE = {
    "software": (
        "Translate the user's described software behavior into precise wording about the expected outcome, "
        "failure or boundary when supported. Keep the user's vocabulary where technical terminology would "
        "make it less clear. Do not infer a platform, framework, architecture, version, permissions, or tools."
    ),
    "game": (
        "Describe the requested game mechanic, interaction, or visual behavior with accurate terms linked "
        "to what a player or developer can observe. Keep the described look and feel. Do not infer an engine, "
        "rendering method, art style, asset, platform, or performance target."
    ),
    "quant": (
        "Describe only the quantitative research or analysis the draft describes. Make requested evaluation "
        "conditions and genuinely missing data explicit. Do not invent data, dates, fees, measurements, "
        "strategies, trade recommendations or trades, or state hypothetical results as observed facts."
    ),
}


def is_industrial(mode):
    return mode in ("assist", "brief")


def _literal(value):
    escaped = re.escape(value)
    if value.isascii():
        escaped = r"(?<![a-z0-9_])" + escaped + r"(?![a-z0-9_])"
    return re.compile(escaped, re.I | re.ASCII)


@dataclass(frozen=True)
class _Words:
    label: str
    meaning: str
    action: str


@dataclass(frozen=True)
class _Term:
    id: str
    domain: str
    zh: _Words
    en: _Words
    match: tuple
    exclude: tuple


def _catalog_text(value, limit):
    if (not isinstance(value, str) or not value or value != value.strip() or len(value) > limit
            or not value.isprintable()):
        raise ValueError("invalid_professional_catalog")
    return value


def _catalog_list(values, limit, *, required=True):
    if not isinstance(values, list) or len(values) > limit or (required and not values):
        raise ValueError("invalid_professional_catalog")
    return values


def _language_entry(row):
    return _Words(*(_catalog_text(row[key], limit) for key, limit in
                    (("label", 100), ("meaning", 260), ("action", 260))))


def _parse_term(row):
    key, domain = row["id"], row["domain"]
    if domain not in _DOMAINS.values() or not _ID.fullmatch(key) or not key.startswith(domain + "."):
        raise ValueError("invalid_professional_catalog")
    for reference in _catalog_list(row["sources"], 16):
        _catalog_text(reference, 100)
    alternatives = []
    for group in _catalog_list(row["match"], 32):
        values = tuple(dict.fromkeys(_catalog_text(value, 80) for value in _catalog_list(group, 6)))
        score = (len(values), sum(len(value) for value in values))
        alternatives.append((score, tuple(_literal(value) for value in values)))
    excluded = tuple(_literal(_catalog_text(value, 80)) for value in
                     _catalog_list(row.get("exclude", []), 32, required=False))
    return _Term(key, domain, _language_entry(row["zh"]), _language_entry(row["en"]), tuple(alternatives), excluded)


@lru_cache(maxsize=1)
def load_catalog():
    """An unavailable or invalid pack disables suggestions, not ordinary editing."""
    try:
        with PACK_FILE.open("rb") as pack:
            # Bundled data, but bound the read even for an accidentally replaced file.
            data = json.loads(pack.read(512 * 1024 + 1))
        if data["version"] != "1.0":
            return ()
        terms = tuple(_parse_term(row) for row in _catalog_list(data["terms"], 200))
        return terms if len({term.id for term in terms}) == len(terms) else ()
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return ()


def _editor_units(text):
    if not isinstance(text, str) or len(text) > MAX_PREVIEW_UNITS or "\0" in text:
        return MAX_PREVIEW_UNITS + 1
    try:
        return len(text.encode("utf-16-le")) // 2
    except UnicodeEncodeError:
        return MAX_PREVIEW_UNITS + 1


def _in_bounds(text):
    return _editor_units(text) <= MAX_PREVIEW_UNITS


def _draft_language(draft):
    han = len(_HAN.findall(draft))
    return "zh" if han and han >= len(_EN_WORD.findall(draft)) else "en"


def _contexts(text):
    affirmative, rejected = [], []
    for sentence in _SENTENCE.split(text):
        nearby = []
        for clause in _CLAUSE.split(sentence):
            clause = clause.strip()
            if not clause:
                continue
            negative = _REJECTED.search(clause)
            if negative or _REFERENCE.search(clause):
                if nearby:
                    affirmative.append(", ".join(nearby))
                    nearby.clear()
                if negative:
                    rejected.append(clause)
            else:
                nearby.append(clause)
        if nearby:
            affirmative.append(", ".join(nearby))
    return affirmative, rejected


def _together(patterns, context):
    if len(patterns) == 1:
        return patterns[0].search(context) is not None
    if not all(pattern.search(context) for pattern in patterns):
        return False
    if len(context) <= _NEARBY:
        return True
    starts = sorted((match.start(), index) for index, pattern in enumerate(patterns)
                    for match in pattern.finditer(context))
    counts = Counter()
    left = 0
    for start, index in starts:
        counts[index] += 1
        while start - starts[left][0] > _NEARBY:
            expired = starts[left][1]
            counts[expired] -= 1
            if not counts[expired]:
                del counts[expired]
            left += 1
        if len(counts) == len(patterns):
            return True
    return False


def _rank(term, contexts):
    return max((score for score, patterns in term.match
                if any(_together(patterns, context) for context in contexts)), default=None)


def _blocked(term, text, contexts):
    if any(pattern.search(text) for pattern in term.exclude):
        return True
    for context in contexts:
        if _rank(term, (context,)) is None:
            continue
        # A negative outcome is still a positive requirement. For example,
        # "重复点击不要产生两次副作用" asks for idempotent behaviour.
        if _DESIRED_OUTCOME.search(context):
            continue
        return True
    return False


def _feedback_rank(term, feedback):
    """Score each matched literal in its own short clause, so ``remove X, add Y``
    keeps Y while rejecting X."""
    best = None
    for score, patterns in term.match:
        for pattern in patterns:
            for match in pattern.finditer(feedback):
                start = max(0, match.start() - _NEARBY)
                context = feedback[start:match.end()]
                marker = max((context.lower().rfind(word) for word in
                              ("add ", "include ", "use ", "enable ", "采用", "加入", "使用", "启用")),
                             default=-1)
                negative = _REJECTED.search(context)
                if negative and negative.start() > marker:
                    continue
                if _REFERENCE.search(context):
                    continue
                best = max(best or (0, 0), score)
    return best


def _feedback_blocked(term, feedback):
    for _, patterns in term.match:
        for pattern in patterns:
            for match in pattern.finditer(feedback):
                context = feedback[max(0, match.start() - _NEARBY):match.start()]
                if _REJECTED.search(context) and not re.search(
                        r"(?:add|include|use|enable)\s*$|(?:加入|使用|启用|采用)$", context, re.I):
                    return True
    return False


def _select(draft, mode, *, feedback="", previous=""):
    if (mode not in _DOMAINS or not _in_bounds(draft) or not draft.strip() or NO_EXPAND.search(draft)
            or not _in_bounds(feedback) or NO_EXPAND.search(feedback) or not _in_bounds(previous)):
        return ()
    positive, negative = _contexts(draft)
    suggestions, corrections = _contexts(feedback)
    _, previous_rejections = _contexts(previous)
    requirements = tuple(positive) + tuple(context for context in negative if _DESIRED_OUTCOME.search(context))
    ranked = []
    for term in load_catalog():
        if term.domain != _DOMAINS[mode]:
            continue
        feedback_score = _feedback_rank(term, feedback)
        if feedback_score is None and _feedback_blocked(term, feedback):
            continue
        score = feedback_score or _rank(term, requirements)
        if score is None or (not feedback_score and (_blocked(term, draft, negative) or
                                                      _blocked(term, previous, previous_rejections))):
            continue
        ranked.append(((bool(feedback_score), *score), term))
    # Python's sort preserves the authored catalog order when relevance ties.
    ranked.sort(key=lambda item: item[0], reverse=True)
    return (term for _, term in ranked)


def _actions(draft, mode, *, feedback="", previous=""):
    language = _draft_language(draft)
    seen = set()
    for term in _select(draft, mode, feedback=feedback, previous=previous):
        action = getattr(term, language).action
        if action not in seen and action not in draft and action not in previous:
            yield term, action
            seen.add(action)
            if len(seen) == _MAX_TERMS:
                break


def guidance(draft, mode, *, feedback="", previous="", suggest=True):
    """Compose model guidance using only shipped text. The draft stays in the user message."""
    instructions = [_GUIDANCE[mode]] if mode in _GUIDANCE else []
    if suggest:
        actions = [action for _, action in _actions(draft, mode, feedback=feedback, previous=previous)]
        if actions:
            instructions.append(
                "The following built-in terminology cues are optional. Use only those that faithfully express "
                "the author's actual request in plain language. Never add a second task, quote these directions, "
                "or include a glossary. The draft and explicit feedback control scope and take precedence.\n" +
                "\n".join(actions))
    return "\n".join(instructions)


def preview(draft, mode, language="zh-CN"):
    """Retain the full original and append relevant, ready-to-use instructions."""
    empty = {"text": "", "terms": []}
    if not isinstance(draft, str) or len(draft) > MAX_PREVIEW_UNITS or _STRUCTURED.match(draft):
        return empty
    ui_language = "zh" if isinstance(language, str) and language.lower().startswith("zh") else "en"
    separator = "" if _draft_language(draft) == "zh" else " "
    text = draft
    terms = []
    for term, action in _actions(draft, mode):
        extended = text + (separator if terms else "\n\n") + action
        if not _in_bounds(extended):
            continue
        words = getattr(term, ui_language)
        terms.append({"id": term.id, "label": words.label, "meaning": words.meaning, "action": action})
        text = extended
    return {"text": text, "terms": terms} if terms else empty
