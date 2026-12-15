"""Small, dependency-free rasterizer for Tk 8.6 visual surfaces and glyphs."""

from functools import lru_cache
from math import cos, hypot, pi, sin
from struct import pack
import zlib


@lru_cache(maxsize=64)
def rgb(color):
    return tuple(bytes.fromhex(color.removeprefix("#")))


def mix(start, end, amount):
    return tuple(round(a + (b - a) * amount) for a, b in zip(start, end))


def _coverage(distance):
    return min(1.0, max(0.0, 0.5 - distance))


def _round_distance(x, y, width, height, radius):
    dx = abs(x - width / 2) - (width / 2 - radius)
    dy = abs(y - height / 2) - (height / 2 - radius)
    return hypot(max(dx, 0), max(dy, 0)) + min(max(dx, dy), 0) - radius


def round_hit(x, y, width, height):
    return _round_distance(x, y, width, height, height / 2) <= 0


def _png(width, height, pixels):
    def chunk(kind, data):
        return pack(">I", len(data)) + kind + data + pack(">I", zlib.crc32(kind + data))

    stride = 4 * width
    rows = b"".join(b"\0" + pixels[start:start + stride]
                    for start in range(0, len(pixels), stride))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", pack(">2I5B", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 4)) + chunk(b"IEND", b""))


@lru_cache(maxsize=128)
def panel_png(width, height, radius, top, bottom, outline, stroke=1.0, *, diagonal=False, backing=None):
    """An antialiased rounded gradient panel. Use at its final pixel dimensions."""
    radius = min(radius, width / 2, height / 2)
    start, end, edge = rgb(top), rgb(bottom), rgb(outline)
    underlying = rgb(backing) if backing is not None else None
    pixels = bytearray()
    for y in range(height):
        fill = mix(start, end, (y + .5) / height)
        for x in range(width):
            distance = _round_distance(x + .5, y + .5, width, height, radius)
            outer = _coverage(distance)
            if outer == 0:
                pixels.extend((*underlying, 255) if underlying is not None else (0, 0, 0, 0))
                continue
            if diagonal:
                fill = mix(start, end, ((x + .5) / width + (y + .5) / height) / 2)
            inner = _coverage(distance + stroke) / outer
            tone = fill if inner == 1 else edge if inner == 0 else mix(edge, fill, inner)
            if underlying is not None:
                pixels.extend((*mix(underlying, tone, outer), 255))
            else:
                pixels.extend((*tone, round(outer * 255)))
    return _png(width, height, pixels)


@lru_cache(maxsize=32)
def capsule_png(width, height, *, top, bottom, cyan, violet, rim):
    """Keep a soft halo just outside the rim, inside the window's rounded region."""
    unit = max(.65, min(height / 36, 3.0))
    inset, stroke = 2.15 * unit, 1.24 * unit
    inner_width, inner_height = width - inset * 2, height - inset * 2
    pixels = bytearray()
    edge_colors = []
    for x in range(width):
        fraction = x / max(width - 1, 1)
        left, right, amount = ((cyan, rim, fraction * 2) if fraction < .5
                               else (rim, violet, (fraction - .5) * 2))
        edge_colors.append(mix(rgb(left), rgb(right), amount))
    for y in range(height):
        fill = mix(rgb(top), rgb(bottom), min(1.0, max(0.0, (y - inset) / inner_height)))
        for x, edge in enumerate(edge_colors):
            distance = _round_distance(x + .5 - inset, y + .5 - inset,
                                       inner_width, inner_height, inner_height / 2)
            outer = _coverage(distance)
            if outer == 0:
                # Smooth opacity at the outside of the colored outline.
                glow = max(0.0, 1 - distance / (2.55 * unit))
                pixels.extend((*edge, round(57 * glow * glow)))
                continue
            inner = _coverage(distance + stroke) / outer
            tone = fill if inner == 1 else edge if inner == 0 else mix(edge, fill, inner)
            pixels.extend((*tone, round(outer * 255 + (1 - outer) * 36)))
    return _png(width, height, pixels)


def _stroke(points, width):
    half = width / 2
    limit = half * half
    segments = []
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        dx, dy = bx - ax, by - ay
        segments.append((ax, ay, dx, dy, 1 / (dx*dx + dy*dy),
                         min(ax, bx) - half, max(ax, bx) + half,
                         min(ay, by) - half, max(ay, by) + half))

    def inside(x, y):
        for ax, ay, dx, dy, inv_length, left, right, top, bottom in segments:
            if not left <= x <= right or not top <= y <= bottom:
                continue
            px, py = x - ax, y - ay
            fraction = min(1, max(0, (px*dx + py*dy) * inv_length))
            rx, ry = px - fraction*dx, py - fraction*dy
            if rx*rx + ry*ry <= limit:
                return True
        return False
    return inside


def _polygon(points):
    edges = tuple(zip(points, points[1:] + points[:1]))

    def inside(x, y):
        hit = False
        for (ax, ay), (bx, by) in edges:
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                hit = not hit
        return hit
    return inside


def _mic():
    u = tuple((12 + 7.3 * cos(pi * i / 16), 12.2 + 7.1 * sin(pi * i / 16))
              for i in range(17))
    stem = _stroke(((12, 19.3), (12, 22), (7.9, 22), (16.1, 22)), 1.65)
    cradle = _stroke(((19.3, 9.9), *u, (4.7, 9.9)), 1.7)

    def inside(x, y):
        body = abs(_round_distance(x - 8, y - 2.3, 8, 13.4, 4)) <= .83
        return body or stem(x, y) or cradle(x, y)
    return inside


def _gear():
    angles = (0, .25, .35, .65, .75)
    radii = (8.45, 8.45, 10.45, 10.45, 8.45)
    points = []
    for notch in range(8):
        for phase, radius in zip(angles, radii):
            theta = (notch + phase) * pi / 4 - pi / 8
            points.append((12 + radius * cos(theta), 12 + radius * sin(theta)))
    contour = _stroke(tuple(points) + (points[0],), 1.65)
    return lambda x, y: abs(hypot(x - 12, y - 12) - 3.5) <= .85 or contour(x, y)


@lru_cache(maxsize=160)
def glyph_png(kind, size, color, accent, outline):
    """Supersample a 24-unit vector at 3×, with rounded stroke joins."""
    primary, highlight, ring = rgb(color), rgb(accent), rgb(outline)
    if kind == "mic":
        ink = _mic()
    elif kind == "gear":
        ink = _gear()
    elif kind == "close":
        cross_a = _stroke(((6, 6), (18, 18)), 1.8)
        cross_b = _stroke(((6, 18), (18, 6)), 1.8)
        ink = lambda x, y: cross_a(x, y) or cross_b(x, y)
    else:
        chevron = _stroke(((6.6, 10), (11.8, 14), (6.6, 18)), 1.85)
        cursor = _stroke(((13.5, 18), (17.2, 18)), 1.85)
        ink = lambda x, y: chevron(x, y) or cursor(x, y)

    sparkle = _polygon(((18.8, .35), (20.3, 4.25), (24, 5.9), (20.3, 7.6),
                        (18.8, 11.4), (17.25, 7.6), (13.5, 5.9), (17.25, 4.25)))
    pixels = bytearray()
    step = 24 / size
    offsets = (.167, .5, .833)
    for py in range(size):
        for px in range(size):
            red = green = blue = alpha = 0
            for oy in offsets:
                y = (py + oy) * step
                for ox in offsets:
                    x = (px + ox) * step
                    if kind == "brand" and sparkle(x, y):
                        tone = highlight
                    elif kind == "brand" and abs(_round_distance(x - 2.8, y - 4.7, 18, 17.2, 4.2)) <= .78:
                        tone = mix(ring, highlight, min(1.0, y / 24))
                    elif ink(x, y):
                        tone = primary
                    else:
                        continue
                    alpha += 1
                    red += tone[0]
                    green += tone[1]
                    blue += tone[2]
            pixels.extend((red // alpha, green // alpha, blue // alpha, round(alpha * 255 / 9))
                           if alpha else (0, 0, 0, 0))
    return _png(size, size, pixels)
