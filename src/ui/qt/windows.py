"""Map the existing Win32 physical coordinates onto Qt screen geometry."""

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint, QPointF, QRectF
from PySide6.QtGui import QGuiApplication


def native_bounds(screen):
    box = screen.geometry()
    scale = screen.devicePixelRatio()
    # On Windows Qt scales the monitor dimensions but keeps the monitor origin
    # reported by Windows. Logical screen rectangles can have gaps between them.
    return QRectF(box.x(), box.y(), box.width()*scale, box.height()*scale)


def screen_for_native(point):
    screens = QGuiApplication.screens()
    if point is not None:
        x, y = point
        for screen in screens:
            if native_bounds(screen).contains(QPointF(x, y)):
                return screen
        if screens:
            def distance(screen):
                box = native_bounds(screen)
                dx = max(box.left()-x, 0, x-box.right())
                dy = max(box.top()-y, 0, y-box.bottom())
                return dx*dx + dy*dy
            return min(screens, key=distance)
    return QGuiApplication.primaryScreen()


def from_native(point, screen):
    if point is None:
        return screen.availableGeometry().center()
    origin = screen.geometry().topLeft()
    scale = screen.devicePixelRatio()
    return QPoint(round(origin.x() + (point[0]-origin.x())/scale),
                  round(origin.y() + (point[1]-origin.y())/scale))


def to_native(point, screen):
    origin = screen.geometry().topLeft()
    scale = screen.devicePixelRatio()
    return (round(origin.x() + (point.x()-origin.x())*scale),
            round(origin.y() + (point.y()-origin.y())*scale))


def clamp(point, size, area):
    return QPoint(max(area.left(), min(point.x(), area.right()+1-size.width())),
                  max(area.top(), min(point.y(), area.bottom()+1-size.height())))


def passive_event(widget, message):
    """Avoid click activation. Return HTTRANSPARENT for the shadow and clear margins."""
    msg = wintypes.MSG.from_address(int(message))
    if msg.message == 0x0021:  # WM_MOUSEACTIVATE
        return 3  # MA_NOACTIVATE, deliver the click
    if msg.message == 0x0084:  # WM_NCHITTEST, signed physical screen coords
        x, y = ctypes.c_int16(msg.lParam).value, ctypes.c_int16(msg.lParam >> 16).value
        local = widget.mapFromGlobal(from_native((x, y), widget.screen()))
        if not widget.hit_path().contains(QPointF(local)):
            return -1  # HTTRANSPARENT. Zero-alpha pixels also use layered-window hit testing.
    return None
