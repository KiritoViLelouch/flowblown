"""Presentation tokens shared by Qt, Tk and the README artwork."""

import sys
from enum import Enum

BRAND = {
    "midnight": "#0B1020", "secondary": "#151C2D", "card": "#222B3E",
    "hover": "#344055", "violet": "#8B5CF6", "action": "#7C3AED",
    "sky": "#38BDF8", "lavender": "#C4B5FD", "snow": "#F8FAFC", "muted": "#94A3B8",
    "selected": "#302748", "action_top": "#9759FC", "action_bottom": "#682DEA",
    "window_shadow": "#060813", "deep_violet": "#2A1E47", "edge_mid": "#6C9EF6", "icon": "#DFE8FA",
    "capsule_top": "#1A253D", "capsule_rim": "#8470BD",
    "capsule_hover": "#30345C", "capsule_pressed": "#433268",
    "icon_disabled": "#B4C0D8",
}
THEMES = {
    "dark": dict(background=BRAND["midnight"], surface=BRAND["secondary"],
                 surface2=BRAND["card"], hover=BRAND["hover"], border="#3C4962",
                 text=BRAND["snow"], muted=BRAND["muted"], accent=BRAND["lavender"],
                 success="#86EFAC", error="#FDA4AF", warning="#FCD34D",
                 active=BRAND["selected"], active_edge="#7664AC", shade="#1C263A",
                 status_ok="#1E3C37", status_error="#48293B", status_warn="#413726"),
    "light": dict(background="#EAE7F6", surface="#FAF9FF",
                  surface2="#F0EDF9", hover="#E7DFFD", border="#D7D0E6",
                  text="#1C1732", muted="#5E5771", accent="#5B21B6",
                  success="#166534", error="#A31643", warning="#854D0E",
                  active="#E9E0FA", active_edge="#B7A0E8", shade="#E9E4F3",
                  status_ok="#E0F2E8", status_error="#F7E1EA", status_warn="#F7EBD6"),
}
SPACE = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}
CAPSULE_SIZE = (164, 36)


class VoiceState(Enum):
    DISABLED = "disabled"
    IDLE = "voice"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"
    READY = "voice_ready"
    ERROR = "voice_error"


def font_family(language):
    if sys.platform == "win32":
        return "Microsoft YaHei UI" if language == "zh-CN" else "Segoe UI"
    return "Noto Sans CJK SC" if language == "zh-CN" else "DejaVu Sans"


def palette(theme, language="en"):
    return {**THEMES.get(theme, THEMES["light"]), "font": font_family(language),
            "action": BRAND["action"], "on_action": BRAND["snow"],
            "action_top": BRAND["action_top"], "action_bottom": BRAND["action_bottom"]}
