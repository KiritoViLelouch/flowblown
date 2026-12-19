"""Local template library and deterministic review in the live Profiles window."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from uuid import uuid4
from uuid import uuid4

from enhancement import Settings, review_rewrite
from industrial import constraints, inventory, load_pack
from professional import preview as professional_preview
from prompt_profiles import PreferenceError

ACTIONS = frozenset({"engineering_mode", "professional_mode", "professional_regression_run",
                     "custom_action_save", "custom_action_delete", "custom_action_move",
                     "template_open", "template_save",
                     "template_delete", "template_copy", "prompt_compare"})


def _template(profile, *, include_body=False):
    data = dict(id=profile.id, name=profile.name, description=profile.description,
                revision=profile.content_hash)
    if include_body:
        data["body"] = profile.instructions
    return data


def findings(issues):
    return [dict(kind=item.kind, message=item.expected) for item in issues[:32]]


REGRESSION_CASES = (
    ("industrial", "Industrial units and negation", "工业单位与否定", "assist",
     "保留 12 mA 和 250 ms，不要把它写成设备故障。", ("industrial.normx",)),
    ("software", "Idempotency and cancellation", "软件幂等与取消", "software",
     "重复点击同一个请求不要产生两次副作用，并支持取消。", ("software.idempotency", "software.abort")),
    ("game", "Trail and hit feedback", "游戏拖尾与命中反馈", "game",
     "挥剑后留下拖尾，命中时短暂停顿。", ("game.trail", "game.hitstop")),
    ("quant", "Slippage and drawdown", "量化滑点与回撤", "quant",
     "比较预期价和成交价，并检查最大回撤。", ("quant.slippage", "quant.drawdown")),
)

CUSTOM_DEFAULTS = (
    {"id": "builtin.polish", "name": "Polish", "keyword": "/polish", "tags": ["writing"], "body": "Polish this wording with a substantive improvement while preserving meaning."},
    {"id": "builtin.formal", "name": "Formalize", "keyword": "/formal", "tags": ["writing"], "body": "Make the wording more formal while preserving the author’s intent."},
    {"id": "builtin.short", "name": "Shorten", "keyword": "/short", "tags": ["writing"], "body": "Shorten the prompt without dropping facts, constraints or requested output."},
    {"id": "builtin.translate", "name": "Translate to English", "keyword": "/translate-to-English", "tags": ["language"], "body": "Translate the prompt to English while preserving facts, constraints and format."},
    {"id": "builtin.game_loop", "name": "Game loop and playtest", "keyword": "/game-loop", "tags": ["game", "professional"], "body": "Organize player action, game loop, feedback and acceptance through a short playtest."},
)


def _actions_path(core):
    return Path(os.environ.get("PROMPT_OPT_ACTIONS", str(Path(core.CONFIG_PATH).with_name("custom_actions.json"))))


def _read_actions(core):
    path = _actions_path(core)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw.get("actions", [])
        if not isinstance(rows, list):
            raise ValueError
        return [dict(row) for row in rows if isinstance(row, dict) and row.get("id")]
    except (FileNotFoundError, OSError, ValueError, TypeError):
        return []


def _write_actions(core, rows):
    from prompt_profiles import atomic_text
    atomic_text(_actions_path(core), json.dumps({"version": 1, "actions": rows}, ensure_ascii=False, indent=2) + "\n")


def _fits_editor(text):
    # HTML maxlength counts UTF-16 code units. Never truncate a candidate or a tag.
    try:
        return 0 < len(text) <= 8000 and bool(text.strip()) and "\0" not in text and len(text.encode("utf-16-le")) <= 16000
    except UnicodeEncodeError:
        return False


def review_actions(picker, cards):
    """Expose version coordinates only. The requested texts stay in the session until clicked."""
    index = picker.selected
    card = cards[index]
    ready = (not picker.editing and picker.session and not picker.session.pending_requests()
             and card["status"] == "ready" and _fits_editor(card["text"]))
    options = []
    if ready and picker.mode == "compare" and _fits_editor(picker.original):
        if card["version"] > 1:
            previous = picker.session.versions(picker.session.candidate_ids[index])[card["version"] - 2]
            if _fits_editor(previous.text):
                options.append(dict(index=index, version=card["version"] - 1))
        options.extend(dict(index=n, version=item["version"]) for n, item in enumerate(cards)
                       if n != index and item["status"] == "ready" and _fits_editor(item["text"]))
    return dict(can_favorite=bool(ready), comparison_options=options)


def compare(original, a, b=""):
    """No inference, profile read, history entry, network, or clipboard access."""
    settings = Settings("local", "work", "quick", engineering="assist")
    primary = review_rewrite(original, a, settings)
    secondary = review_rewrite(original, b, settings) if b.strip() else ()
    pack = load_pack()
    return dict(a=findings(primary), b=findings(secondary),
                counts=[len(primary), len(secondary)],
                anchors=[value[:300] for value in inventory(original)[:32]],
                terms=[f"{term.code} · {term.en} · {term.zh} — " +
                       " / ".join(pack.editions[src] for src in term.sources)
                       for term in pack.glossary(original)],
                cues=constraints(original))


@dataclass
class PromptTools:
    """Only the displayed settings page may operate on templates. Never activate one."""
    runtime: object
    sequence: int = 0
    pending: object = None

    def reset(self):
        self.pending = None

    def view(self, event=None):
        store = self.runtime.core.prompt_templates
        try:
            profiles = store.read().profiles
            if len(profiles) > store.capacity:
                raise PreferenceError("profile_limit")
            items, available = [_template(row) for row in profiles], True
        except (PreferenceError, OSError, ValueError):
            items, available = [], False
        pack = load_pack()
        regression_cases = [{"id": case[0], "status": "NOT RUN"} for case in REGRESSION_CASES]
        if event and event.get("regression"):
            update = event["regression"]
            for item in regression_cases:
                if item["id"] == update.get("id"):
                    item["status"] = update.get("status", item["status"])
        actions = list(CUSTOM_DEFAULTS) + _read_actions(self.runtime.core)
        return dict(mode=self.runtime.core.engineering_mode,
                    pack=f"Siemens · {pack.version}", items=items, available=available,
                    regression_cases=[dict(id=case[0], title=case[1], title_zh=case[2], mode=case[3],
                                           draft=case[4], expected=list(case[5]), status=next(
                                               item["status"] for item in regression_cases if item["id"] == case[0]))
                                      for case in REGRESSION_CASES],
                    custom_actions=actions,
                    serial=self.sequence,
                    **(event or {}))

    def _display(self, action, **fields):
        self.sequence += 1
        self.runtime._show_settings("profiles", prompt_event=dict(action=action, **fields))

    def stage(self, picker, index, version, *, comparison=False, other=None):
        r = self.runtime
        if not picker or not picker.session or picker.editing or index != picker.selected:
            return
        cards = r._current_candidates(picker)
        if not 0 <= index < len(cards):
            return
        card = cards[index]
        actions = review_actions(picker, cards)
        if not actions["can_favorite"] or card["version"] != version:
            return
        if comparison:
            if picker.mode != "compare" or not _fits_editor(picker.original):
                return
            secondary = ""
            if other is not None:
                if (other not in actions["comparison_options"] or
                        other not in r.models.get("review", {}).get("comparison_options", [])):
                    return
                key = picker.session.candidate_ids[other["index"]]
                secondary = picker.session.versions(key)[other["version"] - 1].text
            case = dict(original=picker.original, a=card["text"], b=secondary)
            r._dismiss_picker()
            self._display("stage_case", case=case)
            return
        # An explicit click stages a copy. A second, separate Save is required.
        r._dismiss_picker()
        self._display("stage", draft=card["text"])

    def _compare(self, args):
        r = self.runtime
        tutorial_epoch = r.tutorial.epoch
        target = r.surface_ids.get("settings")
        self.pending = token = object()
        number = args["request"]

        def finish(report):
            if (token is not self.pending or not r.ready or r.closed or r.settings_page != "profiles"
                    or r.surface_ids.get("settings") != target):
                return
            self.pending = None
            if report is None:
                self._display("error", request=number)
            else:
                r.tutorial.record("compare", "local_check", epoch=tutorial_epoch)
                self._display("compare", comparison=report, request=number)

        def work():
            try:
                report = compare(args["original"], args["a"], args["b"])
            except Exception:
                # Never include drafts or exception details in messages or logs.
                report = None
            r.post(lambda: finish(report))

        r.submit(work)

    def act(self, name, args, *, confirmed=False):
        r = self.runtime
        if r.closed or not r.ready or r.settings_page != "profiles" or "settings" not in r.surface_ids:
            return
        c = r.core
        if name in {"engineering_mode", "professional_mode"}:
            changed = c.engineering_mode != args["mode"]
            if c.set_engineering_mode(args["mode"]):
                if c.get_scenario() != "professional":
                    c.set_scenario("professional")
                if changed and args["mode"] != "off":
                    r.tutorial.record("industrial")
                self._display("mode")
            return
        if name == "professional_regression_run":
            case_id = args.get("id")
            row = next((item for item in REGRESSION_CASES if item[0] == case_id), None)
            if row is None:
                return
            result = professional_preview(row[4], row[3])
            found = {item["id"] for item in result["terms"]}
            passed = all(expected in found for expected in row[5])
            self._display("regression", regression=dict(id=case_id, status="PASS" if passed else "FAIL",
                                                         found=sorted(found), expected=list(row[5])))
            return
        if name == "custom_action_save":
            row = args.get("action") or {}
            if not isinstance(row, dict) or not row.get("name") or not row.get("body") or not row.get("keyword"):
                return
            rows = _read_actions(c)
            clean = {"id": str(row.get("id") or uuid4().hex), "name": str(row["name"])[:100],
                     "keyword": str(row["keyword"])[:80], "tags": [str(x)[:32] for x in row.get("tags", [])[:8]],
                     "body": str(row["body"])[:4000]}
            rows = [x for x in rows if x.get("id") != clean["id"]] + [clean]
            _write_actions(c, rows)
            self._display("custom_action_save", custom_actions=list(CUSTOM_DEFAULTS) + rows)
            return
        if name == "custom_action_delete":
            _write_actions(c, [x for x in _read_actions(c) if x.get("id") != args.get("id")])
            self._display("custom_action_delete", custom_actions=list(CUSTOM_DEFAULTS) + _read_actions(c))
            return
        if name == "prompt_compare":
            if args["original"].strip() and args["a"].strip() and self.pending is None:
                self._compare(args)
            return
        if name == "template_copy":
            if not args["text"].strip() or "\0" in args["text"]:
                return
            try:
                c.set_clipboard_text(args["text"])
                ok = c.get_clipboard_text() == args["text"]
            except Exception:
                ok = False
            self._display("copy" if ok else "copy_error")
            return
        if name not in {"template_open", "template_save", "template_delete"}:
            return
        shown = r.models["settings"]["values"].get("prompt_tools", {})
        key = args["id"] or None
        stamp = args["revision"] or None
        if not shown.get("available") or bool(key) != bool(stamp):
            return
        if key and not any(row["id"] == key and row["revision"] == stamp for row in shown["items"]):
            self._display("conflict")
            return
        store = c.prompt_templates
        try:
            if name == "template_save":
                if any("\0" in args[k] for k in ("name", "description", "body")):
                    self._display("error")
                    return
                saved = store.save(args["name"], args["description"], args["body"], False,
                                   key, expected=stamp)
                self._display("save", current=_template(saved, include_body=True))
            elif name == "template_open":
                item = next((p for p in store.read().profiles if p.id == key and p.content_hash == stamp), None)
                if item is None:
                    self._display("conflict")
                else:
                    self._display("open", current=_template(item, include_body=True))
            elif name == "template_delete":
                if not confirmed:
                    owner = r.surface_ids["settings"]
                    def remove():
                        if owner == r.surface_ids.get("settings"):
                            self.act(name, args, confirmed=True)
                    r._ask(c.tr("delete_template"), c.tr("delete"), remove, danger=True)
                    return
                store.delete(key, expected=stamp)
                self._display("delete")
        except (PreferenceError, ValueError, OSError) as exc:
            self._display({"profile_limit":"full", "profile_changed":"conflict"}.get(str(exc), "error"))
