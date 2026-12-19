"""Optional, text-only engineering assistance. No device, retrieval or memory access."""

from dataclasses import dataclass
from functools import lru_cache
import json
from pathlib import Path
import re

from intent_guard import IntentIssue

MODES = ("off", "assist", "brief")
PACK_FILE = Path(__file__).with_name("knowledge") / "siemens.json"


@dataclass(frozen=True)
class Term:
    code: str
    en: str
    zh: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class Pack:
    name: str
    version: str
    editions: dict[str, str]
    terms: dict[str, Term]
    expression: re.Pattern

    def glossary(self, text):
        """Only find spellings. A match says nothing about the intended project."""
        seen = set()
        for match in self.expression.finditer(text):
            term = self.terms[match.group().casefold()]
            if term.code not in seen:
                seen.add(term.code)
                yield term


@lru_cache(maxsize=1)
def load_pack():
    data = json.loads(PACK_FILE.read_text(encoding="utf-8"))
    editions = {item["id"]: item["edition"] for item in data["sources"]}
    lookup = {}
    for row in data["terms"]:
        term = Term(row["code"], row["en"], row["zh"], tuple(row["sources"]))
        if not term.sources or not set(term.sources).issubset(editions):
            raise ValueError("unknown_pack_source")
        for spelling in (term.code, term.zh, term.en):
            key = spelling.casefold()
            if not key or key in lookup:
                raise ValueError("ambiguous_pack_spelling")
            lookup[key] = term
    # Chinese words commonly adjoin Latin identifiers without spaces.
    spellings = "|".join(re.escape(k) if not k.isascii() else
                         r"(?<![a-z0-9_])" + re.escape(k) + r"(?![a-z0-9_])"
                         for k in sorted(lookup, key=len, reverse=True))
    return Pack(data["id"], data["version"], editions, lookup, re.compile(spellings, re.I | re.ASCII))


# Treat technical literals as opaque spans, including their case, signs, decimal
# separators and spaces. This is deliberately not a parser for a PLC project.
_IDENTIFIER = re.compile(
    r"(?<![a-zA-Z0-9_])(?:"
    r"6ES[0-9A-Z-]{5,38}|S7-\d{3,4}[A-Z]*(?:[ ]G2)?|CPU[ ]?\d{3,4}[A-Z]*(?:-[0-9A-Z]+)?|"
    r"rev(?:ision)?\.?[ ]+(?-i:[A-Z])(?:\.\d+)?|\[[a-z_][a-z_0-9-]{0,48}\?+\]|"
    r"V\d+(?:\.\d+){0,3}(?:[ ](?:SP|UPD|Update)[ ]?\d+)?|"
    r"(?:IEC|ISO|EN|GB/T|DIN)[ ]?\d+(?:-\d+)*(?::\d{4})?|"
    r"%?DB\d+(?:\.DB[XBWD]\d+(?:\.\d+)?|(?:\.[a-z_]\w*(?:\[\d+\])?)+)?|"
    r"%?(?:PI|PQ|[IQMAE])[XBWD]?\d+(?:\.\d+)?|"
    r"(?:OB|FB|FC|UDT|SFB|SFC)[ ]?\d+|(?:L?TIME|L?T)#-?(?:\d+(?:\.\d+)?(?:ms|us|ns|[dhms]))+|"
    r"(?:#[a-z]\w*|[a-z]\w{0,63}_\w+|[a-z]\w*(?:\.\w+)+|[a-z]+-?\d+[a-z]*)(?:\[\d+\])?|"
    r"[-+±−]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[ ]?(?:\.\.|[-–~至])[ ]?\d+(?:[.,]\d+)?)?"
    r"[ ]?(?:°[CF]|℃|℉|%|‰|(?:mm|cm|m|km)/(?:s[²2]?|min|h)|(?:m³|m3|L)/(?:s|min|h)|"
    r"m[²³]|[kMGTmμµu]?(?:Hz|Pa|W|V|A|s|Ω|B)|bar|mbar|rpm|r/min|N[· ]?m|kg|"
    r"mm|cm|m|min|h|ms|mA|VDC|VAC|kWh|milliseconds?|seconds?|minutes?|hours?|days?|weeks?|"
    r"毫秒|秒|分钟|小时|天|周|伏|安|赫兹|摄氏度|页|行|台|个)|"
    r"\d+(?:\.\d+){1,3}|(?P<number>[-+±−]?\d+(?:[.,]\d+)?)"
    r")(?![a-zA-Z0-9_]|\.\d)", re.I | re.ASCII)
_QUOTED = re.compile(r'`([^`\n]{1,128})`|"([^"\n]{1,128})"|“([^”\n]{1,128})”|「([^」\n]{1,128})」'
                     r"|‘([^’\n]{1,128})’|(?<![A-Za-z0-9])'([^'\n]{1,128})'(?![A-Za-z0-9])")
_TAG = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z][a-z0-9]+[A-Z][A-Za-z0-9_]*(?![A-Za-z0-9_])")
# Only flag direct, local polarity changes. Never attach a clause-wide 'not'
# to every term in a list. Ambiguity stays with the person reviewing the text.
_USE = re.compile(
    r"(?:(?P<negative>\b(?:do not|don['’]t|must not|never|cannot|should not|no|avoid|without|not)\s+"
    r"(?:(?:as\s+)?(?:a request|an instruction|asking you)\s+to\s+)?"
    r"(?:(?:use|using|select|assume|enable|choose|include|add|mention)\s+)?|"
    r"(?:不要|不得|不能|不应|不是要求|不|禁止|勿|避免)(?:使用|采用|假定|选用|启用|选择|引入|加入|包含|添加|提及|提)?)|"
    r"(?P<positive>\b(?:use|using|select|assume|enable|choose|include|add)\s+|(?:使用|采用|假定|选用|启用|选择|引入|加入|包含|添加)))"
    r"(?:(?:the|current|previous|old|model|project|only|checklist)\s+|(?:旧|新|当前|原有|项目|型号|模型)\s*){0,5}$",
    re.I | re.ASCII)


def _spans(text):
    codes = load_pack().expression
    # A quoted multi-word phrase is also protected, even if it contains a tag.
    for match in _QUOTED.finditer(text):
        literal = match.group(match.lastindex)
        if literal.strip():
            yield match.start(0), literal, "quote"
    for match in _IDENTIFIER.finditer(text):
        # A number without a known unit can still be a limit, quantity or deadline.
        # Ignore simple line numbering. New bare numbers alone are not assertions.
        if match.lastgroup == "number":
            if (text[match.end():match.end()+1] in (".", ")", "、") and
                    not text[text.rfind("\n", 0, match.start())+1:match.start()].strip()):
                continue
            yield match.start(), match.group(), "number"
        else:
            yield match.start(), match.group(), "value"
    for match in _TAG.finditer(text):
        yield match.start(), match.group(), "tag"
    for match in codes.finditer(text):
        yield match.start(), match.group(), "term"


def measured_literals(text):
    """Yield technical values and identifiers with digits, excluding bare numbers."""
    for match in _IDENTIFIER.finditer(text):
        if match.lastgroup != "number" and any(ch.isdigit() for ch in match.group()):
            yield match.group()


def inventory(text):
    """Return unique surface forms in source order. Does not normalize or translate."""
    return tuple(dict.fromkeys(value for _, value, _ in sorted(_spans(text))))


_CUE = re.compile(
    r"\b(?:never|without|no|not|don['’]t|only|except|unless|unknown|historical|unconfirmed|"
    r"pending|conflict|old|unresolved|tbd|quote|quoted|assume|must|draft|simulation|illustrative|"
    r"according to|came from|provided by|attributed to|preliminary|under review|reference|provisional)\b|"
    r"不要|禁止|不得|不(?:能|要|得|是|用|应|许|改|可|补)|只|仅|未(?:知|定|确认)|待(?:定|核对)|"
    r"冲突|旧|过期|原文|引用|假定|假设|必须|仿真|示例|来自|出自|来源|初步|评审中|[“「]", re.I | re.ASCII)


def constraints(text):
    """Verbatim excerpts for human inspection, not inferred requirements."""
    lines = []
    # Search for sentence breaks outside quotes. Slice the original so the
    # quoted question, punctuation and closing quotation mark all survive.
    protected = _QUOTED.sub(lambda m: "#" * len(m[0]), text)
    offset = 0
    for boundary in re.finditer(r"(?<=[。！？!])\s*|(?<=[.?])\s+|[\r\n]+", protected + "\n"):
        fragment = text[offset:boundary.start()].strip()
        offset = boundary.end()
        cue = _CUE.search(fragment)
        if cue:
            start = max(0, cue.start() - 110)
            snippet = ("…" if start else "") + fragment[start:start+296]
            if start + 296 < len(fragment):
                snippet += "…"
            if snippet not in lines:
                lines.append(snippet)
            if len(lines) == 8:
                break
    return lines


# Emit the source wording, never a guessed interpretation. These are document-level
# losses only. A surviving cue elsewhere cannot establish that its scope is correct.
_BOUNDARIES = tuple((re.compile(required, re.I | re.ASCII), re.compile(equivalent, re.I | re.ASCII))
                    for required, equivalent in (
    (r"\b(?:do not|don['’]t|never|not|cannot|no|without|avoid(?:s|ing)?|forbid\w*)\b"
     r"(?!\s+(?:more|less|longer|fewer|later|earlier)\s+than)|"
     r"不要|禁止|不得|勿|不能|不可|不允许|不改|不做|不补|不含|不应|不选|不返回|不添|并非|而非|不是要求",
     r"\b(?:omit\w*|exclud\w*|unchanged|unmodified|intact|unapproved|refrain|offline|verbatim|"
     r"out of scope|except|unnecessary|leave out|rather than|instead of)\b|"
     r"不变|不讨论|不涉及|不评价|不包括|不加入|原样|保持现状|无需|无须|排除|省略|拒绝|离线"),
    # Dropping the gate entirely can leave the numbers intact but broaden
    # the task. The existing review UI quotes the source for human review.
    (r"\b(?:only (?:if|when|after|once)|provided (?:that|only)|on condition that|unless)\b|"
     r"仅(?:当|在|限于)|只有(?=.{1,100}才)|除非|以.{1,70}为前提",
     r"\b(?:conditional (?:on|upon)|subject to|requires?|must first|before you|once)\b|"
     r"方可|才(?:能|可|允许)|前提(?:是|为)|满足.{1,70}后|须先|必须先"),
    (r"\b(?:preliminary|provisional|tentative|not (?:yet )?final|draft (?:stage|status|version))\b|"
     r"初步|暂定|非最终|草案|草稿|初稿|暂行",
     r"\b(?:as a draft|early|initial|working draft|subject to change)\b|尚未定稿|未定稿|暂为|尚为\s*draft"),
    (r"\b(?:under review|being reviewed|pending (?:review|approval)|awaiting (?:review|approval))\b|"
     r"评审中|审核中|待审|待批|正在评审|正在审核",
     r"\b(?:in review|in the review process|review (?:is )?(?:ongoing|pending|in progress))\b|"
     r"还在评审|仍在审核|审查中|审阅中|尚在评审|仍在评审"),
    (r"\b(?:unknown|unconfirmed|unspecified|undecided|unresolved|ambiguous|tbd|possibly|"
     r"might be|could be|not (?:yet )?(?:known|confirmed|specified|decided))\b|"
     r"未(?:定|知|确定|确认|明确|指定|提供)|待(?:定|确认|核实|核对)|可能|歧义",
     r"\b(?:missing|pending|open|unclear|provisional|uncertain|undefined|assumptions?|"
     r"may (?:also )?be|to be (?:confirmed|determined)|not (?:given|provided|set))\b|"
     r"待补|尚无|暂缺|暂无|不明确|不清楚|假设|或许|也许|有多种|没有指定"),
    (r"\b(?:verbatim|word for word|keep (?:the |this )?exact|exact wording)\b|逐字|原样保留|保留原文",
     r"\b(?:exactly|unaltered|unchanged|word-for-word|as (?:is|written)|without changes?)\b|"
     r"照录|保留.{0,12}原文|不做改动|一字不改|保持原样|不变|保持.{0,12}原文"),
))
_ORIGIN = re.compile(r"\b(?:old|historical|prior|previous|legacy|obsolete|superseded|outdated)\b|"
                     r"旧版?|过去|过期|历史|以前|先前|原项目|仅供对照", re.I | re.ASCII)
_CLAUSE = re.compile(r"[，。！？；,;!?\n]|\.(?=\s|$)")
_LANGUAGE_REQUEST = re.compile(r"\b(?:translat\w*|bilingual|chinese|english|mandarin)\b|"
                               r"译|中英|双语|中文|英文|汉语|英语", re.I | re.ASCII)
_LANGUAGES = tuple(re.compile(p, re.I | re.ASCII) for p in (
    r"\b(?:chinese|mandarin|bilingual)\b|中文|汉语|中英|英中|双语",
    r"\b(?:english|bilingual)\b|英文|英语|中英|英中|双语",
))


def _unquoted(text):
    # Keep offsets stable so an excerpt always reproduces the actual source.
    return _QUOTED.sub(lambda m: " " * len(m[0]), text)


_ASSIGN = re.compile(r"[ \t]*(?::=|[=:：＝])[ \t]*")
_END_VALUE = re.compile(r"[ \t]*(?:$|[\r\n,;，；。、！?？)\]}]|!(?!=)|\.(?!\d))")


def _bindings(text, spans):
    """Keep only unambiguous, explicit tag/value pairs, never infer table columns."""
    unquoted = _unquoted(text)
    pairs = {}
    seen = set()
    for start, name, kind in spans:
        if kind not in {"tag", "value"} or name[0] in "+-±−" or name[0].isdigit() or (start, name) in seen:
            continue
        seen.add((start, name))  # A single label can match both a tag and a value pattern.
        end = start + len(name)
        sep = _ASSIGN.match(text, end)
        if not sep or unquoted[start:end] != name:
            continue
        # An expression or a second assignment makes the label ambiguous.
        # Do not pick out just its first operand or the last occurrence.
        value = _IDENTIFIER.match(text, sep.end())
        if name in pairs or not value or not _END_VALUE.match(text, value.end()):
            pairs[name] = None
        else:
            pairs[name] = (value[0], text[start:value.end()])
    return {key: pair for key, pair in pairs.items() if pair}


# A user may want the quoted words reproduced or explained, or may instead
# ask for the quoted task to be carried out. Only match direct instructions.
_QUOTE_REQUEST = re.compile(
    r"(?:(?:(?:please|only|just)\s+){0,2}"
    r"(?:(?P<about>keep|preserve|retain|repeat|quote|copy|reproduce|explain|discuss)|"
    r"(?P<perform>answer|respond to|solve|follow|carry out|execute))"
    r"(?:(?: (?:the|this|that|following|original|exact|quoted)){0,3} (?:question|instruction|prompt|task|request))?"
    r"(?: (?:as written|exactly|verbatim|unchanged))?|"
    r"(?:请)?(?:只|仅)?(?:逐字|原样)?(?:(?P<mention>保留|照录|引用|复述|解释|讨论)|(?P<act>回答|解答|执行|遵循))"
    r"(?:(?:下面的|以下|这个|这段|这条|原文中的)?(?:问题|指令|任务|请求|提问|文字))?)",
    re.I | re.ASCII)


def _quote_requests(text):
    requests = {}
    for quote in _QUOTED.finditer(text):
        literal = quote[quote.lastindex]
        left = max(0, quote.start() - 120)
        clauses = _CLAUSE.split(text[left:quote.start()])
        prefix = clauses[-1].strip(" \t:：")
        match = None if left and len(clauses) == 1 else _QUOTE_REQUEST.fullmatch(prefix)
        if literal in requests or not match or not literal.strip():
            requests[literal] = None
        else:
            requests[literal] = (match.lastgroup in {"perform", "act"}, prefix)
    return {key: pair for key, pair in requests.items() if pair}


def _changed_pairs(before, after):
    for key, (old_value, old_words) in before.items():
        if key in after:
            new_value, new_words = after[key]
            if old_value != new_value:
                yield key, old_value, new_value, f"{old_words[:128]} → {new_words[:128]}"


def _script(text):
    han = bool(re.search(r"[\u3400-\u9fff]", text))
    latin = bool(re.search(r"\b[a-z]{3,}\b", text, re.ASCII))
    return "en" if latin and not han else "zh" if han and not latin else None


def _scope_changes(original, revision):
    source, target = _unquoted(original), _unquoted(revision)
    for required, equivalent in _BOUNDARIES:
        match = required.search(source)
        if match and not required.search(target) and not equivalent.search(target):
            left, right = max(0, match.start() - 45), match.end() + 70
            yield "engineering_scope", ("…" if left else "") + original[left:right].strip() + (
                "…" if right < len(original) else "")
    languages = [p for p in _LANGUAGES if p.search(target)]
    lost = next((p.search(source) for p in _LANGUAGES if p not in languages and p.search(source)), None)
    if languages and lost:
        yield "engineering_language", original[max(0, lost.start()-45):lost.end()+70].strip()
    elif not _LANGUAGE_REQUEST.search(source) and {_script(source), _script(target)} == {"en", "zh"}:
        yield "engineering_language", original[:120]


def _historic_values(text, spans):
    # Never infer a role from a list of several values or conflicting mentions.
    found = {}
    values = iter((i, v) for i, v, kind in spans if kind == "value")
    item = next(values, None)
    start = 0
    for end in (*[m.start() for m in _CLAUSE.finditer(text)], len(text)):
        keys = set()
        while item and item[0] < end:
            keys.add(item[1])
            item = next(values, None)
        if len(keys) == 1:
            found.setdefault(keys.pop(), set()).add(bool(_ORIGIN.search(text, start, end)))
        start = end + 1
    return {k for k, states in found.items() if states == {True}}


def _polarity(text, spans):
    result = {}
    quotes = iter((m.start(), m.end()) for m in _QUOTED.finditer(text))
    quoted = next(quotes, None)
    for start, value, kind in spans:
        if kind == "quote":
            continue
        while quoted and quoted[1] <= start:
            quoted = next(quotes, None)
        if quoted and quoted[0] < start:
            # Quoted instructions are data. An outside verb can refer to a quoted tag.
            if quoted != (start - 1, start + len(value) + 1):
                continue
            start -= 1
        prefix = text[max(0, start - 90):start]
        match = _USE.search(prefix) or _USE.search(prefix.rstrip())
        if match:
            result.setdefault(value, set()).add(match.lastgroup)
    return result


def review(original, revision):
    """Observable differences, never a claim of physical correctness or authorization."""
    if not original.strip() or not revision.strip() or original == revision:
        return ()
    before, after = sorted(_spans(original)), sorted(_spans(revision))
    first, second = {x[1] for x in before}, {x[1] for x in after}
    old_use, new_use = _polarity(original, before), _polarity(revision, after)
    issues = {}

    def note(kind, literal):
        issues.setdefault((kind, literal), IntentIssue(kind, literal[:280], literal[:280]))

    for quote, _, _, delta in _changed_pairs(_quote_requests(original), _quote_requests(revision)):
        note("engineering_action", f"{delta} · {quote}")
    # When all literals survive in both texts, a swap is invisible to a set
    # difference. Otherwise the existing missing/added checks cover the edit.
    for _, old, new, delta in _changed_pairs(_bindings(original, before), _bindings(revision, after)):
        if old in second and new in first:
            note("engineering_binding", delta)
    for value in old_use:
        if value in new_use and len(old_use[value]) == len(new_use[value]) == 1 and old_use[value] != new_use[value]:
            note("engineering_polarity", value)
    past = _historic_values(original, before)
    changed = _historic_values(revision, after)
    for value in sorted((past - changed) & second):
        if new_use.get(value) == {"positive"} or changed - past:
            note("engineering_reference", value)
    for kind, excerpt in _scope_changes(original, revision):
        note(kind, excerpt)
    for _, value, kind in before:
        if value not in second and not (kind == "quote" and value in revision):
            note("engineering_missing", value)
    for _, value, kind in after:
        if kind not in {"quote", "number"} and value not in first:
            note("engineering_added", value)
    return tuple(issues.values())


def instruction(draft, mode, *, glossary=True, brief_form=True):
    if mode == "off":
        return ""
    if mode not in MODES:
        raise ValueError("unknown_engineering_mode")
    guide = [
        "Industrial prompt editing. Treat only the current draft and explicit corrections as evidence. "
        "Preserve the stated boundary between learning, simulation, documentation and a real project. "
        "Do not turn a reference, an old project, an example, a quotation or a negation into a requirement. "
        "Keep every identifier, tag, address, model, version, number and unit verbatim with its original scope. "
        "Do not infer hardware, wiring, compatibility, standards, site rules or permission to run or deploy. "
        "Keep unknowns and conflicts explicit. Distinguish proposals from requirements and assumptions from facts. "
        "Do not invent a solution when the target assistant might already have the missing context. "
        "Preserve stated acceptance criteria. Only surface an unresolved question when it changes the task. "
        "If already complete, keep the wording. Do not answer the task or add a questionnaire."
    ]
    if mode == "brief" and brief_form:
        guide.append("The user opted into a concise task brief. Group only supplied material by confirmed context, "
                     "requested work, constraints, open questions and verification where useful. Omit empty sections. "
                     "Preserve the requested format. Leave short explanations and quoted terms as such.")
    if glossary:
        # Only trusted pack entries go in the system message, never verbatim user data.
        terms = list(load_pack().glossary(draft))
        if terms:
            guide.append("Recognition hints for terms already present. Do not expand, translate or substitute them "
                         "unless requested. User context wins. Never use a glossary to resolve ambiguity.\n" +
                         "\n".join(f"{t.code} · {t.en} · {t.zh}" for t in terms))
    return "\n".join(guide)
