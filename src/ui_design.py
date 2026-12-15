"""Shared Tk styling and the three-region capsule renderer."""

import tkinter as tk
from tkinter import font as tkfont, ttk

from ui_tokens import BRAND, SPACE, CAPSULE_SIZE, VoiceState, font_family, palette
from ui_raster import capsule_png, glyph_png, panel_png, round_hit


def ui_scale(widget):
    return max(.75, min(3.0, widget.winfo_fpixels("1i") / 96))


def px(widget, logical):
    return max(1, round(ui_scale(widget) * logical))


def _button_style(parent, theme, primary, compact):
    style = ttk.Style(parent)
    root = parent._root()
    radius = px(parent, 6)
    backing = parent.cget("bg")
    token = f"POButton{theme['surface'][1:]}{backing[1:]}{radius}{'A' if primary else 'B'}"
    if not hasattr(root, "_button_images"):
        root._button_images = {}
    if token not in root._button_images:
        if primary:
            if theme["surface"] == BRAND["secondary"]:
                selected = "#46316D", "#46316D", "#9075C1"
            else:
                selected = "#6031B1", "#6031B1", "#7449BF"
        else:
            selected = theme["surface2"], theme["surface2"], theme["border"]
        variants = (selected, (theme["active"], theme["active"], theme["active_edge"]),
                    (theme["hover"], theme["hover"], theme["accent"]),
                    (selected[0], selected[1], theme["accent"]),
                    (theme["shade"], theme["shade"], theme["border"]))
        # Supply a broad center tile. Tk 8.6 repeats the center pixel-by-pixel
        # when a nine-slice image has a 1 × 1 center.
        width, height = radius * 2 + 72, radius * 2 + 18
        images = tuple(tk.PhotoImage(master=root, data=panel_png(
            width, height, radius, *colors, backing=backing), format="png") for colors in variants)
        root._button_images[token] = images
        normal, hover, pressed, focus, disabled = images
        style.element_create(token + ".face", "image", normal,
                             ("disabled", disabled), ("pressed", pressed), ("focus", focus),
                             ("active", hover), border=radius, width=radius*2+1, height=radius*2+1,
                             sticky="nsew")
    name = token + ("Compact" if compact else "Regular") + theme["font"].replace(" ", "") + ".TButton"
    if not hasattr(root, "_configured_button_styles"):
        root._configured_button_styles = set()
    if name in root._configured_button_styles:
        return name
    root._configured_button_styles.add(name)
    style.layout(name, [(token + ".face", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]})])
    foreground = theme["on_action"] if primary else theme["text"]
    style.configure(name, foreground=foreground, width=0,
                    font=(theme["font"], 9, "bold" if primary else "normal"),
                    padding=(px(parent, 8 if compact else 12), px(parent, 4 if compact else 6)))
    style.map(name, foreground=[("disabled", theme["muted"]),
                                ("!active", foreground), ("active", theme["text"])])
    return name


def button(parent, theme, text, command, *, primary=False, compact=False, icon=None):
    control = ttk.Button(parent, text=text, command=command, cursor="hand2", width=0,
                         style=_button_style(parent, theme, primary, compact))
    if icon:
        color = theme["on_action"] if primary else theme["text"]
        data = glyph_png(icon, px(parent, 16), color, BRAND["lavender"], BRAND["edge_mid"])
        control.glyph = tk.PhotoImage(master=parent, data=data, format="png")
        control.configure(image=control.glyph)
    return control


def heading(parent, theme, title, *, subtitle=None):
    frame = tk.Frame(parent, bg=theme["surface"])
    mark_size = px(frame, 28)
    mark = tk.Label(frame, bg=theme["surface"], borderwidth=0)
    mark.image = tk.PhotoImage(master=mark, data=glyph_png(
        "brand", mark_size, theme["text"], theme["accent"], BRAND["edge_mid"]), format="png")
    mark.configure(image=mark.image)
    mark.pack(side="left", padx=(0, px(frame, 10)))
    column = tk.Frame(frame, bg=theme["surface"])
    column.pack(side="left")
    label = tk.Label(column, text=title, bg=theme["surface"], fg=theme["text"],
                     font=(theme["font"], 13, "bold"), anchor="w")
    label.pack(anchor="w")
    if subtitle:
        tk.Label(column, text=subtitle, bg=theme["surface"], fg=theme["muted"],
                 font=(theme["font"], 9), anchor="w").pack(anchor="w")
    return frame, (frame, mark, column, label)


def card(parent, theme, *, padx=SPACE["sm"], pady=(0, SPACE["sm"])):
    frame = tk.Frame(parent, bg=theme["surface"])
    frame.pack(fill="x", padx=padx, pady=pady)
    backing = tk.Canvas(frame, bg=theme["surface"], borderwidth=0, highlightthickness=0)
    backing.place(relwidth=1, relheight=1)
    body = tk.Frame(frame, bg=theme["surface2"])
    body.pack(fill="x", padx=px(parent, 8), pady=(px(parent, 8), px(parent, 10)))
    radius = px(parent, 10)
    span = radius * 2
    tile = tk.PhotoImage(master=frame, data=panel_png(
        span, span, radius, theme["surface2"], theme["surface2"], theme["border"]), format="png")
    corners = []
    for left, top in ((0, 0), (radius, 0), (0, radius), (radius, radius)):
        part = tk.PhotoImage(master=frame, width=radius, height=radius)
        part.tk.call(part, "copy", tile, "-from", left, top, left + radius, top + radius)
        corners.append(part)

    def paint(event):
        backing.delete("card")
        w, h = event.width, event.height - px(frame, 2)
        if min(w, h) < span:
            return
        fill, edge = theme["surface2"], theme["border"]
        backing.create_rectangle(radius, px(frame, 2), w-radius, event.height,
                                 fill=theme["shade"], outline="", tags="card")
        backing.create_rectangle(radius, 0, w-radius, h, fill=fill, outline="", tags="card")
        backing.create_rectangle(0, radius, w, h-radius, fill=fill, outline="", tags="card")
        for x in (0, w-1):
            backing.create_line(x, radius, x, h-radius, fill=edge, tags="card")
        for y in (0, h-1):
            backing.create_line(radius, y, w-radius, y, fill=edge, tags="card")
        for image, (x, y) in zip(corners, ((0, 0), (w-radius, 0), (0, h-radius), (w-radius, h-radius))):
            backing.create_image(x, y, anchor="nw", image=image, tags="card")

    backing.bind("<Configure>", paint)
    return body


def toolbar_rule(parent, theme):
    return tk.Frame(parent, bg=theme["active_edge"], height=1)


def flow_buttons(parent, controls):
    """Wrap a group at its available width while retaining native button focus."""
    gap = px(parent, 5)
    pending = None

    def layout(event):
        nonlocal pending
        if event.width == pending:
            return
        pending = event.width
        row, col, used = 0, 0, 0
        for control in controls:
            width = control.winfo_reqwidth() + gap
            if col and used + width > event.width:
                row, col, used = row + 1, 0, 0
            control.grid(row=row, column=col, sticky="w", padx=(0, gap), pady=(0, gap))
            col += 1
            used += width

    parent.bind("<Configure>", layout)
    # Request one row of initial height while the containing pane determines width.
    for index, control in enumerate(controls):
        control.grid(row=0, column=index, sticky="w", padx=(0, gap), pady=(0, gap))


def status_style(theme, state):
    foreground, surface = {
        "streaming": ("accent", "active"), "cached": ("accent", "active"),
        "success": ("success", "status_ok"), "copied": ("success", "status_ok"),
        "error": ("error", "status_error"), "timeout": ("warning", "status_warn"),
    }.get(state, ("muted", "shade"))
    return {"fg": theme[foreground], "bg": theme[surface]}


def scrollbar(parent, theme, command):
    style = ttk.Style(parent)
    root = parent._root()
    size = px(parent, 9)
    token = f"PO{theme['surface'][1:]}{size}"
    name = f"{token}.Vertical.TScrollbar"
    if not hasattr(root, "_scrollbar_images"):
        root._scrollbar_images = {}
    if token not in root._scrollbar_images:
        idle = tk.PhotoImage(master=root, data=panel_png(
            size, size+19, size/2, theme["border"], theme["border"], theme["border"], 0), format="png")
        hover = tk.PhotoImage(master=root, data=panel_png(
            size, size+19, size/2, theme["active_edge"], theme["active_edge"], theme["active_edge"], 0), format="png")
        track = tk.PhotoImage(master=root, width=size, height=40)
        track.put(theme["surface"], to=(0, 0, size, 40))
        root._scrollbar_images[token] = idle, hover, track
        style.element_create(f"{token}.thumb", "image", idle, ("active", hover),
                             border=(0, size//2, 0, size//2), sticky="nsew")
        style.element_create(f"{token}.trough", "image", track, sticky="nsew")
        style.layout(name, [(f"{token}.trough", {"sticky": "nsew", "children": [
            (f"{token}.thumb", {"expand": "1", "sticky": "nsew"})]})])
    return ttk.Scrollbar(parent, command=command, orient="vertical", style=name)


def section(parent, theme, title):
    inner = card(parent, theme, pady=(0, SPACE["md"]))
    tk.Label(inner, text=title, bg=theme["surface2"], fg=theme["accent"],
             font=(theme["font"], 10, "bold"), anchor="w").pack(fill="x", pady=(2, SPACE["sm"]))
    return inner


class ScrollPane(tk.Frame):
    def __init__(self, parent, theme, *, height=100):
        super().__init__(parent, bg=theme["surface"])
        self.canvas = tk.Canvas(self, bg=theme["surface"], height=height,
                                highlightthickness=0, borderwidth=0)
        bar = scrollbar(self, theme, self.canvas.yview)
        self.body = tk.Frame(self.canvas, bg=theme["surface"])
        self.item = self.canvas.create_window(0, 0, window=self.body, anchor="nw")
        self.canvas.configure(yscrollcommand=bar.set)
        self.canvas.pack(side="left", expand=True, fill="both")
        bar.pack(side="right", fill="y")
        self.body.bind("<Configure>", self._update_region)
        self.canvas.bind("<Configure>", lambda event: self.canvas.itemconfigure(self.item, width=event.width))
        # Bind at the Toplevel tag so scrolling doesn't affect other windows.
        window = parent.winfo_toplevel()
        for event in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            window.bind(event, self._wheel)

    def _update_region(self, _event):
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _wheel(self, event):
        if event.num in (4, 5):
            units = -1 if event.num == 4 else 1
        else:
            units = -int(event.delta / 120)
        if units:
            self.canvas.yview_scroll(units, "units")


def capsule_region(x, y, width, height):
    """Use the same 20/60/20 cuts for painting and hit testing."""
    inset = max(1, round(height / 18))
    if (not inset <= x < width - inset or not inset <= y < height - inset
            or not round_hit(x - inset, y - inset, width - 2*inset, height - 2*inset)):
        return None
    side = round(width / 5)
    if x < side:
        return "voice"
    if x >= width - side:
        return "settings"
    return "optimize"


class Capsule(tk.Canvas):
    """Draw and dispatch controls. Only a supplied, explicit callback can act."""

    def __init__(self, parent, translator, actions, *, width, height, show_hint, hide_hint, family=None):
        super().__init__(parent, width=width, height=height, highlightthickness=0,
                         borderwidth=0, bg=BRAND["midnight"], takefocus=False)
        self.w, self.h = width, height
        self.family = family or font_family("en")
        self._images = {}
        self._text_font = tkfont.Font(root=self, family=self.family, size=-12, weight="bold")
        self.tr = translator
        self.actions = actions
        self.show_hint, self.hide_hint = show_hint, hide_hint
        self.hovered = self.pressed = self.hint_job = None
        self.voice = VoiceState.DISABLED
        self.optimizing = self.cooldown = False
        self.bind("<Motion>", self._motion)
        self.bind("<Enter>", self._motion)
        self.bind("<Leave>", self._leave)
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.paint()

    def _hint(self, region):
        if region == "voice":
            return self.tr("voice_unavailable" if self.voice is VoiceState.DISABLED else self.voice.value)
        if region == "optimize":
            return self.tr("optimizing" if self.optimizing else "cooldown" if self.cooldown else "optimize")
        return self.tr("settings")

    def _motion(self, event):
        region = capsule_region(event.x, event.y, self.w, self.h)
        if self.hovered == region:
            return
        self._cancel_hint()
        self.hovered = region
        blocked = region == "voice" and self.voice is VoiceState.DISABLED
        self.configure(cursor="hand2" if region and not blocked else "")
        if region:
            self.hint_job = self.after(450, lambda: self.show_hint(self._hint(region)))
        self.paint()

    def _cancel_hint(self):
        if self.hint_job is not None:
            self.after_cancel(self.hint_job)
            self.hint_job = None
        self.hide_hint()

    def _leave(self, _event=None):
        self._cancel_hint()
        self.hovered = self.pressed = None
        self.paint()

    def _press(self, event):
        self._cancel_hint()
        self.pressed = capsule_region(event.x, event.y, self.w, self.h)
        self.paint()

    def _release(self, event):
        region = capsule_region(event.x, event.y, self.w, self.h)
        pressed, self.pressed = self.pressed, None
        self.paint()
        if region is None or region != pressed:
            return
        if region == "optimize" and (self.optimizing or self.cooldown):
            return
        action = "voice_unavailable" if region == "voice" and self.voice is VoiceState.DISABLED else region
        callback = self.actions.get(action)
        if callback is not None:
            callback()

    def set_size(self, width, height):
        if (width, height) != (self.w, self.h):
            self.w, self.h = width, height
            self.configure(width=width, height=height)
            self._images.clear()
            self.paint()

    def _image(self, key, raster, x, y):
        if key not in self._images:
            self._images[key] = tk.PhotoImage(master=self, data=raster(), format="png")
        self.create_image(round(x), round(y), image=self._images[key], anchor="nw")

    def paint(self):
        self.delete("all")
        w, h = self.w, self.h
        side = round(w / 5)
        unit = h / 36
        self._image(("shell", w, h), lambda: capsule_png(
            w, h, top=BRAND["capsule_top"], bottom=BRAND["midnight"], cyan=BRAND["sky"],
            violet=BRAND["violet"], rim=BRAND["edge_mid"]), 0, 0)

        gap = max(3, round(h * .125))
        pill_x = side + gap
        pill_w, pill_h = w - 2 * pill_x, round(h * .70)
        pill_y = round((h - pill_h) / 2)
        disabled = self.cooldown or self.optimizing
        if self.pressed == "optimize" and not disabled:
            variant = BRAND["capsule_pressed"], BRAND["action"], BRAND["lavender"]
        elif self.hovered == "optimize" and not disabled:
            variant = BRAND["capsule_hover"], BRAND["deep_violet"], BRAND["lavender"]
        elif disabled:
            variant = BRAND["secondary"], BRAND["deep_violet"], BRAND["capsule_rim"]
        else:
            variant = BRAND["card"], BRAND["deep_violet"], BRAND["capsule_rim"]
        self._image(("action", pill_w, pill_h, variant),
                    lambda: panel_png(pill_w, pill_h, pill_h / 2, *variant, max(.65, unit), diagonal=True),
                    pill_x, pill_y)
        for x in (side, w - side):
            self.create_line(x, round(h * .24), x, round(h * .76), fill="#596882", width=max(1, unit * .68))

        icon_size = max(12, round(h * .52))
        for region, kind, center in (("voice", "mic", side / 2 + 1),
                                     ("settings", "gear", w - side / 2 - 1)):
            if region in (self.hovered, self.pressed):
                d = max(12, min(side - 4, round(h * .71)))
                tone = BRAND["capsule_pressed"] if region == self.pressed else BRAND["hover"]
                self._image(("feedback", d, tone), lambda: panel_png(
                    d, d, d / 2, tone, BRAND["secondary"], BRAND["capsule_rim"], .75 * unit),
                    center - d / 2, (h - d) / 2)
            color = BRAND["icon"]
            if region == "voice" and self.voice is VoiceState.DISABLED:
                color = BRAND["icon_disabled"]
            elif region == "voice" and self.voice is VoiceState.RECORDING:
                color = "#FDA4AF"
            self._image((kind, icon_size, color), lambda: glyph_png(kind, icon_size, color,
                        BRAND["lavender"], BRAND["edge_mid"]),
                        center - icon_size / 2, (h - icon_size) / 2)

        mark_size = max(10, round(h * .55))
        label_gap = max(2, round(h * .15))
        label = self.tr("optimize")
        font_size = max(8, round(h * .36))
        available = pill_w - 2 * max(3, round(h * .11))
        if available < mark_size + label_gap + font_size * 3:
            mark_size = max(9, min(mark_size, round(available * .31)))
            label_gap = max(2, round(h * .08))
        self._text_font.configure(family=self.family, size=-font_size)
        while (font_size > 7
               and mark_size + label_gap + self._text_font.measure(label) > available):
            font_size -= 1
            self._text_font.configure(size=-font_size)
        text_width = self._text_font.measure(label)
        if mark_size + label_gap + text_width > pill_w - 2:
            # Some Tk builds fall back to a bitmap font that ignores pixel sizes.
            label_gap = 1
            mark_size = max(1, min(mark_size, pill_w - text_width - label_gap - 3))
        mark_x = (w - mark_size - label_gap - text_width) / 2
        self._image(("brand", mark_size), lambda: glyph_png(
            "brand", mark_size, BRAND["snow"], BRAND["lavender"], BRAND["edge_mid"]),
            mark_x, (h-mark_size) / 2)
        self.create_text(round(mark_x + mark_size + label_gap), round(h / 2), anchor="w",
                         text=label, font=self._text_font, tags=("label",),
                         fill=BRAND["muted"] if disabled else BRAND["snow"])
        if self.optimizing or self.voice in (VoiceState.RECORDING, VoiceState.TRANSCRIBING):
            radius = max(1, round(unit * 1.5))
            x = w-side-2*gap if self.optimizing else side-2*radius-2
            y = round(h * .23)
            self.create_oval(x-radius, y-radius, x+radius, y+radius,
                             fill=BRAND["sky"] if self.optimizing else "#FDA4AF", outline="")
