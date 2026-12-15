"""Live data for Settings. Only allow-listed, displayable fields cross the UI bridge."""

from hashlib import sha256
import json
import os
from pathlib import Path

from model_client import MODELS
from product import DISPLAY
from prompt_profiles import PreferenceError, atomic_text
from .qt.design import model_name


def is_demo():
    return os.environ.get("PROMPT_OPT_OFFLINE_DEMO") == "1"


def is_live():
    return not is_demo() and os.environ.get("PROMPT_OPT_PORTABLE_LIVE") == "1"


def build_label():
    backend = "WebView2 · Offline demo" if is_demo() else "WebView2"
    return f"{DISPLAY} · {os.environ.get('PROMPT_OPT_BUILD', 'dev')[:10]} · {backend}"


class SettingsActions:
    def _model_values(self):
        c = self.core
        stats = c.load_model_stats()
        providers = {}
        catalog = []
        for identity in MODELS:
            provider = identity.partition(":")[0]
            if provider not in providers:
                providers[provider] = self._provider(provider)["key_stored"]
            record = stats.get(identity)
            measured = record if isinstance(record, dict) and record.get("ok") else {}
            seconds = measured.get("total_sec")
            score = measured.get("quality_score")
            metrics = c.tr("metrics", speed=f"{seconds:g} s" if type(seconds) in (float, int) else c.tr("untested"),
                           quality=str(score) if type(score) in (float, int) else c.tr("unverified"),
                           cost=c.tr("unverified"))
            catalog.append(dict(id=identity, title=model_name(identity), provider=provider,
                                configured=providers[provider], metrics=metrics))
        model = dict(catalog=catalog, slots=[dict(model=c.slot_model(i),
                     detail=c.VERBOSITY_RULES[c.slot_verbosity(i)]) for i in range(c.active_slots())])
        keyboard = getattr(c, "_web_hotkeys", None)
        view = keyboard.view() if keyboard else None
        if isinstance(view, dict):
            shortcuts = view.get("shortcuts")
            shortcut_states = view.get("shortcut_states")
            if (isinstance(shortcuts, dict) and isinstance(shortcut_states, dict)
                    and {"optimize", "settings", "predict"} <= shortcuts.keys()
                    and len(shortcut_states) == 5):
                model["shortcuts"] = shortcuts
                model["shortcut_states"] = shortcut_states
        return model

    def _models_action(self, name, args):
        c = self.core
        if self.settings_page != "models":
            return
        if name == "refresh_models":
            c.load_model_stats(refresh=True)
        elif name == "diversify":
            if c.active_slots() > 1 and not c.same_model_mode():
                c.diversify_slots()
        else:
            index, value = args["index"], args["value"]
            if not 0 <= index < c.active_slots() or c.same_model_mode() and (index or name == "slot_detail"):
                return
            if name == "slot_model" and value in MODELS:
                ok = c.set_slot_model(index, value)
            elif name == "slot_detail" and value in {"quick", "deep"}:
                ok = c.set_slot_verbosity(index, "简要" if value == "quick" else "详细")
            else:
                return
            if not ok:
                self.notice(c.tr("save_error"), "warn")
        self._show_settings()

    def _shortcut_values(self):
        c = self.core
        side = str(c._cfg.get("mouse_side_button", c.MOUSE_SIDE_BUTTON)).lower()
        keyboard = getattr(c, "_web_hotkeys", None)
        bindings = keyboard.view() if keyboard else dict(shortcuts=dict(
            optimize=c.optimize_shortcut(), settings="Ctrl+Shift+Alt+O", predict="Ctrl+Shift+Alt+I"))
        return dict(mouse_side_button=side if side in {"xbutton1", "xbutton2"} else "off",
                    swallow_side_button=c._boolean_setting("swallow_side_button"), uia=bool(c.UIA_OK),
                    **bindings)

    def _profiles_data(self, model):
        c = self.core
        try:
            profiles = c.prompt_profiles.read()
            style = c.style_preferences.read()
            self._style_snapshot = style
            model["profiles"] = [dict(id=p.id, name=p.name, description=p.description,
                                      enabled=p.enabled, active=profiles.active_profile_id == p.id)
                                 for p in profiles.profiles[:100]]
            if getattr(self, "_editing_profile", None):
                for item in model["profiles"]:
                    if item["id"] == self._editing_profile:
                        item["instructions"] = next(p.instructions for p in profiles.profiles if p.id == item["id"])
            model["style_entries"] = list(style.entries)
            model["values"].update(style_enabled=style.enabled, legacy_style=c.legacy_style_profile()[:20000])
        except (PreferenceError, OSError, ValueError):
            self.notice(c.tr("save_error"), "warn")

    def _profile_action(self, name, args, *, confirmed=False):
        if self.settings_page != "profiles":
            return
        c = self.core
        try:
            identity = args.get("id") or None
            if identity and not any(item["id"] == identity for item in self.models["settings"].get("profiles", [])):
                return
            self._editing_profile = None
            if name == "profile_edit":
                self._editing_profile = identity
            elif name in {"profile_select", "profile_clear"}:
                c.prompt_profiles.select(identity)
            elif name == "profile_save":
                c.prompt_profiles.save(args["name"], args["description"], args["instructions"],
                                       args["enabled"], identity)
            elif name == "profile_delete":
                if not confirmed:
                    self._ask(c.tr("web_delete_profile"), c.tr("delete"),
                              lambda: self._profile_action(name, args, confirmed=True), danger=True)
                    return
                c.prompt_profiles.delete(identity)
            elif name == "style_remember":
                c.style_preferences.remember(args["text"])
            elif name == "style_save":
                c.style_preferences.save(args["text"].splitlines(), args["enabled"], expected=self._style_snapshot)
            self._show_settings()
        except (PreferenceError, OSError, ValueError):
            self.notice(c.tr("save_error"), "warn")

    def _history(self):
        c = self.core
        if not c.HISTORY_ENABLED:
            return []
        try:
            with c._history_lock:
                lines = Path(c.HISTORY_PATH).read_text(encoding="utf-8").splitlines()[-500:]
        except (OSError, UnicodeError):
            return []
        rows = []
        for line in reversed(lines):
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if not isinstance(item, dict):
                continue
            outcome = item.get("outcome", "unconfirmed")
            if outcome not in c.HISTORY_OUTCOMES.values():
                continue
            if self.history_filter == "all" or outcome == self.history_filter:
                rows.append(dict(id=sha256(line.encode()).hexdigest(), app=str(item.get("app", "")),
                                 outcome=outcome, date=str(item.get("ts", ""))[:64],
                                 preview=str(item.get("result", ""))[:180]))
        return rows

    def _delete_history(self, identity=None):
        if self.settings_page != "history":
            return
        c = self.core
        ids = {item["id"] for item in self.models["settings"].get("history", [])}
        if not ids or identity is not None and identity not in ids:
            return
        if identity:
            ids = {identity}
        def delete():
            try:
                with c._history_lock:
                    path = Path(c.HISTORY_PATH)
                    lines = path.read_text(encoding="utf-8").splitlines()
                    atomic_text(path, "".join(line + "\n" for line in lines if sha256(line.encode()).hexdigest() not in ids))
                self._show_settings()
            except (OSError, ValueError):
                self.notice(c.tr("save_error"), "warn")
        self._ask(c.tr("web_clear_history"), c.tr("delete"), delete, danger=True)
