"""Conservative, bilingual evidence checks for completed rewrites."""

from dataclasses import dataclass
import re


CLAUSE = re.compile(r"[\n!?;。；！？]+|\.(?=\s|$)|[，,](?=\s*(?:do not|must|never|不要|禁止|不得|必须|并(?:且)?(?:提供|附上)|仅允许))")
MUST = re.compile(r"\b(?:must|required to|only allowed to|make sure to|ensure that|need to)\b|必须|务必|须要|仅允许|只允许|要求", re.I)
NEGATIVE = re.compile(r"\b(?:do not|don't|must not|never|shall not|prohibited from|avoid|without|cannot|no)\b|不要|禁止|不得|不可以|不允许|不可|勿", re.I)
DIRECTIVE = re.compile(r"\b(?:return|output|deliver|include|provide|produce|attach|save|limit|set)\b|输出|返回|交付|提供|附上|提交|包含|设为|限制", re.I)
ACTION = {
    "change": r"\b(?:edit|modify|change|alter|update|overwrite|rewrite)\w*\b|修改|更改|改动|改写|更新|覆盖",
    "use": r"\b(?:use|utili[sz]e|employ|enable|activate)\w*\b|使用|采用|启用|开启",
    "remove": r"\b(?:delete|remove|erase|drop)\w*\b|删除|移除|清除",
    "call": r"\b(?:call|invoke|request|query)\w*\b|调用|请求",
    "send": r"\b(?:send|upload|transmit|share)\w*\b|发送|上传|共享",
    "add": r"\b(?:add|introduce|install)\w*\b|添加|新增|引入|安装",
    "retain": r"\b(?:keep|preserve|retain|leave)\b|保留|保持|保全",
    "output": r"\b(?:return|output|provide|produce|include|deliver|export|allow)\w*\b|输出|返回|交付|提供|包含|允许",
}
FORMATS = {
    "JSON": r"\bjson\b", "JSONL": r"\b(?:jsonl|ndjson)\b", "CSV": r"\bcsv\b",
    "YAML": r"\b(?:yaml|yml)\b", "XML": r"\bxml\b", "Markdown": r"\bmarkdown\b",
    "PDF": r"\bpdf\b", "HTML": r"\bhtml\b", "plain text": r"\bplain[\s-]text\b|纯文本",
}
DELIVERABLES = {
    "test report / 测试报告": r"\b(?:test(?:ing)? report|test results)\b|测试报告|测试结果",
    "screenshots / 截图": r"\b(?:screen[\s-]?shots?|screen captures?)\b|截图|截屏",
    "migration guide / 迁移指南": r"\b(?:migration|upgrade) (?:guide|instructions|notes)\b|迁移指南|升级指南|迁移说明",
    "changelog / 变更记录": r"\b(?:change[\s-]?log|release notes)\b|更新日志|变更记录|版本说明",
    "examples / 示例": r"\b(?:examples?|worked examples?)\b|示例|样例",
    "pull request / 拉取请求": r"\bpull requests?\b|\bPR\b|拉取请求",
}
SUBJECTS = {
    **FORMATS, **DELIVERABLES,
    "model calls / 模型调用": r"\b(?:models?|api|llm)\b|模型|接口",
    "external libraries / 外部依赖": r"\b(?:external libraries|new dependencies|third.party libraries)\b|外部库|第三方库|新依赖",
    "original file / 原文件": r"\b(?:original|source|existing) files?\b|原文件|原始文件|已有文件",
    "logs / 日志": r"\b(?:logs?|log files?)\b|日志",
    "fixtures / 测试夹具": r"\b(?:test fixtures?|fixtures?)\b|测试夹具|测试数据",
}
ACTIONS = {key: re.compile(pattern, re.I) for key, pattern in ACTION.items()}
FORMAT_PATTERNS = {key: re.compile(r"(?<![./\-])(?:" + pattern + ")", re.I | re.ASCII) for key, pattern in FORMATS.items()}
DELIVERY_PATTERNS = {key: re.compile(pattern, re.I) for key, pattern in DELIVERABLES.items()}
SUBJECT_PATTERNS = {key: FORMAT_PATTERNS.get(key) or re.compile(pattern, re.I)
                    for key, pattern in SUBJECTS.items()}
LITERAL = re.compile(
    r"\x60([^\x60\n]{1,160})\x60|"
    r"(?<![A-Za-z0-9_])((?:[A-Za-z]:[\\/]|\.{1,2}[\\/]|/)[\w./\\-]+|"
    r"(?:[A-Za-z0-9_-]+[\\/])+[A-Za-z0-9_.-]+|"
    r"[A-Za-z0-9_-]+\.(?:py|tsx?|jsx?|rs|go|toml|yaml|yml|jsonl?|ini|md|txt|csv|svg|png|exe|dll|sh|ps1|log)|"
    r"--[a-zA-Z][a-zA-Z0-9_-]*|[vV][0-9]+(?:\.[0-9]+)+|"
    r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*\.(?:[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+|[A-Za-z][a-z0-9]+[A-Z][A-Za-z0-9]*)|"
    r"[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9_]+|[A-Za-z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)+)"
    r"(?![A-Za-z0-9_./\\-])")
NUMBER = re.compile(r"(?<![A-Za-z0-9_.-])\d+(?:\.\d+)*(?:\s?(?:%|ms\b|MiB\b|GiB\b|KB\b|秒|分钟|毫秒))?(?![A-Za-z0-9_.%])")
AMBIGUOUS = re.compile(r"\b(?:if possible|if appropriate|optionally|for example|such as|may want)\b|如有可能|例如|可选|视情况", re.I)
OPTIONAL = re.compile(r"\b(?:may|can|could|consider)\b|可以|可考虑|也可", re.I)
EXCLUSIVE = re.compile(r"\bonly\b|仅(?:允许|输出|返回)|只(?:允许|输出|返回)", re.I)
NEGATIVE_EQUIVALENTS = {
    "change": re.compile(r"\b(?:unchanged|intact|as is|unmodified)\b|不变|原样|不改动", re.I),
    "remove": ACTIONS["retain"],
    "call": re.compile(r"\b(?:offline|zero (?:api|model) calls?)\b|离线|零模型调用", re.I),
    "use": re.compile(r"\b(?:disabled|excluded|off|free of|avoid|without)\b|禁用|关闭|排除|不使用|无外部", re.I),
}



@dataclass(frozen=True)
class IntentIssue:
    kind: str
    source: str
    expected: str
    found: str = ""


def literal_pattern(value):
    return re.compile(r"(?<![A-Za-z0-9_./\\-])" + re.escape(value)
                     + r"(?![A-Za-z0-9_/\\-]|\.[a-zA-Z0-9])")


def lint_intent(draft, candidate):
    """Return evidence-backed findings. Unrecognized language remains unclassified."""
    if draft == candidate or not draft.strip() or not candidate.strip():
        return ()
    target_clauses = [clause.strip() for clause in CLAUSE.split(candidate) if clause.strip()]
    numbers = {re.sub(r"\s+", "", m.group()) for m in NUMBER.finditer(candidate)}
    exclusive_formats = {name for text in target_clauses if EXCLUSIVE.search(text)
                         and ACTIONS["output"].search(text) and not NEGATIVE.search(text)
                         for name, pattern in FORMAT_PATTERNS.items() if pattern.search(text)}
    issues = []
    seen = set()

    def add(kind, source, expected, found=""):
        key = kind, expected
        if key not in seen:
            seen.add(key)
            issues.append(IntentIssue(kind, source[:280], expected, found[:280]))

    for clause in CLAUSE.split(draft):
        clause = clause.strip()
        if not clause or AMBIGUOUS.search(clause):
            continue
        negative = bool(NEGATIVE.search(clause))
        mandatory = bool(MUST.search(clause) or DIRECTIVE.search(clause))
        if OPTIONAL.search(clause) and not (negative or MUST.search(clause)):
            continue
        literals = [m.group(1) or m.group(2) for m in LITERAL.finditer(clause)]
        for value in literals:
            if not literal_pattern(value).search(candidate):
                add("literal", clause, value)
        if not (negative or mandatory):
            continue
        remainder = LITERAL.sub(" ", clause)
        for match in NUMBER.finditer(remainder):
            source = match.group()
            compact = re.sub(r"\s+", "", source)
            if compact not in numbers:
                add("literal", clause, source)

        if not negative and EXCLUSIVE.search(clause) and ACTIONS["output"].search(clause):
            allowed = {name for name, pattern in FORMAT_PATTERNS.items() if pattern.search(clause)}
            for text in target_clauses:
                if allowed and not NEGATIVE.search(text) and ACTIONS["output"].search(text):
                    added = [name for name, pattern in FORMAT_PATTERNS.items()
                             if name not in allowed and pattern.search(text)]
                    if added:
                        add("reversal", clause, ", ".join(sorted(allowed)), text)
                        break

        for kind, patterns in (("format", FORMAT_PATTERNS), ("deliverable", DELIVERY_PATTERNS)):
            if negative or (kind == "format" and not ACTIONS["output"].search(clause)):
                continue
            for name, pattern in patterns.items():
                if pattern.search(clause) and not any(pattern.search(text) and not NEGATIVE.search(text)
                                                      for text in target_clauses):
                    add(kind, clause, name)
        subjects = [(value, literal_pattern(value)) for value in literals]
        subjects += [(caption, pattern) for caption, pattern in SUBJECT_PATTERNS.items() if pattern.search(clause)]
        actions = [(key, pattern) for key, pattern in ACTIONS.items() if pattern.search(clause)]
        for caption, subject in subjects:
            related = [text for text in target_clauses if subject.search(text)]
            for key, action in actions:
                matching = [text for text in related if action.search(text)]
                reversal = next((text for text in matching if bool(NEGATIVE.search(text)) != negative), "")
                equivalent = NEGATIVE_EQUIVALENTS.get(key)
                preserved = (any(NEGATIVE.search(text) for text in matching)
                             or (equivalent and any(equivalent.search(text) for text in related))
                             or (key == "output" and caption in FORMATS
                                 and exclusive_formats and caption not in exclusive_formats)
                             or (key == "call" and caption == "model calls / 模型调用"
                                 and equivalent.search(candidate)))
                if reversal and (not negative or not preserved):
                    add("reversal", clause, caption, reversal)
                elif negative and not preserved and (len(actions) == 1 or key == "retain"):
                    if not any(item.kind == "literal" and item.expected == caption for item in issues):
                        add("prohibition", clause, caption)
                elif not negative and not matching and key == "retain" and MUST.search(clause):
                    add("requirement", clause, caption)
    return tuple(issues[:12])
