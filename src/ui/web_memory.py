"""Settings and Memory Center adapter. Distillation never runs from a read or a local toggle."""

import json
from pathlib import Path
import sqlite3
from uuid import uuid4

from aoi.adaptation import SAFE_EXAMPLE, compile_snapshot
from aoi.evidence import LIVE
from aoi.imports import preview
from aoi.manage import DEFAULTS
from aoi import impressions, portrait
from aoi.store import scope
from model_client import MODELS, ModelError
from .web_settings import build_label

FLAGS = ("enabled", "learn", "apply", "learn_selected", "personal_examples", "personal_send",
         "cloud_selected", "retain_full", "external_examples")
BUDGET = {"requests": "request_limit", "tokens": "token_limit", "cost_limit": "cost_limit",
          "input_price": "input_price", "output_price": "output_price"}
ERRORS = (sqlite3.Error, OSError, ValueError, KeyError, TypeError, ModelError)
EXPECTED_ERRORS = {"portrait_private", "portrait_evidence", "impression_input", "impression_private",
                   "impression_stale", "impression_duplicate", "impression_limit"}


class MemoryActions:
    def __init__(self, ui):
        self.ui = ui
        self.core = ui.core
        self.busy = False
        self.report = ""
        self.scopes = {}
        self._read_epoch = 0
        self._reading = False
        self._queued = None
        self._import_binding = None

    def cancel_read(self):
        self._read_epoch += 1
        self._queued = None
        self.scopes = {}
        self._import_binding = None

    def _read(self, surface, blank, complete, *, portrait_context=None):
        """Only one store reader. Navigation supersedes queued work, even A -> B -> A."""
        self.cancel_read()
        self.ui._show(surface, {**blank, "loading": True})
        self._queued = (self._read_epoch, surface, self.ui.surface_ids.get(surface), complete, portrait_context)
        self._start_read()

    def _start_read(self):
        if self._reading or self.busy or not self._queued or self.ui.closed:
            return
        epoch, surface, identifier, complete, portrait_context = self._queued
        self._queued = None
        self._reading = True

        def finish(data):
            self._reading = False
            if (not self.ui.closed and epoch == self._read_epoch and identifier
                    and self.ui.surface_ids.get(surface) == identifier):
                complete(data)
            self._start_read()

        def worker():
            try:
                data = self.core.aoi_memory.digest()
            except Exception as exc:
                self.core.log(f"memory summary failed: {type(exc).__name__}")
                data = None
            if data is not None and portrait_context is not None:
                try:
                    data["portrait"] = portrait.digest(self.core.aoi_store, *portrait_context)
                except ERRORS as exc:
                    self.core.log(f"portrait summary failed: {type(exc).__name__}")
            self.ui.post(lambda: finish(data))
        self.ui.submit(worker)

    def failed(self):
        self.ui.notice(self.core.tr("aoi_failed"), "warn")

    def privacy(self, model):
        self._read("settings", model, lambda data: self._privacy_ready(model, data))

    def _privacy_ready(self, model, data):
        tr = self.core.tr
        try:
            policy, semantic = data["policy"], data["semantic"]
            values = {k: bool(policy.get(k, DEFAULTS[k])) for k in FLAGS}
            values.update(retain_days=policy.get("retain_days", 90), target_ai=policy.get("target_ai") or "")
            audit = json.loads(policy["last_injection"]) if policy.get("last_injection") else None
            summary = tr("aoi_audit", rules=len(data["rules"]), learned=policy.get("last_learned") or "—",
                         applied=tr("aoi_last_injection", **audit) if audit else "—",
                         **{key: data.get(key, 0) for key in ("tokens", "cost", "jobs", "uncertain", "pending")})
            cloud = {name: int(semantic.get(key) or 0) for name, key in BUDGET.items()}
            stage = semantic.get("recent_status")
            cloud.update(enabled=bool(semantic.get("enabled")), model=semantic.get("model_id") or "",
                         status=tr("aoi_job_"+stage) if stage else "")
            sources = [dict(id=row["namespace"], allowed=bool(row["allow_cloud"]),
                            label=tr("aoi_source_row", number=i, count=row["events"],
                                     dates=f'{row["oldest"] or "—"} / {row["newest"] or "—"}'))
                       for i, row in enumerate(data.get("sources", [])[:500], 1)]
            model["values"]["privacy"] = dict(policy=values, summary=summary, cloud=cloud,
                                               sources=sources, choices=list(MODELS),
                                               live_revoked=bool(data.get("live_revoked")))
        except ERRORS:
            self.failed()
        self.ui._show("settings", model)

    def show(self):
        current = self.core.continuation_settings()
        context = (current.scenario, current.project) if current.profile_available else None
        self._read("memory", dict(page="memory", state=self.ui.memory_state, build=build_label(),
                                  preferences=[], examples=[], scopes=[], suppressed=[], templates=[],
                                  local=False, consented=False, report="", portrait_import=None), self._memory_ready,
                   portrait_context=context)

    def _memory_ready(self, data):
        tr = self.core.tr
        try:
            policy = data["policy"]
            self.scopes = {"scenario": scope("scenario", self.core.get_scenario() or "development")}
            project = self.core.active_prompt_profile()
            if project:
                self.scopes["project"] = scope("project", project.id)
            if policy.get("target_ai"):
                self.scopes["target"] = scope("target_ai", policy["target_ai"])
            self.scopes["global"] = scope("global")
            prefs = []
            for rule in data["rules"][:250]:
                paused = bool(rule.get("user_paused") or rule.get("conflict_hold"))
                status = "paused" if paused else rule.get("status", "active")
                detail = tr("aoi_rule_state", scope=rule.get("scope_key", ""), status=tr("aoi_state_"+status),
                            source=tr("aoi_source_"+rule.get("source", "manual")), groups=rule["groups"],
                            days=rule.get("days", 0), opposed=rule.get("opposed", 0))
                prefs.append(dict(id=str(rule["id"]), title=rule["rule_text"], evidence_count=rule["groups"],
                                  paused=paused, pinned=bool(rule.get("is_pinned")), detail=detail))
            examples = [dict(id=row["example_uid"], label=f'{row["scope_key"]} · {row["ideal_output"]}'[:8192])
                        for row in data["examples"]]
            model = dict(page="memory", state=self.ui.memory_state, preferences=prefs, examples=examples,
                         build=build_label(), local=bool(policy.get("enabled") and policy.get("learn")),
                         consented=bool(data["semantic"].get("enabled") and policy.get("cloud_selected")),
                         scopes=[dict(id=k, label=tr("aoi_global" if k == "global" else "aoi_this_"+k))
                                 for k in self.scopes],
                         suppressed=[dict(id=str(r["id"]), label=r["normalized_text"]) for r in data.get("suppressed", [])],
                         templates=[dict(id=k, label=tr("aoi_example_"+k)) for k in SAFE_EXAMPLE],
                         report=self.report[:32000], loading=False, portrait_import=None)
            scenario = self.core.get_scenario() or "development"
            if data.get("portrait") and data["portrait"]["scope"] == portrait.distinct_scope(
                    scenario, project.id if project else None):
                model["portrait"] = dict(data["portrait"], context=tr("impression_context",
                    scenario=tr("scene_" + scenario),
                    project=project.name if project else tr("impression_no_project")))
            self.ui._show("memory", model)
        except ERRORS:
            # Keep navigation usable even when the local store cannot be opened.
            self.ui._show("memory", dict(page="memory", state="prefs", build=build_label(),
                                         report=tr("aoi_failed"), loading=False))
            self.failed()

    def _run(self, work, done=None, *, tutorial_events=()):
        if self.busy:
            return
        ui = self.ui
        tutorial_epoch = ui.tutorial.epoch if tutorial_events else None
        origin = (ui.settings_page, ui.surface_ids.get("memory" if ui.settings_page == "memory" else "settings"))
        self.busy = True

        def finish(ok, value=None, error=""):
            self.busy = False
            if ok and value is not False:
                ui._refresh_continuation_settings()
            if self._queued:
                # Re-read after a pending change. Never restore old consent or evidence into
                # another visit to the same page, even if the user went back in the meantime.
                self._start_read()
                if not ok or value is False:
                    self.failed()
                return
            if ui.closed or origin[0] != ui.settings_page or origin[1] not in ui.surface_ids.values():
                return
            if not ok or value is False:
                if error in EXPECTED_ERRORS:
                    if error in {"portrait_evidence", "impression_stale"}:
                        self.show()
                    ui.notice(self.core.tr(error), "warn")
                else:
                    self.failed()
                return
            if tutorial_events:
                ui.tutorial.record(*tutorial_events, epoch=tutorial_epoch)
            if done:
                done(value)
            else:
                self.report = ""
                ui._show_settings()
                ui.notice(self.core.tr("aoi_ready"), "ok")

        def worker():
            try:
                value = work()
            except ValueError as exc:
                code = exc.args[0] if exc.args and exc.args[0] in EXPECTED_ERRORS else ""
                ui.post(lambda: finish(False, error=code))
            except Exception as exc:
                self.core.log(f"memory operation failed: {type(exc).__name__}")
                ui.post(lambda: finish(False))
            else:
                ui.post(lambda: finish(True, value))
        ui.submit(worker)

    def _display(self, value):
        self.report = value or self.core.tr("aoi_empty")
        self.show()

    def act(self, surface, name, args):
        if self.ui.models.get(surface, {}).get("loading"):
            return
        if self.busy:
            self.ui.notice(self.core.tr("aoi_working"))
            return
        try:
            if surface == "settings" and self.ui.settings_page == "privacy":
                self._privacy_action(name, args)
            elif surface == "memory":
                self._memory_action(name, args)
        except ERRORS:
            self.failed()

    def _privacy_action(self, name, args):
        ui, tr, memory = self.ui, self.core.tr, self.core.aoi_memory
        current = ui.models["settings"]["values"]["privacy"]
        if name == "memory_policy":
            changes = {k: v for k, v in args.items() if current["policy"][k] != v}
            if not changes:
                return
            if not args["personal_examples"]:
                changes["personal_send"] = False
            if changes.get("target_ai") == "":
                changes["target_ai"] = None
            def save():
                self._run(lambda: memory.configure(**changes))
            if any(k in changes for k in ("personal_send", "personal_examples", "retain_full",
                                          "external_examples", "cloud_selected", "apply")):
                ui._ask(tr("web_policy"), tr("web_apply"), save, danger=True)
            else:
                save()
        elif name == "memory_learn":
            self._run(memory.learn_now)
        elif name == "memory_clear":
            ui._ask(tr("aoi_confirm_clear"), tr("aoi_clear"), lambda: self._run(memory.clear), danger=True)
        elif name == "memory_authorize" and args["model"] in MODELS and all(args.values()):
            ui._ask(tr("aoi_confirm_semantic", provider=args["model"]), tr("aoi_semantic_enable"),
                    lambda: self._run(lambda: memory.authorize_semantic(**args)))
        elif name == "memory_pause":
            self._run(memory.pause_semantic)
        elif name == "memory_run" and current["cloud"]["enabled"]:
            ui._ask(tr("aoi_run_semantic") + " · " + current["cloud"]["model"], tr("aoi_run_semantic"),
                    lambda: self._run(lambda: memory.learn_now(semantic=True)))
        elif name == "memory_source":
            uid, op = args["id"], args["operation"]
            if op == "resume_local":
                if (self.ui.settings_page != "privacy" or uid != LIVE
                        or not current.get("live_revoked")
                        or any(item["id"] == uid for item in current.get("sources", []))):
                    return
                if not current["policy"]["enabled"]:
                    ui.notice(tr("aoi_resume_local_disabled"), "warn")
                    return
                ui._ask(tr("aoi_confirm_resume_local"), tr("aoi_resume_local"),
                        lambda: self._run(memory.resume_local))
                return
            if not any(item["id"] == uid for item in current["sources"]):
                return
            if op == "revoke":
                ui._ask(tr("aoi_confirm_source"), tr("delete"), lambda: self._run(lambda: memory.revoke(uid)), danger=True)
            elif op == "permit":
                ui._ask(tr("aoi_confirm_cloud_source"), tr("aoi_permit_source"),
                        lambda: self._run(lambda: memory.permit_source(uid, True)))
            else:
                self._run(lambda: memory.permit_source(uid, False))
        elif name == "memory_file":
            self._file(args, current["policy"]["enabled"])

    def _file(self, args, enabled):
        tr, memory = self.core.tr, self.core.aoi_memory
        kind = args["kind"]
        # Only the shell file picker can add a path. Existing files are never overwritten.
        path = Path(self.core.HISTORY_PATH if kind == "legacy" else args["path"])
        if not path.is_absolute() or str(path).startswith("\\\\"):
            raise ValueError()
        if kind in {"backup", "export"}:
            if path.suffix.lower() != (".db" if kind == "backup" else ".json"):
                raise ValueError()
            self._run(lambda: memory.store.backup(path) if kind == "backup" else memory.export(path))
            return
        if not enabled:
            self.ui.notice(tr("aoi_turn_on"), "warn")
            return
        profile = self.core.active_prompt_profile()
        project = profile.id if profile else None
        attested = kind == "legacy" and args["attested"]

        def ready(batch):
            counts = batch.counts
            labels = ("total", "verified", "attested", "selected", "unknown", "non_human",
                      "trusted_dates", "missing_dates", "filtered")
            keys = ("seen", "human_verified", "user_attested", "user_selected_draft", "unknown", "non_human",
                    "trusted_date", "unknown_date", "filtered")
            message = tr("aoi_preview", **{label: counts.get(key, 0) for label, key in zip(labels, keys)})
            self.ui._ask(message, tr("aoi_import_file"), lambda: self._run(
                lambda: memory.import_batch(batch, project, args["generalize"] and project is None)))
        self._run(lambda: preview(path, legacy=kind == "legacy", attested=attested,
                                  local_time=attested and args["local_time"]), ready)

    def _memory_action(self, name, args):
        ui, tr, m = self.ui, self.core.tr, self.core.aoi_memory
        model = ui.models["memory"]
        uid = args.get("id")
        def has(field):
            return any(item["id"] == uid for item in model.get(field, []))
        if name == "memory_view":
            ui.memory_state = args["state"]
            self.report = ""
            self.show()
        elif name.startswith("portrait_import_"):
            self._import_action(name, args)
        elif name == "portrait_impression":
            self._impression_action(args)
        elif name.startswith("portrait_") or (name == "memory_file" and args.get("kind") == "portrait_export"):
            self._portrait_action(name, args, model.get("portrait"))
        elif name == "memory_local":
            self._run(lambda: m.configure(learn=args["enabled"]))
        elif name == "memory_evidence" and has("preferences"):
            def evidence():
                return "\n\n".join(f'{tr("aoi_polarity_"+row["polarity"])} · {row["event_date"] or "—"} · '
                                   f'{row["source_origin"]}\n{row["source_excerpt"]}'
                                   for row in m.evidence_for(int(uid)))
            self._run(evidence, self._display)
        elif name == "memory_rule":
            op = args["operation"]
            if op == "relearn" and has("suppressed"):
                self._run(lambda: m.allow_relearn(int(uid)))
            elif op != "relearn" and has("preferences"):
                def apply():
                    self._run(lambda: m.rule_action(int(uid), op))
                if op in {"delete", "forget"}:
                    ui._ask(tr("aoi_confirm_rule"), tr("delete"), apply, danger=True)
                else:
                    apply()
        elif name == "memory_edit" and (not uid or has("preferences")):
            target = None if uid else self.scopes[args["scope"]]
            self._run(lambda: m.rule_edit(args["text"], target, int(uid) if uid else None))
        elif name == "memory_preview":
            scenario = self.core.get_scenario() or "development"
            profile = self.core.active_prompt_profile()
            def sample():
                snap = compile_snapshot(m.store, args["text"], scenario, profile.id if profile else None)
                if snap:
                    return "\n\n".join([item.text for item in snap.rules] +
                                       [f"{item.text} → {item.output}" for item in snap.examples])
            self._run(sample, self._display)
        elif name == "memory_example":
            key, target = args["template"], self.scopes[args["scope"]]
            ui._ask(tr("aoi_confirm_example", text=SAFE_EXAMPLE[key][1]), tr("aoi_add_example"),
                    lambda: self._run(lambda: m.create_example(key, target, True)))
        elif name == "memory_remove" and has("examples"):
            ui._ask(tr("aoi_delete_example") + "?", tr("delete"), lambda: self._run(
                lambda: m.delete_example(uid)), danger=True)

    def _binding(self, data):
        return (self._read_epoch, self.ui.surface_ids.get("memory"), data["scope"], data["revision"])

    def _binding_current(self, binding):
        data = self.ui.models.get("memory", {}).get("portrait")
        if self.ui.closed or self.ui.settings_page != "memory" or not data or self._binding(data) != binding:
            return False
        settings = self.core.continuation_settings()
        return settings.profile_available and portrait.distinct_scope(settings.scenario, settings.project) == binding[2]

    def _render_import(self, stage=None):
        self.ui._show("memory", dict(self.ui.models["memory"], portrait_import=stage))

    def _import_action(self, name, args):
        ui, tr = self.ui, self.core.tr
        model = ui.models["memory"]
        if not (data := model.get("portrait")):
            return
        binding = self._binding(data)
        stage = model.get("portrait_import")
        if name == "portrait_import_open":
            if self._binding_current(binding):
                self._import_binding = (binding, ui.clock() + 900, ui.tutorial.epoch)
                questions = {source: impressions.question(source, self.core.UI_LANGUAGE.startswith("zh"))
                             for source in impressions.SOURCES}
                self._render_import(dict(stage="paste", token=uuid4().hex, prompts=questions))
            else:
                self.show()
            return
        if not stage or args["token"] != stage["token"]:
            return

        def current():
            return (self._import_binding is not None and self._import_binding[0] == binding
                    and ui.clock() < self._import_binding[1] and self._binding_current(binding)
                    and ui.models.get("memory", {}).get("portrait_import") is stage)

        if not current():
            self.show()
            ui.notice(tr("impression_stale"), "warn")
            return
        if name == "portrait_import_cancel":
            self._import_binding = None
            self._render_import()
        elif name == "portrait_import_copy" and stage["stage"] == "paste":
            try:
                if self.core.set_clipboard_text(stage["prompts"][args["source"]]) is False:
                    ui.notice(tr("impression_copy_failed"), "warn")
                else:
                    ui.notice(tr("copied"), "ok")
            except (OSError, RuntimeError, UnicodeError):
                ui.notice(tr("impression_copy_failed"), "warn")
        elif name == "portrait_import_preview" and stage["stage"] == "paste":
            try:
                rows, blocked = impressions.preview(args["text"])
            except ValueError as exc:
                ui.notice(tr(exc.args[0]), "warn")
                return
            self._render_import(dict(stage="review", token=uuid4().hex, source=args["source"],
                                     rows=rows, blocked=blocked))
        elif name == "portrait_import_save" and stage["stage"] == "review":
            rows, allowed = args["rows"], {row["id"] for row in stage["rows"]}
            ids = {row["id"] for row in rows}
            if not rows or len(ids) != len(rows) or not ids <= allowed:
                ui.notice(tr("impression_input"), "warn")
                return
            try:
                for row in rows:
                    impressions.checked_text(row["text"])
            except ValueError as exc:
                ui.notice(tr(exc.args[0]), "warn")
                return

            import_epoch = self._import_binding[2]

            def accept():
                def save():
                    impressions.import_rows(self.core.aoi_store, data["scope"], data["revision"],
                                            stage["source"], rows, current=current)
                    self.core.aoi_evidence.refresh()
                events = ("impression_import",) if import_epoch is ui.tutorial.epoch else ()
                self._run(save, tutorial_events=events)
            ui._ask(tr("impression_confirm_save", count=len(rows)), tr("impression_save"), accept)

    def _impression_action(self, args):
        ui, tr, memory = self.ui, self.core.tr, self.core.aoi_memory
        data = ui.models["memory"].get("portrait")
        if data is None or data["revision"] != args["revision"]:
            return
        row = next((item for item in data["impressions"] if item["id"] == args["id"]), None)
        if row is None:
            return
        binding = self._binding(data)
        operation, style = args["operation"], args.get("style")

        def apply():
            def work():
                impressions.update(memory.store, data["scope"], data["revision"], row["id"], operation,
                                   current=lambda: self._binding_current(binding), style=style,
                                   text=args.get("text"), field=args.get("field"))
                memory.evidence.refresh()
            legacy = {"edit": "portrait_correct", "pause": "portrait_pause"}.get(operation)
            self._run(work, tutorial_events=("impression_control", legacy))

        if operation == "adopt":
            if not row["confirmed"] or row["field"] != "style" or row["paused"] or style not in portrait.STYLES:
                return
            ui._ask(tr("portrait_approve", style=tr("portrait_style_"+style)), tr("portrait_confirm"), apply)
        elif operation == "resume" and row["style"]:
            ui._ask(tr("portrait_approve", style=tr("portrait_style_"+row["style"])), tr("portrait_confirm"), apply)
        elif operation == "forget":
            ui._ask(tr("impression_confirm_forget"), tr("aoi_forget"), apply, danger=True)
        else:
            apply()

    def _portrait_action(self, name, args, data):
        if not data:
            return
        ui, tr, memory = self.ui, self.core.tr, self.core.aoi_memory
        settings = self.core.continuation_settings()
        scope_key = data["scope"]
        if not settings.profile_available or portrait.distinct_scope(settings.scenario, settings.project) != scope_key:
            self.show()
            return

        def run(work, *, tutorial_event=None):
            def apply():
                current = self.core.continuation_settings()
                if not current.profile_available or portrait.distinct_scope(current.scenario, current.project) != scope_key:
                    return False
                result = work()
                memory.evidence.refresh()
                return result
            self._run(apply, tutorial_events=(tutorial_event,) if tutorial_event else ())

        if name == "portrait_policy":
            changes = {key: args[key] for key in portrait.FLAGS if bool(data["policy"][key]) != args[key]}
            if changes:
                paused = any(changes.get(key) is False for key in ("portrait_learn", "portrait_apply"))
                run(lambda: memory.configure(**changes), tutorial_event="portrait_pause" if paused else None)
        elif name == "portrait_save":
            changed = args["text"].strip() != data.get("notes", {}).get(args["key"])
            run(lambda: portrait.set_note(memory.store, scope_key, args["key"], args["text"]),
                tutorial_event="portrait_correct" if changed else None)
        elif name in {"portrait_approve", "portrait_manual", "portrait_forget"}:
            key, operation = args["key"], name.removeprefix("portrait_")
            if operation == "forget":
                ui._ask(tr("portrait_forget"), tr("aoi_forget"), lambda: run(
                    lambda: portrait.edit_choice(memory.store, scope_key, key, operation)), danger=True)
            elif key in portrait.STYLES:
                ui._ask(tr("portrait_approve", style=tr("portrait_style_"+key)), tr("portrait_confirm"), lambda: run(
                    lambda: portrait.edit_choice(memory.store, scope_key, key, operation),
                    tutorial_event="portrait_correct" if operation == "manual" else None))
        elif name == "portrait_clear":
            ui._ask(tr("portrait_confirm_clear"), tr("delete"), lambda: run(
                lambda: portrait.clear_all(memory.store)), danger=True)
        elif name == "memory_file":
            path = Path(args["path"])
            if not path.is_absolute() or str(path).startswith("\\\\") or path.suffix.lower() != ".json":
                raise ValueError("portrait_export_path")

            def export():
                summary = portrait.digest(memory.store, settings.scenario, settings.project)
                content = {key: summary[key] for key in ("samples", "sources", "latest", "habits", "notes", "impressions")}
                with path.open("x", encoding="utf-8") as out:
                    json.dump({"schema_version": 2, **content}, out, ensure_ascii=False, indent=2)
            run(export)
