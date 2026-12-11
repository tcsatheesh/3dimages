#!/usr/bin/env python3
"""Turn flat (2D) architecture and flow diagrams into isometric (3D) SVG diagrams.

Folder convention (``--root`` defaults to the folder that holds ``source/``, else the current folder):
  <root>/source/<name>-2d.svg               2D input you provide
  <root>/destination/<name>.scene.json      editable 3D scene (drafted, then refined)
  <root>/destination/<name>-3d.svg          rendered 3D diagram

Sub-commands:
  convert    Draft the scene if it is missing, then render it: source/ in, destination/ out.
  inventory  List the zones, nodes, arrows and notes found in a 2D SVG (the content contract).
  draft      Write a first-pass scene JSON from a 2D SVG into destination/.
  render     Render a scene JSON to an isometric SVG next to it and check the layout.
  preview    Rasterise an SVG to PNG for visual review (needs the optional cairosvg package).
  icons      Write a catalogue SVG of the built-in icons.

Needs Python 3.10+ and only the standard library. ``preview`` also needs ``cairosvg``, for example
``uv run --with cairosvg python generate_3d.py preview destination/name-3d.svg -o /tmp/name-3d.png``.

Examples:
  python generate_3d.py convert source/name-2d.svg       # one diagram
  python generate_3d.py convert                          # every SVG in source/
  python generate_3d.py inventory source/name-2d.svg
  python generate_3d.py render destination/name.scene.json
"""

from __future__ import annotations

import argparse
import colorsys
import importlib
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

COS30 = math.cos(math.radians(30))
HALO_MARKER = "/* halo */"
ANCHORS = ("auto", "top", "top-left", "top-right", "top-back", "top-front", "left-face", "right-face", "right-face-low")
SOURCE_DIR = "source"
DESTINATION_DIR = "destination"

Point = tuple[float, float]
Point3 = tuple[float, float, float]
Polygon = list[Point]


class SpecError(Exception):
    """Raised when a scene file is invalid."""


# ===================================================================== colours, fonts, geometry


class Colour:
    """Hex colour helpers."""

    def rgb(self, value: str) -> tuple[int, int, int]:
        raw = value.strip().lstrip("#")
        if len(raw) == 3:
            raw = "".join(ch * 2 for ch in raw)
        if not re.fullmatch(r"[0-9a-fA-F]{6}", raw):
            raise SpecError(f"invalid colour {value!r}; use #RRGGBB")
        return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)

    def mix(self, colour: str, ratio: float, base: str = "#FFFFFF") -> str:
        """Blend ``ratio`` (0..1) of ``colour`` into ``base``."""
        a, b = self.rgb(colour), self.rgb(base)
        return "#" + "".join(f"{round(b[i] + (a[i] - b[i]) * ratio):02X}" for i in range(3))

    def hsv(self, value: str) -> tuple[float, float, float]:
        r, g, b = self.rgb(value)
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        return h * 360, s, v


@dataclass(frozen=True)
class Tint:
    top: str
    left: str
    right: str
    stroke: str


class Palette:
    """Hue families. Every plate, solid and stack tint is derived from one accent colour."""

    def __init__(self) -> None:
        self.colour = Colour()
        self.accents: dict[str, str] = {
            "neutral": "#6B7A90",
            "slate": "#4F5D73",
            "blue": "#3D7FB8",
            "sky": "#4A86D6",
            "lavender": "#7B68D9",
            "violet": "#A45CC9",
            "mint": "#2FA88A",
            "green": "#3FA266",
            "teal": "#2A9BA8",
            "amber": "#E08A2E",
            "rose": "#D45A5A",
        }

    def accent(self, hue: str) -> str:
        if hue in self.accents:
            return self.accents[hue]
        if hue.startswith("#"):
            self.colour.rgb(hue)
            return hue
        raise SpecError(f"unknown hue {hue!r}; use one of {', '.join(self.accents)} or a #RRGGBB colour")

    def plate(self, hue: str) -> Tint:
        a, mix = self.accent(hue), self.colour.mix
        return Tint(mix(a, 0.07), mix(a, 0.20), mix(a, 0.30), mix(a, 0.48))

    def solid(self, hue: str) -> Tint:
        if hue == "neutral":
            return Tint("#FFFFFF", "#E4E9F0", "#D3DAE4", "#B7C1CF")
        a, mix = self.accent(hue), self.colour.mix
        return Tint("#FFFFFF", mix(a, 0.14), mix(a, 0.24), mix(a, 0.46))

    def layers(self, hue: str, count: int) -> list[Tint]:
        """Tints for stacked slabs, bottom (darkest) first."""
        a, mix = self.accent(hue), self.colour.mix
        tints: list[Tint] = []
        for i in range(count):
            k = 0.08 + 0.22 * (count - 1 - i) / max(count - 1, 1)
            tints.append(Tint(mix(a, k), mix(a, k + 0.16), mix(a, k + 0.26), mix(a, k + 0.42)))
        return tints

    def ink(self, hue: str) -> str:
        """Dark text colour that belongs to a hue."""
        return self.colour.mix(self.accent(hue), 0.5, "#000000")

    def nearest(self, colour: str) -> str:
        """Closest hue family for a colour taken from a 2D diagram."""
        try:
            h, s, _ = self.colour.hsv(colour)
        except SpecError:
            return "neutral"
        if s < 0.15:
            return "neutral"
        best, gap = "neutral", 999.0
        for name, accent in self.accents.items():
            if name in ("neutral", "slate"):
                continue
            ah = self.colour.hsv(accent)[0]
            d = min(abs(h - ah), 360 - abs(h - ah))
            if d < gap:
                best, gap = name, d
        return best


class FontMetrics:
    """Approximate Arial / Liberation Sans advance widths (per 1000 em) for layout checks."""

    def __init__(self) -> None:
        self.regular = self._table(
            {
                191: "'", 222: "ijl\u2019", 260: "|", 278: " !,./:;I[\\]ft\u00b7", 333: "()-`r\u201c\u201d",
                334: "{}", 355: '"', 389: "*", 469: "^", 500: "ckvxyzJs",
                556: "abdeghnopqu0123456789#$?_L\u2013\u2022", 584: "+<=>~\u00d7", 611: "FTZ",
                667: "ABEKPSVXY&", 722: "CDHNRUw", 778: "GOQ", 833: "mM", 889: "%", 944: "W",
                1000: "\u2014\u2026\u2192", 1015: "@",
            }
        )
        self.bold = self._table(
            {
                238: "'", 278: " ,./\\Iijl\u00b7\u2019", 280: "|", 333: "!()-:;[]`ft\u201c\u201d", 389: "*{}r",
                474: '"', 500: "z", 556: "acesvxykJ0123456789#$_\u2013\u2022", 584: "+<=>^~\u00d7",
                611: "bdghnopquLFTZ?", 667: "EPSVXY", 722: "ABCDHKNRU&", 778: "GOQw", 833: "M",
                889: "m%", 944: "W", 975: "@", 1000: "\u2014\u2026\u2192",
            }
        )

    def _table(self, groups: dict[int, str]) -> dict[str, int]:
        return {ch: width for width, chars in groups.items() for ch in chars}

    def width(self, text: str, size: float, bold: bool = False, spacing: float = 0.0) -> float:
        table, fallback = (self.bold, 611) if bold else (self.regular, 556)
        units = sum(table.get(ch, fallback) for ch in text)
        return units / 1000.0 * size + spacing * len(text)

    def wrap(self, text: str, size: float, limit: float, bold: bool = False) -> list[str]:
        lines: list[str] = []
        current = ""
        for word in text.split():
            trial = f"{current} {word}".strip()
            if current and self.width(trial, size, bold) > limit:
                lines.append(current)
                current = word
            else:
                current = trial
        if current:
            lines.append(current)
        return lines


class Geometry:
    """Convex-polygon helpers used by the layout checks."""

    def hull(self, points: list[Point]) -> Polygon:
        pts = sorted(set(points))
        if len(pts) <= 2:
            return pts
        lower: Polygon = []
        for p in pts:
            while len(lower) >= 2 and self._cross(lower[-2], lower[-1], p) <= 0:
                lower.pop()
            lower.append(p)
        upper: Polygon = []
        for p in reversed(pts):
            while len(upper) >= 2 and self._cross(upper[-2], upper[-1], p) <= 0:
                upper.pop()
            upper.append(p)
        return lower[:-1] + upper[:-1]

    def _cross(self, o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    def rect(self, x: float, y: float, w: float, h: float) -> Polygon:
        return [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]

    def ellipse(self, cx: float, cy: float, rx: float, ry: float, n: int = 24) -> Polygon:
        return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]

    def overlap(self, a: Polygon, b: Polygon, margin: float = 1.0) -> bool:
        """True if two convex polygons overlap by more than ``margin`` px (2-point polygons are segments)."""
        if len(a) < 2 or len(b) < 2:
            return False
        limit = margin if len(a) > 2 and len(b) > 2 else -1e-6
        for poly in (a, b):
            for i in range(len(poly)):
                (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % len(poly)]
                nx, ny = y1 - y2, x2 - x1
                norm = math.hypot(nx, ny)
                if norm < 1e-9:
                    continue
                nx, ny = nx / norm, ny / norm
                pa = [nx * x + ny * y for x, y in a]
                pb = [nx * x + ny * y for x, y in b]
                if min(max(pa), max(pb)) - max(min(pa), min(pb)) < limit:
                    return False
        return True

    def length(self, pts: list[Point]) -> float:
        return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))

    def at(self, pts: list[Point], t: float) -> Point:
        remaining = self.length(pts) * min(max(t, 0.0), 1.0)
        for i in range(len(pts) - 1):
            seg = math.dist(pts[i], pts[i + 1])
            if seg > 0 and seg >= remaining:
                k = remaining / seg
                return pts[i][0] + (pts[i + 1][0] - pts[i][0]) * k, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * k
            remaining -= seg
        return pts[-1]

    def distance(self, p: Point, a: Point, b: Point) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx == 0 and dy == 0:
            return math.dist(p, a)
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.dist(p, (a[0] + t * dx, a[1] + t * dy))


class Projection:
    """30° isometric projection: world x runs up-right, y runs down-right and z runs up."""

    def __init__(self, scale: float, origin: Point) -> None:
        self.scale = scale
        self.ox, self.oy = origin

    def point(self, x: float, y: float, z: float = 0.0) -> Point:
        return (
            self.ox + (x + y) * COS30 * self.scale,
            self.oy + (y - x) * 0.5 * self.scale - z * self.scale,
        )

    def fmt(self, pts: list[Point]) -> str:
        return " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)


# ===================================================================== icons


class IconLibrary:
    """Flat 40×40 vector icons; ``{c}`` in a template is replaced by the icon colour."""

    def __init__(self) -> None:
        white = "#FFFFFF"
        self.icons: dict[str, tuple[str, str]] = {
            "web": ("#4A5A70", '<rect x="2" y="5" width="36" height="30" rx="4" fill="{c}"/>'
                    f'<rect x="5" y="12" width="30" height="20" rx="2" fill="{white}"/>'
                    f'<circle cx="7.5" cy="8.5" r="1.4" fill="{white}"/><circle cx="11.5" cy="8.5" r="1.4" fill="{white}"/>'
                    '<path d="M9 18h18M9 23h13M9 27h16" stroke="#8C99AA" stroke-width="2.2" stroke-linecap="round"/>'),
            "mobile": ("#4A5A70", '<rect x="10" y="1" width="20" height="37" rx="4" fill="{c}"/>'
                       f'<rect x="13" y="6" width="14" height="25" rx="1.5" fill="{white}"/>'
                       f'<circle cx="20" cy="34.5" r="1.8" fill="{white}"/>'
                       '<path d="M16 13h8M16 18h6" stroke="#8C99AA" stroke-width="2" stroke-linecap="round"/>'),
            "whatsapp": ("#25D366", '<path d="M20 3a16 16 0 0 1 0 32a16 16 0 0 1-8-2L4 36l2.5-8A16 16 0 0 1 20 3z" fill="{c}"/>'
                         '<path d="M14 12c-2 2-1 6 3 10s8 5 10 3l-1-3l-3-1l-1.5 1.5c-2-1-4-3-5-5l1.5-1.5l-1-3z" '
                         f'fill="{white}"/>'),
            "chat": ("#3D7FB8", '<path d="M4 4h22a3 3 0 0 1 3 3v12a3 3 0 0 1-3 3H13l-6 5v-5H4a3 3 0 0 1-3-3V7a3 3 0 0 1 3-3z" '
                     f'fill="{{c}}"/><circle cx="9" cy="13" r="1.8" fill="{white}"/>'
                     f'<circle cx="15" cy="13" r="1.8" fill="{white}"/><circle cx="21" cy="13" r="1.8" fill="{white}"/>'
                     '<path d="M33 14h3a3 3 0 0 1 3 3v11a3 3 0 0 1-3 3h-1v5l-6-5H19a3 3 0 0 1-3-3v-1h10a7 7 0 0 0 7-7z" '
                     'fill="{c}" opacity="0.55"/>'),
            "voice": ("#4A5A70", '<path d="M6 22V17a14 14 0 0 1 28 0V22" fill="none" stroke="{c}" stroke-width="3.4"/>'
                      '<rect x="2" y="18" width="9" height="13" rx="3" fill="{c}"/>'
                      '<rect x="29" y="18" width="9" height="13" rx="3" fill="{c}"/>'
                      '<path d="M33 31q-2 5-11 5" fill="none" stroke="{c}" stroke-width="2.4" stroke-linecap="round"/>'
                      '<circle cx="21" cy="36" r="2.4" fill="{c}"/>'),
            "email": ("#4A5A70", '<rect x="3" y="8" width="34" height="24" rx="3" fill="{c}"/>'
                      f'<path d="M6 12l14 10l14-10" fill="none" stroke="{white}" stroke-width="2.6" '
                      'stroke-linecap="round" stroke-linejoin="round"/>'),
            "users": ("#4A5A70", '<circle cx="27" cy="12" r="5.5" fill="{c}" opacity="0.55"/>'
                      '<path d="M18 33a10 10 0 0 1 19-4V33z" fill="{c}" opacity="0.55"/>'
                      '<circle cx="15" cy="13" r="6.5" fill="{c}"/><path d="M3 36a12 12 0 0 1 24 0z" fill="{c}"/>'),
            "customer": ("#2F7D6B", '<circle cx="20" cy="12" r="7.5" fill="{c}"/><path d="M5 37a15 15 0 0 1 30 0z" fill="{c}"/>'),
            "gateway": ("#C46A1C", '<path d="M20 2L35 8V19C35 29 28 35.5 20 38C12 35.5 5 29 5 19V8Z" fill="{c}"/>'
                        f'<path d="M12 20h15M22 14.5l5.5 5.5l-5.5 5.5" fill="none" stroke="{white}" stroke-width="3" '
                        'stroke-linecap="round" stroke-linejoin="round"/>'),
            "api": ("#C46A1C", '<rect x="2" y="6" width="36" height="28" rx="6" fill="{c}"/>'
                    f'<path d="M14 13L8 20L14 27M26 13L32 20L26 27M22.5 11L17.5 29" fill="none" stroke="{white}" '
                    'stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round"/>'),
            "router": ("#6B5CC8", '<circle cx="20" cy="20" r="8" fill="{c}"/>'
                       '<path d="M20 12V4M20 28V36M12 20H4M28 20H36" stroke="{c}" stroke-width="3" stroke-linecap="round"/>'
                       '<circle cx="20" cy="4" r="3.2" fill="{c}" opacity="0.55"/><circle cx="20" cy="36" r="3.2" fill="{c}" '
                       'opacity="0.55"/><circle cx="4" cy="20" r="3.2" fill="{c}" opacity="0.55"/>'
                       '<circle cx="36" cy="20" r="3.2" fill="{c}" opacity="0.55"/>'
                       f'<path d="M16 20l3 3l5-6" fill="none" stroke="{white}" stroke-width="2.4" stroke-linecap="round" '
                       'stroke-linejoin="round"/>'),
            "agent": ("#5B4BC4", '<rect x="5" y="10" width="30" height="24" rx="7" fill="{c}"/>'
                      '<path d="M20 10V4" stroke="{c}" stroke-width="2.6"/><circle cx="20" cy="3.5" r="3" fill="{c}"/>'
                      f'<circle cx="14" cy="21" r="3.4" fill="{white}"/><circle cx="26" cy="21" r="3.4" fill="{white}"/>'
                      f'<path d="M14 28h12" stroke="{white}" stroke-width="2.4" stroke-linecap="round"/>'
                      '<rect x="1" y="17" width="4" height="9" rx="2" fill="{c}"/>'
                      '<rect x="35" y="17" width="4" height="9" rx="2" fill="{c}"/>'),
            "sparkle": ("#2D7FD3", '<rect x="2" y="2" width="36" height="36" rx="9" fill="{c}"/>'
                        '<path d="M20 7C21.2 15 25 18.8 33 20C25 21.2 21.2 25 20 33C18.8 25 15 21.2 7 20C15 18.8 18.8 15 20 7Z" '
                        f'fill="{white}"/>'),
            "models": ("#5B8FB0", '<rect x="2" y="2" width="16" height="16" rx="3" fill="{c}"/>'
                       '<rect x="22" y="2" width="16" height="16" rx="3" fill="#8B7FD6"/>'
                       '<rect x="2" y="22" width="16" height="16" rx="3" fill="#5CAB9D"/>'
                       '<rect x="22" y="22" width="16" height="16" rx="3" fill="#9AA5B1"/>'),
            "evaluation": ("#1F6FB2", '<rect x="5" y="5" width="30" height="33" rx="4" fill="{c}"/>'
                           f'<rect x="13" y="1" width="14" height="8" rx="3" fill="{white}" stroke="{{c}}" stroke-width="2"/>'
                           f'<path d="M12 23l5 5l10-11" fill="none" stroke="{white}" stroke-width="3.2" '
                           'stroke-linecap="round" stroke-linejoin="round"/>'),
            "monitoring": ("#1F6FB2", '<rect x="2" y="4" width="36" height="28" rx="4" fill="{c}"/>'
                           f'<path d="M7 25L14 17L20 22L28 10L33 14" fill="none" stroke="{white}" stroke-width="2.8" '
                           'stroke-linecap="round" stroke-linejoin="round"/>'
                           '<rect x="14" y="33" width="12" height="4" rx="1" fill="{c}"/>'),
            "mcp": ("#1F8A74", '<rect x="3" y="3" width="34" height="34" rx="8" fill="{c}"/>'
                    f'<path d="M14 19V11M26 19V11" stroke="{white}" stroke-width="3" stroke-linecap="round"/>'
                    f'<path d="M10 18H30V22a10 10 0 0 1-20 0Z" fill="{white}"/>'
                    f'<path d="M20 33V29" stroke="{white}" stroke-width="3" stroke-linecap="round"/>'),
            "tools": ("#1F8A74", '<path d="M27 3a9 9 0 0 0-8.6 11.6L4.6 28.4a3.5 3.5 0 0 0 5 5L23.4 19.6A9 9 0 0 0 35 11'
                      'l-5.6 5.6l-5.2-1l-1-5.2L28.8 4.8A9 9 0 0 0 27 3Z" fill="{c}"/>'),
            "database": ("#3E7CB1", '<path d="M6 9v22a14 5 0 0 0 28 0V9" fill="{c}"/>'
                         '<ellipse cx="20" cy="9" rx="14" ry="5" fill="{c}"/>'
                         f'<ellipse cx="20" cy="9" rx="14" ry="5" fill="{white}" opacity="0.35"/>'
                         f'<path d="M6 17a14 5 0 0 0 28 0M6 24a14 5 0 0 0 28 0" fill="none" stroke="{white}" stroke-width="2"/>'),
            "catalog": ("#D9822B", '<path d="M4 6a2 2 0 0 1 2-2H19L36 21a2 2 0 0 1 0 2.8L23.8 36a2 2 0 0 1-2.8 0L4 19Z" fill="{c}"/>'
                        f'<circle cx="11.5" cy="11.5" r="3" fill="{white}"/>'),
            "document": ("#5B6B80", '<path d="M8 2H25L34 11V38H8Z" fill="{c}"/>'
                         f'<path d="M25 2V11H34" fill="{white}" opacity="0.45"/>'
                         f'<path d="M13 19h15M13 25h15M13 31h10" stroke="{white}" stroke-width="2.2" stroke-linecap="round"/>'),
            "lock": ("#B03A2E", '<path d="M12 18V12a8 8 0 0 1 16 0V18" fill="none" stroke="{c}" stroke-width="3.6"/>'
                     f'<rect x="6" y="17" width="28" height="21" rx="4" fill="{{c}}"/><circle cx="20" cy="26" r="3" fill="{white}"/>'
                     f'<path d="M20 28v4" stroke="{white}" stroke-width="2.4" stroke-linecap="round"/>'),
            "shield": ("#1F6FB2", '<path d="M20 2L35 8V19C35 29 28 35.5 20 38C12 35.5 5 29 5 19V8Z" fill="{c}"/>'
                       f'<path d="M13 20l5 5l9-10" fill="none" stroke="{white}" stroke-width="3.2" stroke-linecap="round" '
                       'stroke-linejoin="round"/>'),
            "cloud": ("#4A86D6", '<path d="M11 33a9 9 0 0 1-1.5-17.9A11 11 0 0 1 31 13.5A8 8 0 0 1 30 33Z" fill="{c}"/>'),
            "queue": ("#6B7A90", '<rect x="3" y="8" width="34" height="7" rx="2" fill="{c}"/>'
                      '<rect x="3" y="17" width="34" height="7" rx="2" fill="{c}" opacity="0.75"/>'
                      '<rect x="3" y="26" width="34" height="7" rx="2" fill="{c}" opacity="0.5"/>'),
            "function": ("#E07B24", '<rect x="2" y="2" width="36" height="36" rx="8" fill="{c}"/>'
                         f'<path d="M11 31L18.5 18M14 9h4l10 22h3" fill="none" stroke="{white}" stroke-width="3" '
                         'stroke-linecap="round" stroke-linejoin="round"/>'),
            "search": ("#4A5A70", '<circle cx="17" cy="17" r="10.5" fill="none" stroke="{c}" stroke-width="4"/>'
                       '<path d="M25 25L35 35" stroke="{c}" stroke-width="5" stroke-linecap="round"/>'),
            "server": ("#4A5A70", '<rect x="5" y="4" width="30" height="14" rx="3" fill="{c}"/>'
                       '<rect x="5" y="22" width="30" height="14" rx="3" fill="{c}"/>'
                       f'<circle cx="11" cy="11" r="2" fill="{white}"/><circle cx="11" cy="29" r="2" fill="{white}"/>'
                       f'<path d="M17 11h13M17 29h13" stroke="{white}" stroke-width="2" stroke-linecap="round"/>'),
            "globe": ("#3D7FB8", '<circle cx="20" cy="20" r="17" fill="{c}"/>'
                      f'<path d="M3 20h34M20 3c-8 9-8 25 0 34M20 3c8 9 8 25 0 34M6 11h28M6 29h28" fill="none" '
                      f'stroke="{white}" stroke-width="1.8"/>'),
            "flowchart": ("#8A87A0", '<rect x="12" y="1" width="16" height="10" rx="2" fill="{c}"/>'
                          '<rect x="1" y="27" width="16" height="10" rx="2" fill="{c}"/>'
                          '<rect x="23" y="27" width="16" height="10" rx="2" fill="{c}"/>'
                          '<path d="M20 11V19M9 27V19H31V27" fill="none" stroke="{c}" stroke-width="2.4" stroke-linejoin="round"/>'),
        }

    def names(self) -> list[str]:
        return sorted(self.icons)

    def has(self, name: str) -> bool:
        return name in self.icons

    def render(self, name: str, left: float, top: float, size: float, colour: str = "") -> str:
        default, template = self.icons[name]
        body = template.replace("{c}", colour or default)
        return f'<g transform="translate({left:.1f},{top:.1f}) scale({size / 40:.3f})">{body}</g>'


# ===================================================================== scene model


@dataclass
class FlowStyle:
    colour: str
    width: float
    dash: str
    label: str


@dataclass
class Plate:
    id: str
    x0: float
    x1: float
    y0: float
    y1: float
    z: float = 0.0
    thickness: float = 0.3
    hue: str = "neutral"
    label: str = ""
    sublabel: str = ""
    label_at: Point | None = None
    label_side: str = "front"


@dataclass
class Solid:
    id: str
    kind: str
    x0: float
    x1: float
    y0: float
    y1: float
    z0: float
    height: float
    hue: str = "neutral"
    icon: str = ""
    icon_size: float = 36.0
    icon_colour: str = ""
    icon_at: Point | None = None
    face: list[str] = field(default_factory=list[str])
    face_side: str = "right"
    top_text: str = ""
    top_text_at: float | None = None
    layers: list[str] = field(default_factory=list[str])
    deck: int = 1
    radius: float = 0.0

    @property
    def top(self) -> float:
        return self.z0 + self.height

    @property
    def xm(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def ym(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def ghost(self) -> float:
        """How far stacked deck copies extend behind the main box."""
        return 0.3 * (self.deck - 1)


@dataclass
class Flow:
    id: str
    style: str
    source: str = ""
    target: str = ""
    points: list[Point3] = field(default_factory=list[Point3])
    via: list[Point3] = field(default_factory=list[Point3])
    head: bool = True
    both: bool = False
    badge: int | None = None
    badge_at: float = 0.5
    cross: float | None = None
    cross_at: float | None = None
    start_z: float | None = None
    end_z: float | None = None
    text: str = ""
    text_at: float = 0.5
    text_offset: Point | None = None


@dataclass
class Label:
    id: str
    title: str
    lines: list[str] = field(default_factory=list[str])
    target: str = ""
    anchor: Point3 | None = None
    at: str = "auto"
    dx: float = -40.0
    dy: float = -50.0
    align: str = "end"
    leader: bool = True


@dataclass
class Step:
    style: str
    text: str


@dataclass
class Scene:
    width: float = 1600.0
    scale: float | None = None
    origin: Point | None = None
    legend_top: float | None = None
    background: str = "gradient"
    title: str = ""
    subtitle: str = ""
    stamp: str = ""
    plates: list[Plate] = field(default_factory=list[Plate])
    solids: list[Solid] = field(default_factory=list[Solid])
    flows: list[Flow] = field(default_factory=list[Flow])
    labels: list[Label] = field(default_factory=list[Label])
    steps: list[Step] = field(default_factory=list[Step])
    steps_title: str = "Follow the numbers"
    notes_title: str = "Why it matters"
    notes: list[str] = field(default_factory=list[str])
    legend: list[str] | None = None
    styles: dict[str, FlowStyle] = field(default_factory=dict[str, FlowStyle])
    symbols: dict[str, str] = field(default_factory=dict[str, str])
    issues: list[str] = field(default_factory=list[str])


class SceneLoader:
    """Reads and validates a scene JSON file (see references/scene-spec.md)."""

    def __init__(self) -> None:
        self.issues: list[str] = []
        self.palette = Palette()

    def load(self, path: Path) -> Scene:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SpecError(f"{path}: invalid JSON ({exc})") from exc
        return self.parse(self._obj(data, "scene"), path.parent)

    def parse(self, data: dict[str, Any], base: Path) -> Scene:
        self._keys(data, {"canvas", "title", "subtitle", "stamp", "plates", "objects", "flows", "labels", "steps",
                          "stepsTitle", "notes", "legend", "flowStyles", "importSymbols"}, "scene")
        scene = Scene()
        scene.styles = self._styles(self._obj(data.get("flowStyles", {}), "flowStyles"))
        canvas = self._obj(data.get("canvas", {}), "canvas")
        self._keys(canvas, {"width", "scale", "origin", "legendTop", "background"}, "canvas")
        scene.width = self._num(canvas, "width", 1600.0, "canvas")
        if canvas.get("scale", "auto") != "auto":
            scene.scale = self._num(canvas, "scale", None, "canvas")
        if canvas.get("origin", "auto") != "auto":
            scene.origin = self._pair(canvas, "origin", "canvas")
        scene.legend_top = self._opt_num(canvas, "legendTop", "canvas")
        scene.background = self._str(canvas, "background", "gradient", "canvas")
        scene.title = self._str(data, "title", "", "scene")
        scene.subtitle = self._str(data, "subtitle", "", "scene")
        scene.stamp = self._str(data, "stamp", "", "scene")
        scene.steps_title = self._str(data, "stepsTitle", "Follow the numbers", "scene")
        scene.symbols = self._symbols(data.get("importSymbols", []), base)
        scene.plates = [self._plate(p, i) for i, p in enumerate(self._list(data, "plates"))]
        scene.solids = [self._solid(o, i) for i, o in enumerate(self._list(data, "objects"))]
        ids = [s.id for s in scene.solids] + [p.id for p in scene.plates]
        repeated = sorted({i for i in ids if ids.count(i) > 1})
        if repeated:
            raise SpecError(f"duplicate ids: {', '.join(repeated)}")
        known = {s.id for s in scene.solids}
        scene.flows = [self._flow(f, i, known, scene.styles) for i, f in enumerate(self._list(data, "flows"))]
        scene.labels = [self._label(lab, i, known) for i, lab in enumerate(self._list(data, "labels"))]
        scene.steps = [self._step(s, i, scene.styles) for i, s in enumerate(self._list(data, "steps"))]
        notes = self._obj(data.get("notes", {}), "notes")
        self._keys(notes, {"title", "items"}, "notes")
        scene.notes_title = self._str(notes, "title", "Why it matters", "notes")
        scene.notes = self._strs(notes, "items", "notes")
        if "legend" in data:
            scene.legend = self._strs(data, "legend", "scene")
            for name in scene.legend:
                if name not in scene.styles:
                    raise SpecError(f"legend: unknown flow style '{name}'")
        scene.issues = self.issues
        return scene

    # ---------------------------------------------------------------- sections
    def _styles(self, overrides: dict[str, Any]) -> dict[str, FlowStyle]:
        styles = {
            "request": FlowStyle("#0F6CBD", 3.0, "", "Request / reply"),
            "model": FlowStyle("#8250DF", 3.0, "", "Model call"),
            "tool": FlowStyle("#0E7A36", 3.0, "", "Tool call"),
            "write": FlowStyle("#0E7A36", 3.0, "", "Write"),
            "read": FlowStyle("#0E7A36", 2.4, "7 5", "Read"),
            "event": FlowStyle("#B35C00", 3.0, "", "Event / export"),
            "telemetry": FlowStyle("#B35C00", 2.4, "7 5", "Telemetry"),
            "handoff": FlowStyle("#D13438", 2.2, "7 5", "Hand-off"),
            "secondary": FlowStyle("#7A8494", 2.2, "7 5", "Secondary path"),
        }
        for name, raw in overrides.items():
            where = f"flowStyles.{name}"
            obj = self._obj(raw, where)
            self._keys(obj, {"colour", "color", "width", "dash", "label"}, where)
            base = styles.get(name, FlowStyle("#5E7187", 3.0, "", name))
            colour = str(obj.get("colour", obj.get("color", base.colour)))
            self.palette.colour.rgb(colour)
            styles[name] = FlowStyle(colour, self._num(obj, "width", base.width, where),
                                     self._str(obj, "dash", base.dash, where), self._str(obj, "label", base.label, where))
        return styles

    def _symbols(self, raw: Any, base: Path) -> dict[str, str]:
        found: dict[str, str] = {}
        for i, item in enumerate(self._as_list(raw, "importSymbols")):
            where = f"importSymbols[{i}]"
            obj = self._obj(item, where)
            self._keys(obj, {"file", "ids"}, where)
            path = (base / self._str(obj, "file", None, where)).resolve()
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:
                raise SpecError(f"{where}: cannot read {path} ({exc})") from exc
            for ident in self._strs(obj, "ids", where):
                match = re.search(rf'<symbol\b[^>]*\bid="{re.escape(ident)}".*?</symbol>', text, re.S)
                if not match:
                    raise SpecError(f"{where}: symbol '{ident}' not found in {path}")
                found[ident] = match.group(0)
        return found

    def _plate(self, raw: Any, index: int) -> Plate:
        where = f"plates[{index}]"
        obj = self._obj(raw, where)
        self._keys(obj, {"id", "x", "y", "z", "thickness", "hue", "label", "sublabel", "labelAt", "labelSide"}, where)
        x0, x1 = self._range(obj, "x", where)
        y0, y1 = self._range(obj, "y", where)
        hue = self._str(obj, "hue", "neutral", where)
        self.palette.accent(hue)
        return Plate(
            id=self._str(obj, "id", f"plate-{index + 1}", where), x0=x0, x1=x1, y0=y0, y1=y1,
            z=self._num(obj, "z", 0.0, where), thickness=self._num(obj, "thickness", 0.3, where), hue=hue,
            label=self._str(obj, "label", "", where), sublabel=self._str(obj, "sublabel", "", where),
            label_at=self._pair(obj, "labelAt", where) if "labelAt" in obj else None,
            label_side=self._choice(obj, "labelSide", ("front", "left"), "front", where),
        )

    def _solid(self, raw: Any, index: int) -> Solid:
        obj = self._obj(raw, f"objects[{index}]")
        ident = self._str(obj, "id", None, f"objects[{index}]")
        where = f"object '{ident}'"
        kind = self._choice(obj, "type", ("cube", "stack", "cylinder", "icon"), "cube", where)
        common = {"id", "type", "z", "hue", "icon", "iconSize", "iconColour", "iconColor", "iconAt"}
        hue = self._str(obj, "hue", "neutral", where)
        self.palette.accent(hue)
        z0 = self._num(obj, "z", 0.0, where)
        if kind == "icon":
            self._keys(obj, common | {"at", "r"}, where)
            cx, cy = self._pair(obj, "at", where)
            r = self._num(obj, "r", 0.45, where)
            if not obj.get("icon"):
                raise SpecError(f"{where}: an icon object needs 'icon'")
            solid = Solid(ident, kind, cx - r, cx + r, cy - r, cy + r, z0, 1.2, hue, radius=r)
        elif kind == "cylinder":
            self._keys(obj, common | {"at", "r", "h"}, where)
            cx, cy = self._pair(obj, "at", where)
            r = self._num(obj, "r", 0.9, where)
            solid = Solid(ident, kind, cx - r, cx + r, cy - r, cy + r, z0, self._num(obj, "h", 1.2, where), hue, radius=r)
        elif kind == "stack":
            self._keys(obj, common | {"x", "y", "layers", "layerHeight"}, where)
            x0, x1 = self._range(obj, "x", where)
            y0, y1 = self._range(obj, "y", where)
            layers = self._strs(obj, "layers", where)
            if not layers:
                raise SpecError(f"{where}: a stack needs at least one entry in 'layers' (bottom first)")
            height = self._num(obj, "layerHeight", 0.5, where) * len(layers)
            solid = Solid(ident, kind, x0, x1, y0, y1, z0, height, hue, layers=layers)
        else:
            self._keys(obj, common | {"x", "y", "h", "face", "faceSide", "topText", "topTextAt", "deck"}, where)
            x0, x1 = self._range(obj, "x", where)
            y0, y1 = self._range(obj, "y", where)
            solid = Solid(ident, kind, x0, x1, y0, y1, z0, self._num(obj, "h", 1.0, where), hue,
                          face=self._strs(obj, "face", where),
                          face_side=self._choice(obj, "faceSide", ("right", "left"), "right", where),
                          top_text=self._str(obj, "topText", "", where),
                          top_text_at=self._opt_num(obj, "topTextAt", where),
                          deck=max(1, int(self._num(obj, "deck", 1.0, where))))
        if solid.height <= 0:
            raise SpecError(f"{where}: height must be positive")
        solid.icon = self._str(obj, "icon", "", where)
        solid.icon_size = self._num(obj, "iconSize", 46.0 if kind == "icon" else 36.0, where)
        solid.icon_colour = str(obj.get("iconColour", obj.get("iconColor", "")))
        if solid.icon_colour:
            self.palette.colour.rgb(solid.icon_colour)
        solid.icon_at = self._pair(obj, "iconAt", where) if "iconAt" in obj else None
        return solid

    def _flow(self, raw: Any, index: int, known: set[str], styles: dict[str, FlowStyle]) -> Flow:
        where = f"flows[{index}]"
        obj = self._obj(raw, where)
        self._keys(obj, {"id", "from", "to", "points", "via", "style", "head", "both", "badge", "badgeAt", "cross",
                         "crossAt", "startZ", "endZ", "text", "textAt", "textOffset"}, where)
        style = self._str(obj, "style", None, where)
        if style not in styles:
            raise SpecError(f"{where}: unknown style '{style}'; known styles: {', '.join(styles)}")
        flow = Flow(id=self._str(obj, "id", f"flow-{index + 1}", where), style=style)
        if "points" in obj:
            flow.points = [self._triple(p, where) for p in self._list(obj, "points")]
            if len(flow.points) < 2:
                raise SpecError(f"{where}: 'points' needs at least two [x, y, z] points")
        else:
            flow.source = self._str(obj, "from", None, where)
            flow.target = self._str(obj, "to", None, where)
            for ref in (flow.source, flow.target):
                if ref not in known:
                    raise SpecError(f"{where}: unknown object '{ref}'")
            if flow.source == flow.target:
                raise SpecError(f"{where}: 'from' and 'to' are the same object")
        flow.via = [self._triple(p, where) for p in self._list(obj, "via")]
        flow.head = bool(obj.get("head", True))
        flow.both = bool(obj.get("both", False))
        flow.text = self._str(obj, "text", "", where)
        flow.text_at = self._num(obj, "textAt", 0.5, where)
        flow.text_offset = self._pair(obj, "textOffset", where) if "textOffset" in obj else None
        if obj.get("badge") is not None:
            badge = obj["badge"]
            if isinstance(badge, bool) or not isinstance(badge, int):
                raise SpecError(f"{where}: 'badge' must be an integer")
            flow.badge = badge
        flow.badge_at = self._num(obj, "badgeAt", 0.5, where)
        flow.cross = self._opt_num(obj, "cross", where)
        flow.cross_at = self._opt_num(obj, "crossAt", where)
        flow.start_z = self._opt_num(obj, "startZ", where)
        flow.end_z = self._opt_num(obj, "endZ", where)
        return flow

    def _label(self, raw: Any, index: int, known: set[str]) -> Label:
        where = f"labels[{index}]"
        obj = self._obj(raw, where)
        self._keys(obj, {"id", "target", "anchor", "at", "dx", "dy", "title", "lines", "align", "leader"}, where)
        label = Label(id=self._str(obj, "id", f"label-{index + 1}", where), title=self._str(obj, "title", None, where))
        label.lines = self._strs(obj, "lines", where)
        if "anchor" in obj:
            label.anchor = self._triple(obj["anchor"], where)
        else:
            label.target = self._str(obj, "target", None, where)
            if label.target not in known:
                raise SpecError(f"{where}: unknown target '{label.target}'")
        label.at = self._choice(obj, "at", ANCHORS, "auto", where)
        label.dx = self._num(obj, "dx", -40.0, where)
        label.dy = self._num(obj, "dy", -50.0, where)
        label.align = self._choice(obj, "align", ("end", "start", "middle"), "end", where)
        label.leader = bool(obj.get("leader", True))
        return label

    def _step(self, raw: Any, index: int, styles: dict[str, FlowStyle]) -> Step:
        where = f"steps[{index}]"
        obj = self._obj(raw, where)
        self._keys(obj, {"style", "text"}, where)
        style = self._str(obj, "style", None, where)
        if style not in styles:
            raise SpecError(f"{where}: unknown style '{style}'")
        return Step(style, self._str(obj, "text", None, where))

    # ---------------------------------------------------------------- value helpers
    def _obj(self, value: Any, where: str) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise SpecError(f"{where}: expected an object")
        return {str(k): v for k, v in value.items()}  # pyright: ignore[reportUnknownVariableType]

    def _as_list(self, value: Any, where: str) -> list[Any]:
        if not isinstance(value, list):
            raise SpecError(f"{where}: expected a list")
        return list(value)  # pyright: ignore[reportUnknownArgumentType]

    def _list(self, obj: dict[str, Any], key: str) -> list[Any]:
        return self._as_list(obj.get(key, []), key)

    def _keys(self, obj: dict[str, Any], allowed: set[str], where: str) -> None:
        for key in obj:
            if key not in allowed and not key.startswith("_"):
                self.issues.append(f"{where}: unknown key '{key}' was ignored")

    def _num(self, obj: dict[str, Any], key: str, default: float | None, where: str) -> float:
        if key not in obj:
            if default is None:
                raise SpecError(f"{where}: '{key}' is required")
            return default
        value = obj[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise SpecError(f"{where}: '{key}' must be a number")
        return float(value)

    def _opt_num(self, obj: dict[str, Any], key: str, where: str) -> float | None:
        return self._num(obj, key, None, where) if obj.get(key) is not None else None

    def _str(self, obj: dict[str, Any], key: str, default: str | None, where: str) -> str:
        if key not in obj:
            if default is None:
                raise SpecError(f"{where}: '{key}' is required")
            return default
        value = obj[key]
        if not isinstance(value, str):
            raise SpecError(f"{where}: '{key}' must be a string")
        return value

    def _strs(self, obj: dict[str, Any], key: str, where: str) -> list[str]:
        values = self._as_list(obj.get(key, []), f"{where}.{key}")
        if not all(isinstance(v, str) for v in values):
            raise SpecError(f"{where}: '{key}' must be a list of strings")
        return [str(v) for v in values]

    def _numbers(self, value: Any, count: int, where: str) -> list[float]:
        items = self._as_list(value, where)
        if len(items) != count or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in items):
            raise SpecError(f"{where}: expected {count} numbers")
        return [float(v) for v in items]

    def _range(self, obj: dict[str, Any], key: str, where: str) -> tuple[float, float]:
        if key not in obj:
            raise SpecError(f"{where}: '{key}' is required, e.g. [0, 2]")
        lo, hi = self._numbers(obj[key], 2, f"{where}.{key}")
        if hi <= lo:
            raise SpecError(f"{where}: '{key}' must be [low, high] with low < high")
        return lo, hi

    def _pair(self, obj: dict[str, Any], key: str, where: str) -> Point:
        a, b = self._numbers(obj.get(key), 2, f"{where}.{key}")
        return a, b

    def _triple(self, value: Any, where: str) -> Point3:
        x, y, z = self._numbers(value, 3, where)
        return x, y, z

    def _choice(self, obj: dict[str, Any], key: str, options: tuple[str, ...], default: str, where: str) -> str:
        value = self._str(obj, key, default, where)
        if value not in options:
            raise SpecError(f"{where}: '{key}' must be one of {', '.join(options)}")
        return value


# ===================================================================== routing


class Router:
    """Computes flow end points so arrows leave and land on visible faces or top edges."""

    def __init__(self, solids: dict[str, Solid], issues: list[str]) -> None:
        self.solids = solids
        self.issues = issues
        self.text_end: dict[str, float] = {}

    def route(self, flow: Flow) -> list[Point3]:
        if flow.points:
            return flow.points
        s, t = self.solids[flow.source], self.solids[flow.target]
        vertical = self._vertical(s, t)
        if vertical is not None:
            start, end = vertical
            return [self._z(start, flow.start_z), *flow.via, self._z(end, flow.end_z)]
        relation = self._relation(s, t)
        if relation is None:
            self.issues.append(f"flow {flow.id} ({flow.source} -> {flow.target}): the objects share no x or y range, "
                               "so the arrow bends; align them or give 'via' / 'points'")
            return self._elbow(flow, s, t)
        direction, lo, hi = relation
        if flow.cross_at is not None:
            c = flow.cross_at
        else:
            fraction = flow.cross if flow.cross is not None else (0.8 if direction == "-y" else 0.5)
            c = lo + (hi - lo) * fraction
            end = self.text_end.get(t.id)
            if flow.cross is None and direction == "-y" and end is not None and c < end + 0.15 < hi - 0.05:
                c = end + 0.15
        start, end = self._ends(direction, s, t, c)
        return [self._z(start, flow.start_z), *flow.via, self._z(end, flow.end_z)]

    def _z(self, p: Point3, z: float | None) -> Point3:
        return p if z is None else (p[0], p[1], z)

    def _vertical(self, s: Solid, t: Solid) -> tuple[Point3, Point3] | None:
        """Objects stacked on different levels with overlapping footprints get a straight vertical arrow."""
        xlo, xhi = max(s.x0, t.x0), min(s.x1, t.x1)
        ylo, yhi = max(s.y0, t.y0), min(s.y1, t.y1)
        if xhi - xlo <= 1e-6 or yhi - ylo <= 1e-6:
            return None
        cx, cy = (xlo + xhi) / 2, (ylo + yhi) / 2
        if t.z0 >= s.top - 1e-6:
            return (cx, cy, s.top), (cx, cy, t.z0)
        if s.z0 >= t.top - 1e-6:
            return (cx, cy, s.z0), (cx, cy, t.top)
        return None

    def _relation(self, s: Solid, t: Solid) -> tuple[str, float, float] | None:
        eps = 1e-6
        ylo, yhi = max(s.y0, t.y0), min(s.y1, t.y1)
        xlo, xhi = max(s.x0, t.x0), min(s.x1, t.x1)
        if yhi - ylo > eps:
            if t.x0 >= s.x1 - eps:
                return "+x", ylo, yhi
            if t.x1 <= s.x0 + eps:
                return "-x", ylo, yhi
        if xhi - xlo > eps:
            if t.y0 >= s.y1 - eps:
                return "+y", xlo, xhi
            if t.y1 <= s.y0 + eps:
                return "-y", xlo, xhi
        return None

    def _ends(self, direction: str, s: Solid, t: Solid, c: float) -> tuple[Point3, Point3]:
        if direction == "+x":
            start, end = (self._x_hi(s, c), c, s.top - 0.1), (self._x_lo(t, c), c, t.z0 + 0.55 * t.height)
        elif direction == "-x":
            start, end = (self._x_lo(s, c), c, s.z0 + 0.55 * s.height), (self._x_hi(t, c), c, t.top - 0.1)
        elif direction == "+y":
            start, end = (c, self._y_hi(s, c), s.z0 + 0.05), (c, self._y_lo(t, c), t.top - 0.1)
        else:
            inset = 0.2 * t.radius if self._round(t) else min(0.3, 0.25 * (t.y1 - t.y0))
            start, end = (c, self._y_lo(s, c), s.top - 0.1), (c, self._y_hi(t, c) - inset, t.top)
        if s.kind == "icon":
            start = (start[0], start[1], s.z0 + 0.45 * s.height)
        if t.kind == "icon":
            end = (end[0], end[1], t.z0 + 0.45 * t.height)
        return start, end

    def _elbow(self, flow: Flow, s: Solid, t: Solid) -> list[Point3]:
        start, _ = self._ends("+x" if t.xm > s.xm else "-x", s, t, s.ym)
        _, end = self._ends("+y" if t.ym > s.ym else "-y", s, t, t.xm)
        middle = flow.via or [(t.xm, s.ym, (start[2] + end[2]) / 2)]
        return [start, *middle, end]

    def _chord(self, s: Solid, offset: float) -> float:
        return math.sqrt(max(s.radius ** 2 - offset ** 2, 0.0))

    def _round(self, s: Solid) -> bool:
        return s.kind in ("cylinder", "icon")

    def _x_lo(self, s: Solid, y: float) -> float:
        return s.xm - self._chord(s, y - s.ym) if self._round(s) else s.x0

    def _x_hi(self, s: Solid, y: float) -> float:
        return s.xm + self._chord(s, y - s.ym) if self._round(s) else s.x1

    def _y_lo(self, s: Solid, x: float) -> float:
        return s.ym - self._chord(s, x - s.xm) if self._round(s) else s.y0

    def _y_hi(self, s: Solid, x: float) -> float:
        return s.ym + self._chord(s, x - s.xm) if self._round(s) else s.y1


# ===================================================================== rendering


@dataclass
class Shape:
    """A drawn element as seen on screen, recorded for the layout checks."""

    kind: str
    name: str
    key: str
    poly: Polygon
    polyline: bool = False


class Renderer:
    """Builds the SVG for a scene and records every drawn shape for the layout checks."""

    def __init__(self, scene: Scene, debug: bool = False) -> None:
        self.scene = scene
        self.debug = debug
        self.palette = Palette()
        self.metrics = FontMetrics()
        self.geo = Geometry()
        self.icons = IconLibrary()
        self.issues: list[str] = list(scene.issues)
        self.shapes: list[Shape] = []
        self.solids = {s.id: s for s in scene.solids}
        self.router = Router(self.solids, self.issues)
        self.gradients: dict[str, str] = {}
        scale, origin = self._fit()
        self.proj = Projection(scale, origin)
        for s in scene.solids:
            if s.kind == "icon":
                s.height = 0.85 * s.icon_size / scale
            elif s.kind == "cube" and s.face and s.face_side == "right":
                widths = [self.metrics.width(t, 11.5 if i == 0 else 10.0, i == 0) for i, t in enumerate(s.face[:2])]
                self.router.text_end[s.id] = s.x0 + (7.0 + max(widths)) / scale

    def render(self) -> str:
        self._check_intersections()
        plates, plate_text = self._plates()
        solids, icons = self._solids()
        flows, badges = self._flows()
        labels = self._labels()
        debug = self._debug() if self.debug else ""
        legend_top = self.scene.legend_top or self._content_bottom() + 34
        legend, legend_h = self._legend(legend_top)
        card, card_h = self._card(legend_top + legend_h + 10)
        height = math.ceil(legend_top + legend_h + 10 + card_h + 24)
        self.issues.extend(Linter(self.geo, self.shapes, self.scene.width, legend_top).run())
        width = self.scene.width
        quote = {'"': "&quot;"}
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height}" '
                f'viewBox="0 0 {width:.0f} {height}" role="img" aria-label="{escape(self.scene.title, quote)}">')
        parts = [head, self._defs(), self._background(width, height)]
        if self.scene.title:
            parts.append(f'<text class="title" x="40" y="66">{escape(self.scene.title)}</text>')
        if self.scene.subtitle:
            parts.append(f'<text class="subtitle" x="40" y="94">{escape(self.scene.subtitle)}</text>')
        if self.scene.stamp:
            parts.append(f'<text class="stamp" x="{width - 40:.0f}" y="94" text-anchor="end">{escape(self.scene.stamp)}</text>')
        parts += [f'<g filter="url(#plate)">{plates}</g>', plate_text, solids, flows, icons, labels, badges, debug,
                  legend, card, "</svg>\n"]
        return "".join(parts)

    # ---------------------------------------------------------------- layout fit
    def _fit(self) -> tuple[float, Point]:
        """Resolve 'auto' scale/origin: centre the scene and put its top near y = 175."""
        corners: list[Point3] = []
        for p in self.scene.plates:
            corners += [(x, y, z) for x in (p.x0, p.x1) for y in (p.y0, p.y1) for z in (p.z - p.thickness, p.z)]
        for s in self.scene.solids:
            corners += [(x, y, z) for x in (s.x0, s.x1 + s.ghost) for y in (s.y0 - s.ghost, s.y1) for z in (s.z0, s.top)]
        if not corners:
            return self.scene.scale or 34.0, self.scene.origin or (140.0, 600.0)
        sums = [x + y for x, y, _ in corners]
        span = max((max(sums) - min(sums)) * COS30, 1e-6)
        margin = 190.0
        scale = self.scene.scale or max(12.0, min(44.0, (self.scene.width - 2 * margin) / span))
        if self.scene.origin is not None:
            return scale, self.scene.origin
        ox = margin + ((self.scene.width - 2 * margin) - span * scale) / 2 - min(sums) * COS30 * scale
        oy = 175.0 - min((y - x) * 0.5 * scale - z * scale for x, y, z in corners)
        return scale, (ox, oy)

    # ---------------------------------------------------------------- primitives
    def _poly(self, *corners: Point3) -> str:
        return self.proj.fmt([self.proj.point(*c) for c in corners])

    def _box(self, x0: float, y0: float, x1: float, y1: float, z0: float, z1: float, t: Tint) -> str:
        left = self._poly((x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1))
        right = self._poly((x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1))
        top = self._poly((x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (x1, y0, z1))
        return ('<g stroke-linejoin="round">'
                f'<polygon points="{left}" fill="{t.left}" stroke="{t.stroke}" stroke-width="1"/>'
                f'<polygon points="{right}" fill="{t.right}" stroke="{t.stroke}" stroke-width="1"/>'
                f'<polygon points="{top}" fill="{t.top}" stroke="{t.stroke}" stroke-width="1"/></g>')

    def _box_hull(self, x0: float, y0: float, x1: float, y1: float, z0: float, z1: float) -> Polygon:
        return self.geo.hull([self.proj.point(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)])

    def _skew_text(self, origin: Point, u: Point, v: Point, text: str, css: str, size: float, bold: bool,
                   spacing: float = 0.0, attrs: str = "") -> tuple[str, Polygon, float]:
        """Text whose baseline runs along screen vector ``u`` with glyphs standing against ``v``."""
        x, y = origin
        width = self.metrics.width(text, size, bold, spacing)
        a, d = 0.72 * size, 0.22 * size
        poly = [(x - a * v[0], y - a * v[1]), (x + width * u[0] - a * v[0], y + width * u[1] - a * v[1]),
                (x + width * u[0] + d * v[0], y + width * u[1] + d * v[1]), (x + d * v[0], y + d * v[1])]
        svg = (f'<text class="{css}"{attrs} transform="matrix({u[0]:.4f},{u[1]:.4f},{v[0]:.4f},{v[1]:.4f},'
               f'{x:.1f},{y:.1f})">{escape(text)}</text>')
        return svg, poly, width

    def _badge(self, x: float, y: float, number: int, colour: str, radius: float) -> str:
        return (f'<g><circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" fill="{colour}" stroke="#FFFFFF" stroke-width="2.5"/>'
                f'<text class="badge" x="{x:.1f}" y="{y + 4.8:.1f}" text-anchor="middle">{number}</text></g>')

    # ---------------------------------------------------------------- plates
    def _plates(self) -> tuple[str, str]:
        boxes: list[str] = []
        texts: list[str] = []
        for p in sorted(self.scene.plates, key=lambda q: (q.z, (q.y0 + q.y1) - (q.x0 + q.x1))):
            boxes.append(self._box(p.x0, p.y0, p.x1, p.y1, p.z - p.thickness, p.z, self.palette.plate(p.hue)))
            self.shapes.append(Shape("plate", p.id, p.id, self._box_hull(p.x0, p.y0, p.x1, p.y1, p.z - p.thickness, p.z)))
            texts.append(self._plate_text(p))
        return "".join(boxes), "".join(texts)

    def _plate_text(self, p: Plate) -> str:
        if not p.label:
            return ""
        s = self.proj.scale
        rows = [(p.label, "gt", 13.0, 1.1)] + ([(p.sublabel, "gts", 11.5, 0.6)] if p.sublabel else [])
        first = 22.0 if p.sublabel else 10.0
        if p.label_side == "left":
            lx, ly = p.label_at or (p.x0 + first / s, p.y0 + 0.45)
            u, v = (COS30, 0.5), (-COS30, 0.5)
            room = (p.y1 - ly - 0.3) * s
        else:
            lx, ly = p.label_at or (p.x0 + 0.45, p.y1 - first / s)
            u, v = (COS30, -0.5), (COS30, 0.5)
            room = (p.x1 - lx - 0.3) * s
        out = ""
        for i, (text, css, size, spacing) in enumerate(rows):
            step = 15.0 * i / s
            point = (lx - step, ly) if p.label_side == "left" else (lx, ly + step)
            svg, poly, width = self._skew_text(self.proj.point(point[0], point[1], p.z), u, v, text, css, size, True,
                                               spacing, f' fill="{self.palette.ink(p.hue)}"')
            if width > room:
                self.issues.append(f"plate '{p.id}': title '{text}' is {width - room:.0f}px longer than the plate edge")
            self.shapes.append(Shape("plate-text", text, p.id, poly))
            out += svg
        return out

    # ---------------------------------------------------------------- solids
    def _solids(self) -> tuple[str, str]:
        parts: list[str] = []
        icons: list[str] = []
        ordered = self._depth_order(self.scene.solids)
        for s in ordered:
            parts.append(f'<g data-id="{escape(s.id)}">{self._solid(s)}</g>')
            if s.icon:
                icons.append(self._icon(s))
        self._check_occlusion(ordered)
        return "".join(parts), "".join(icons)

    def _check_occlusion(self, ordered: list[Solid]) -> None:
        """Face text hidden by an object in front, or an icon floating over an object in front."""
        rank = {s.id: i for i, s in enumerate(ordered)}
        hulls = [(s.id, self._solid_hull(s)) for s in ordered]
        for shape in self.shapes:
            if shape.kind not in ("face-text", "icon"):
                continue
            owner = shape.key.split("#")[0]
            for other, hull in hulls:
                if rank[other] <= rank[owner] or not self.geo.overlap(shape.poly, hull, 1.0):
                    continue
                if shape.kind == "face-text":
                    self.issues.append(f"face text '{shape.name}' is hidden behind '{other}'; leave a gap of at least the "
                                       "front object's height between them, or use faceSide: left")
                else:
                    self.issues.append(f"icon of '{owner}' is drawn over '{other}', which stands in front of it; "
                                       "move one of them or set 'iconAt'")

    def _solid(self, s: Solid) -> str:
        if s.kind == "icon":
            return ""
        if s.kind == "cylinder":
            out = self._cylinder(s)
            if s.face:
                self.issues.append(f"{s.id}: cylinders have no flat face; use a label instead of 'face'")
        elif s.kind == "stack":
            out = ""
            layer_h = s.height / len(s.layers)
            for i, (name, tint) in enumerate(zip(s.layers, self.palette.layers(s.hue, len(s.layers)))):
                z0 = s.z0 + i * layer_h
                out += self._box(s.x0, s.y0, s.x1, s.y1, z0, z0 + layer_h, tint)
                out += self._face_lines(s, [name], z0, layer_h, tint=self.palette.ink(s.hue))
        else:
            tint = self.palette.solid(s.hue)
            out = ""
            for k in range(s.deck - 1, 0, -1):
                g = 0.3 * k
                out += self._box(s.x0 + g, s.y0 - g, s.x1 + g, s.y1 - g, s.z0, s.top, tint)
            out += self._box(s.x0, s.y0, s.x1, s.y1, s.z0, s.top, tint)
            if s.face:
                if len(s.face) > 2:
                    self.issues.append(f"{s.id}: 'face' takes at most two lines; the rest were dropped")
                out += self._face_lines(s, s.face[:2], s.z0, s.height, tint=self.palette.ink(s.hue))
            out += self._top_text(s)
        self.shapes.append(Shape("solid", s.id, s.id, self._solid_hull(s)))
        return out

    def _solid_hull(self, s: Solid) -> Polygon:
        if s.kind == "icon":
            x, y = self.proj.point(s.xm, s.ym, s.z0)
            size = s.icon_size
            return self.geo.rect(x - 0.42 * size, y - 0.88 * size, 0.84 * size, 0.9 * size)
        if s.kind == "cylinder":
            pts: list[Point] = []
            rx, ry = s.radius * self.proj.scale * COS30 * math.sqrt(2), s.radius * self.proj.scale * 0.5 * math.sqrt(2)
            for z in (s.z0, s.top):
                cx, cy = self.proj.point(s.xm, s.ym, z)
                pts += self.geo.ellipse(cx, cy, rx, ry)
            return self.geo.hull(pts)
        return self._box_hull(s.x0, s.y0 - s.ghost, s.x1 + s.ghost, s.y1, s.z0, s.top)

    def _cylinder(self, s: Solid) -> str:
        tint = self.palette.solid(s.hue)
        gid = "cyl-" + re.sub(r"[^\w-]", "", s.hue)
        self.gradients[gid] = (f'<linearGradient id="{gid}" x1="0" x2="1" y1="0" y2="0">'
                               f'<stop offset="0" stop-color="{tint.left}"/><stop offset="0.55" stop-color="#FFFFFF"/>'
                               f'<stop offset="1" stop-color="{tint.right}"/></linearGradient>')
        bx, by = self.proj.point(s.xm, s.ym, s.z0)
        tx, ty = self.proj.point(s.xm, s.ym, s.top)
        rx, ry = s.radius * self.proj.scale * COS30 * math.sqrt(2), s.radius * self.proj.scale * 0.5 * math.sqrt(2)
        mid = (by + ty) / 2
        return (f'<path d="M{tx - rx:.1f},{ty:.1f} L{bx - rx:.1f},{by:.1f} A{rx:.1f},{ry:.1f} 0 0 0 {bx + rx:.1f},{by:.1f} '
                f'L{tx + rx:.1f},{ty:.1f} Z" fill="url(#{gid})" stroke="{tint.stroke}" stroke-width="1"/>'
                f'<path d="M{tx - rx:.1f},{mid:.1f} A{rx:.1f},{ry:.1f} 0 0 0 {tx + rx:.1f},{mid:.1f}" fill="none" '
                f'stroke="{tint.stroke}" stroke-width="1" opacity="0.7"/>'
                f'<ellipse cx="{tx:.1f}" cy="{ty:.1f}" rx="{rx:.1f}" ry="{ry:.1f}" fill="#FFFFFF" stroke="{tint.stroke}" '
                'stroke-width="1"/>')

    def _face_lines(self, s: Solid, lines: list[str], z0: float, height: float, tint: str) -> str:
        """One or two lines of text on a vertical face (title bold, second line smaller)."""
        scale, inset = self.proj.scale, 7.0
        face_px = height * scale
        if len(lines) == 2:
            offsets = [face_px / 2 + 3.45, face_px / 2 - 9.55]
            if face_px < 26:
                self.issues.append(f"{s.id}: face is {face_px:.0f}px tall, too short for two lines; raise 'h' or use one line")
        else:
            offsets = [face_px / 2 - 2.95]
        if s.face_side == "left":
            room, u = (s.y1 - s.y0) * scale - 2 * inset, (COS30, 0.5)
        else:
            room, u = (s.x1 - s.x0) * scale - 2 * inset, (COS30, -0.5)
        out = ""
        for i, (text, offset) in enumerate(zip(lines, offsets)):
            z = z0 + offset / scale
            origin = (self.proj.point(s.x0, s.y0 + inset / scale, z) if s.face_side == "left"
                      else self.proj.point(s.x0 + inset / scale, s.y1, z))
            css, size, bold = ("face", 11.5, True) if i == 0 else ("facem", 10.0, False)
            svg, poly, width = self._skew_text(origin, u, (0.0, 1.0), text, css, size, bold, 0.0, f' fill="{tint}"')
            if width > room + 0.5:
                self.issues.append(f"{s.id}: face text '{text}' is {width - room:.0f}px too wide; shorten it or widen the object")
            self.shapes.append(Shape("face-text", f"{s.id}: {text}", s.id, poly))
            out += svg
        return out

    def _top_text(self, s: Solid) -> str:
        if not s.top_text:
            return ""
        scale, size, spacing = self.proj.scale, 13.0, 1.1
        ascent = 0.72 * size
        if (s.y1 - s.y0) >= (s.x1 - s.x0):
            start = s.top_text_at if s.top_text_at is not None else s.y0 + 0.4
            origin = self.proj.point(s.xm - ascent / (2 * scale), start, s.top)
            u, v, room = (COS30, 0.5), (-COS30, 0.5), (s.y1 - start - 0.3) * scale
        else:
            start = s.top_text_at if s.top_text_at is not None else s.x0 + 0.4
            origin = self.proj.point(start, s.ym + ascent / (2 * scale), s.top)
            u, v, room = (COS30, -0.5), (COS30, 0.5), (s.x1 - start - 0.3) * scale
        svg, poly, width = self._skew_text(origin, u, v, s.top_text, "toptext", size, True, spacing,
                                           f' fill="{self.palette.ink(s.hue)}"')
        if width > room:
            self.issues.append(f"{s.id}: top text is {width - room:.0f}px longer than the top face")
        self.shapes.append(Shape("face-text", f"{s.id}: {s.top_text}", s.id, poly))
        return svg

    def _icon(self, s: Solid) -> str:
        ax, ay = s.icon_at if s.icon_at is not None else (s.xm, s.ym)
        x, y = self.proj.point(ax, ay, s.z0 if s.kind == "icon" else s.top)
        size = s.icon_size
        left, top = x - size / 2, y - 0.93 * size
        out = (f'<ellipse cx="{x:.1f}" cy="{y:.1f}" rx="{0.34 * size:.1f}" ry="{0.11 * size:.1f}" fill="#1B2A3A" '
               'opacity="0.13"/>')
        if s.icon.startswith("#"):
            if s.icon[1:] in self.scene.symbols:
                out += f'<use href="{escape(s.icon)}" x="{left:.1f}" y="{top:.1f}" width="{size:.1f}" height="{size:.1f}"/>'
            else:
                self.issues.append(f"{s.id}: icon symbol '{s.icon}' was not imported (see importSymbols)")
        elif self.icons.has(s.icon):
            out += self.icons.render(s.icon, left, top, size, s.icon_colour)
        else:
            self.issues.append(f"{s.id}: unknown icon '{s.icon}'; run `generate_3d.py icons` to see the built-in set")
            out += (f'<rect x="{left:.1f}" y="{top:.1f}" width="{size:.1f}" height="{size:.1f}" rx="6" fill="#C9CED6"/>'
                    f'<text x="{x:.1f}" y="{top + size * 0.68:.1f}" text-anchor="middle" font-size="{size * 0.5:.0f}" '
                    'fill="#FFFFFF">?</text>')
        self.shapes.append(Shape("icon", s.id, s.id if s.kind != "icon" else f"{s.id}#icon",
                                 self.geo.rect(left + size * 0.08, top + size * 0.05, size * 0.84, size * 0.9)))
        return out

    def _depth_order(self, solids: list[Solid]) -> list[Solid]:
        """Painter's order: draw an object before every object that hides part of it."""
        count = len(solids)
        hulls = [self._solid_hull(s) for s in solids]
        after: list[set[int]] = [set() for _ in range(count)]
        indegree = [0] * count
        for i in range(count):
            for j in range(i + 1, count):
                if not self.geo.overlap(hulls[i], hulls[j], 0.5):
                    continue
                a, b = (i, j) if self._behind(solids[i], solids[j]) else (j, i)
                if b not in after[a]:
                    after[a].add(b)
                    indegree[b] += 1

        def depth(k: int) -> tuple[float, float]:
            return solids[k].z0, solids[k].ym - solids[k].xm

        ready = sorted((i for i in range(count) if indegree[i] == 0), key=depth)
        order: list[int] = []
        while ready:
            i = ready.pop(0)
            order.append(i)
            for j in after[i]:
                indegree[j] -= 1
                if indegree[j] == 0:
                    ready.append(j)
            ready.sort(key=depth)
        if len(order) < count:
            self.issues.append("objects overlap in a cycle; fell back to a simple back-to-front order")
            order = sorted(range(count), key=depth)
        return [solids[i] for i in order]

    def _behind(self, a: Solid, b: Solid) -> bool:
        """True when ``a`` must be drawn before ``b``."""
        eps = 1e-6
        a_behind = a.x0 >= b.x1 + b.ghost - eps or a.y1 <= b.y0 - b.ghost + eps
        b_behind = b.x0 >= a.x1 + a.ghost - eps or b.y1 <= a.y0 - a.ghost + eps
        if a_behind != b_behind:
            return a_behind
        if a.top <= b.z0 + eps or b.top <= a.z0 + eps:
            return a.top <= b.z0 + eps
        return (a.ym - a.xm) < (b.ym - b.xm)

    def _check_intersections(self) -> None:
        solids = self.scene.solids
        for i, a in enumerate(solids):
            for b in solids[i + 1:]:
                x = min(a.x1 + a.ghost, b.x1 + b.ghost) - max(a.x0, b.x0)
                y = min(a.y1, b.y1) - max(a.y0 - a.ghost, b.y0 - b.ghost)
                z = min(a.top, b.top) - max(a.z0, b.z0)
                if x > 0.02 and y > 0.02 and z > 0.02:
                    self.issues.append(f"objects '{a.id}' and '{b.id}' intersect in 3D; move one of them")

    # ---------------------------------------------------------------- flows, labels
    def _flows(self) -> tuple[str, str]:
        lines: list[str] = []
        badges: list[str] = []
        for f in self.scene.flows:
            style = self.scene.styles[f.style]
            pts = [self.proj.point(*p) for p in self.router.route(f)]
            dash = f' stroke-dasharray="{style.dash}"' if style.dash else ""
            marker = f' marker-end="url(#{self._marker_id(f.style)})"' if f.head else ""
            if f.both:
                marker += f' marker-start="url(#{self._marker_id(f.style)})"'
            lines.append(f'<polyline points="{self.proj.fmt(pts)}" fill="none" stroke="{style.colour}" '
                         f'stroke-width="{style.width}" stroke-linecap="round" stroke-linejoin="round"{dash}{marker}/>')
            self.shapes.append(Shape("flow", f.id, f.id, pts, polyline=True))
            if f.text:
                lines.append(self._flow_text(f, pts, style))
            if f.badge is None:
                continue
            bx, by = self.geo.at(pts, f.badge_at)
            badges.append(self._badge(bx, by, f.badge, style.colour, 13.0))
            self.shapes.append(Shape("badge", f"badge {f.badge}", f.id, self.geo.ellipse(bx, by, 14.0, 14.0, 16)))
            if self.geo.length(pts) < 64:
                self.issues.append(f"flow {f.id}: only {self.geo.length(pts):.0f}px long, so badge {f.badge} hides it; "
                                   "move the objects apart")
            elif (f.head and math.dist((bx, by), pts[-1]) < 26) or (f.both and math.dist((bx, by), pts[0]) < 26):
                self.issues.append(f"flow {f.id}: badge {f.badge} sits on an arrowhead; change 'badgeAt'")
        return "".join(lines), "".join(badges)

    def _flow_text(self, f: Flow, pts: list[Point], style: FlowStyle) -> str:
        """A short protocol or data label beside the line, e.g. HTTPS or 'orders'."""
        px, py = self.geo.at(pts, f.text_at)
        if f.text_offset is not None:
            dx, dy = f.text_offset
        else:
            seg = next(((pts[i], pts[i + 1]) for i in range(len(pts) - 1)
                        if self.geo.length(pts[: i + 2]) >= self.geo.length(pts) * f.text_at), (pts[0], pts[-1]))
            vx, vy = seg[1][0] - seg[0][0], seg[1][1] - seg[0][1]
            norm = math.hypot(vx, vy) or 1.0
            nx, ny = vy / norm, -vx / norm
            if ny > 0:
                nx, ny = -nx, -ny
            dx, dy = nx * 12, ny * 12
        x, y = px + dx, py + dy
        width = self.metrics.width(f.text, 12.0, True)
        anchor = "start" if dx >= 0 else "end"
        left = x if anchor == "start" else x - width
        self.shapes.append(Shape("label", f.text, f.id, self.geo.rect(left - 2, y - 10, width + 4, 13)))
        return (f'<text class="fl" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" style="fill:{style.colour}">'
                f'{escape(f.text)}</text>')

    def _labels(self) -> str:
        out: list[str] = []
        for lab in self.scene.labels:
            ax, ay = self.proj.point(*self._anchor(lab))
            tx, ty = ax + lab.dx, ay + lab.dy
            rows = [(lab.title, "lt", 15.0, True)] + [(line, "ls", 13.0, False) for line in lab.lines]
            width = max(self.metrics.width(text, size, bold) for text, _, size, bold in rows)
            if lab.leader:
                out.append(f'<line x1="{tx:.1f}" y1="{ty:.1f}" x2="{ax:.1f}" y2="{ay:.1f}" class="leader"/>'
                           f'<circle cx="{ax:.1f}" cy="{ay:.1f}" r="3.4" class="leader-dot"/>')
                self.shapes.append(Shape("leader", lab.title, lab.id, [(tx, ty), (ax, ay)], polyline=True))
                if lab.align == "end":
                    x, base = tx - 8, ty + 5
                elif lab.align == "start":
                    x, base = tx + 8, ty + 5
                else:
                    x, base = tx, (ty - 19 * (len(rows) - 1) - 10 if lab.dy < 0 else ty + 22)
            else:
                x, base = tx, ty
            for i, (text, css, _, _) in enumerate(rows):
                out.append(f'<text class="{css}" x="{x:.1f}" y="{base + 19 * i:.1f}" text-anchor="{lab.align}">'
                           f'{escape(text)}</text>')
            left = x - width if lab.align == "end" else (x - width / 2 if lab.align == "middle" else x)
            top, bottom = base - 11.5, base + 19 * (len(rows) - 1) + 4
            self.shapes.append(Shape("label", lab.title, lab.id, self.geo.rect(left - 2, top, width + 4, bottom - top)))
        return "".join(out)

    def _anchor(self, lab: Label) -> Point3:
        if lab.anchor is not None:
            return lab.anchor
        s = self.solids[lab.target]
        at = lab.at
        if at == "auto":
            if lab.dy < 0:
                at = "top-back" if abs(lab.dx) < 0.6 * abs(lab.dy) else ("top-left" if lab.dx < 0 else "top-right")
            else:
                at = "left-face" if lab.dx < 0 else "right-face-low"
        mid = s.z0 + 0.5 * s.height
        if s.kind == "cylinder":
            r, k = s.radius, 0.55 * s.radius
            points: dict[str, Point3] = {
                "top": (s.xm, s.ym, s.top), "top-left": (s.xm - k, s.ym - k, s.top),
                "top-right": (s.xm + k, s.ym + k, s.top), "top-back": (s.xm + k, s.ym - k, s.top),
                "top-front": (s.xm - k, s.ym + k, s.top), "left-face": (s.xm - 0.9 * r, s.ym, mid),
                "right-face": (s.xm, s.ym + 0.9 * r, mid), "right-face-low": (s.xm, s.ym + 0.9 * r, s.z0 + 0.2 * s.height),
            }
        else:
            w, d = s.x1 - s.x0, s.y1 - s.y0
            points = {
                "top": (s.xm, s.ym, s.top), "top-left": (s.x0 + 0.22 * w, s.y0 + 0.22 * d, s.top),
                "top-right": (s.x1 - 0.22 * w, s.y1 - 0.22 * d, s.top),
                "top-back": (s.x1 - 0.22 * w, s.y0 + 0.22 * d, s.top),
                "top-front": (s.x0 + 0.22 * w, s.y1 - 0.22 * d, s.top), "left-face": (s.x0, s.ym, mid),
                "right-face": (s.xm, s.y1, mid), "right-face-low": (s.xm, s.y1, s.z0 + 0.15 * s.height),
            }
        return points[at]

    # ---------------------------------------------------------------- legend, card, chrome
    def _used_styles(self) -> list[str]:
        names: list[str] = []
        for f in self.scene.flows:
            if f.style not in names:
                names.append(f.style)
        return names

    def _legend(self, y: float) -> tuple[str, float]:
        names = self.scene.legend if self.scene.legend is not None else self._used_styles()
        if not names:
            return "", 0.0
        out, x, row = "", 40.0, 0
        for name in names:
            style = self.scene.styles[name]
            text_w = self.metrics.width(style.label, 13.5)
            if x > 40 and x + 46 + text_w > self.scene.width - 40:
                row, x = row + 1, 40.0
            ly = y + row * 30
            dash = f' stroke-dasharray="{style.dash}"' if style.dash else ""
            out += (f'<line x1="{x:.1f}" x2="{x + 36:.1f}" y1="{ly:.1f}" y2="{ly:.1f}" stroke="{style.colour}" '
                    f'stroke-width="{style.width}"{dash} marker-end="url(#{self._marker_id(name)})"/>'
                    f'<text class="pl" x="{x + 46:.1f}" y="{ly + 5:.1f}">{escape(style.label)}</text>')
            x += 46 + text_w + 44
        return out, (row + 1) * 30.0

    def _card(self, y: float) -> tuple[str, float]:
        steps, notes = self.scene.steps, self.scene.notes
        if not steps and not notes:
            return "", 0.0
        width, columns = self.scene.width, 4
        column = (width - 96) / columns
        parts: list[str] = []
        cursor = y + 34
        if steps:
            parts.append(f'<text class="ph" x="48" y="{cursor:.1f}">{escape(self.scene.steps_title)}</text>')
            wrapped = [self.metrics.wrap(st.text, 14.0, column - 52) for st in steps]
            centre = cursor + 31
            for first in range(0, len(steps), columns):
                row = range(first, min(first + columns, len(steps)))
                for i in row:
                    cx = 61 + (i % columns) * column
                    parts.append(self._badge(cx, centre, i + 1, self.scene.styles[steps[i].style].colour, 12.5))
                    for k, line in enumerate(wrapped[i]):
                        parts.append(f'<text class="pt" x="{cx + 21:.1f}" y="{centre + 5 + 18 * k:.1f}">{escape(line)}</text>')
                    if len(wrapped[i]) > 2:
                        self.issues.append(f"step {i + 1} wraps to {len(wrapped[i])} lines; keep steps to about 80 characters")
                centre += 18 * max(2, max(len(wrapped[i]) for i in row)) + 22
            cursor = centre - 31
        if notes:
            parts.append(f'<line x1="48" x2="{width - 48:.0f}" y1="{cursor + 12:.1f}" y2="{cursor + 12:.1f}" stroke="#E6EBF1"/>')
            parts.append(f'<text class="ph" x="48" y="{cursor + 40:.1f}" font-size="15">{escape(self.scene.notes_title)}</text>')
            for i, text in enumerate(notes):
                nx = 48 + (i % columns) * column
                ny = cursor + 70 + (i // columns) * 26
                parts.append(f'<circle cx="{nx + 5:.1f}" cy="{ny - 5:.1f}" r="4" fill="#8B7FD6"/>'
                             f'<text class="pt" x="{nx + 16:.1f}" y="{ny:.1f}" font-size="13.5">{escape(text)}</text>')
                if self.metrics.width(text, 13.5) > column - 26:
                    self.issues.append(f"note '{text}' is wider than its column; shorten it")
            cursor += 70 + ((len(notes) - 1) // columns) * 26
        height = cursor + 22 - y
        card = (f'<rect x="24" y="{y:.1f}" width="{width - 48:.0f}" height="{height:.0f}" rx="16" fill="#FFFFFF" '
                'stroke="#DCE2EA" filter="url(#card)"/>')
        return card + "".join(parts), height

    def _marker_id(self, style: str) -> str:
        return "arrow-" + re.sub(r"[^\w-]", "-", style)

    def _content_bottom(self) -> float:
        ys = [y for s in self.shapes if s.kind in ("plate", "solid", "label", "badge", "icon") for _, y in s.poly]
        return max(ys) if ys else 600.0

    def _background(self, width: float, height: int) -> str:
        fill = "url(#bg)" if self.scene.background == "gradient" else escape(self.scene.background)
        return f'<rect width="{width:.0f}" height="{height}" fill="{fill}"/>'

    def _debug(self) -> str:
        out: list[str] = []
        for s in self.scene.solids:
            x, y = self.proj.point(s.xm, s.ym, s.top)
            out.append(f'<text class="dbg" x="{x:.1f}" y="{y + 14:.1f}" text-anchor="middle">{escape(s.id)}</text>')
        for p in self.scene.plates:
            for cx, cy in ((p.x0, p.y0), (p.x1, p.y0), (p.x0, p.y1), (p.x1, p.y1)):
                x, y = self.proj.point(cx, cy, p.z)
                out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2" fill="#C2185B"/>'
                           f'<text class="dbg" x="{x + 4:.1f}" y="{y - 4:.1f}">{cx:g},{cy:g}</text>')
        x0, y0 = self.proj.point(0, 0, 0)
        for (dx, dy, dz), name, colour in (((2, 0, 0), "+x", "#D32F2F"), ((0, 2, 0), "+y", "#388E3C"), ((0, 0, 2), "+z", "#1976D2")):
            x, y = self.proj.point(dx, dy, dz)
            out.append(f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x:.1f}" y2="{y:.1f}" stroke="{colour}" stroke-width="2"/>'
                       f'<text class="dbg" x="{x + 3:.1f}" y="{y:.1f}" style="fill:{colour}">{name}</text>')
        return "".join(out)

    def _defs(self) -> str:
        markers = "".join(
            f'<marker id="{self._marker_id(name)}" viewBox="0 0 10 10" refX="8.5" refY="5" markerWidth="12" '
            'markerHeight="12" markerUnits="userSpaceOnUse" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{style.colour}"/></marker>'
            for name, style in self.scene.styles.items()
        )
        return f"""<defs><style>
  text {{ font-family: Arial, 'Liberation Sans', Helvetica, sans-serif; }}
  .lt {{ font-size: 15px; font-weight: 700; fill: #1B2430; }}
  .ls {{ font-size: 13px; fill: #465161; }}
  .lt, .ls, .fl {{ paint-order: stroke; stroke: #FFFFFF; stroke-width: 4px; stroke-linejoin: round; }} {HALO_MARKER}
  .fl {{ font-size: 12px; font-weight: 700; }}
  .gt {{ font-size: 13px; font-weight: 700; letter-spacing: 1.1px; opacity: 0.8; }}
  .gts {{ font-size: 11.5px; font-weight: 700; letter-spacing: 0.6px; opacity: 0.7; }}
  .face {{ font-size: 11.5px; font-weight: 700; }}
  .facem {{ font-size: 10px; opacity: 0.8; }}
  .toptext {{ font-size: 13px; font-weight: 700; letter-spacing: 1.1px; opacity: 0.75; }}
  .badge {{ font-size: 13.5px; font-weight: 700; fill: #FFFFFF; }}
  .leader {{ stroke: #8792A2; stroke-width: 1.2; }}
  .leader-dot {{ fill: #FFFFFF; stroke: #6B7482; stroke-width: 1.4; }}
  .title {{ font-size: 32px; font-weight: 700; fill: #111827; }}
  .subtitle {{ font-size: 16px; fill: #465161; }}
  .stamp {{ font-size: 12.5px; fill: #6B7482; }}
  .ph {{ font-size: 17px; font-weight: 700; fill: #111827; }}
  .pt {{ font-size: 14px; fill: #2F3947; }}
  .pl {{ font-size: 13.5px; fill: #2F3947; }}
  .dbg {{ font-family: monospace; font-size: 10px; fill: #C2185B; }}
</style>{"".join(self.scene.symbols.values())}{markers}{"".join(self.gradients.values())}
<filter id="card" x="-5%" y="-20%" width="110%" height="140%"><feDropShadow dx="0" dy="6" stdDeviation="10" flood-color="#1B2A3A" flood-opacity="0.08"/></filter>
<filter id="plate" x="-10%" y="-10%" width="120%" height="130%"><feDropShadow dx="0" dy="8" stdDeviation="9" flood-color="#1B2A3A" flood-opacity="0.10"/></filter>
<linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FBFCFE"/><stop offset="1" stop-color="#EEF2F7"/></linearGradient>
</defs>"""


class Linter:
    """Finds overlapping, clipped and colliding elements in a rendered scene."""

    def __init__(self, geo: Geometry, shapes: list[Shape], width: float, bottom: float) -> None:
        self.geo = geo
        self.shapes = shapes
        self.width = width
        self.bottom = bottom
        self.own = {("leader", "label"), ("flow", "label")}
        self.rules = [
            ("label", "label", "move one label (dx/dy)"),
            ("label", "solid", "move the label off the object"),
            ("label", "icon", "move the label off the icon"),
            ("label", "badge", "move the label or the badge (badgeAt)"),
            ("label", "plate-text", "move the label or the plate title (labelAt)"),
            ("label", "face-text", "move the label"),
            ("leader", "label", "the leader line crosses another label; move a label"),
            ("leader", "face-text", "the leader line crosses face text; change 'at' or the offset"),
            ("leader", "plate-text", "the leader line crosses a plate title; anchor the label elsewhere or move the title"),
            ("plate-text", "face-text", "the plate title touches face text; leave more plate in front of the object or set "
                                        "'labelAt'"),
            ("flow", "face-text", "land the arrow elsewhere ('cross', 'startZ', 'endZ') or move the text"),
            ("flow", "plate-text", "move the plate title (labelAt) or the arrow"),
            ("flow", "label", "move the label"),
            ("badge", "badge", "change 'badgeAt' on one flow"),
            ("badge", "face-text", "change 'badgeAt'"),
            ("badge", "icon", "change 'badgeAt'"),
            ("badge", "plate-text", "change 'badgeAt' or the plate title position"),
            ("icon", "icon", "move or shrink one icon"),
            ("icon", "face-text", "move the icon ('iconAt') or the top text ('topTextAt')"),
            ("plate-text", "solid", "the plate title is hidden behind an object; set 'labelAt' or move the object"),
        ]

    def run(self) -> list[str]:
        issues: list[str] = []
        for s in self.shapes:
            if s.kind not in ("plate", "solid", "label", "badge", "icon", "plate-text"):
                continue
            xs, ys = [p[0] for p in s.poly], [p[1] for p in s.poly]
            if min(xs) < 4 or max(xs) > self.width - 4:
                issues.append(f"{s.kind} '{s.name}' runs off the canvas (x {min(xs):.0f} to {max(xs):.0f}); move it or "
                              "change canvas scale/origin")
            if min(ys) < 104:
                issues.append(f"{s.kind} '{s.name}' reaches into the title area (top at y {min(ys):.0f}); move it down")
            if max(ys) > self.bottom - 6:
                issues.append(f"{s.kind} '{s.name}' overlaps the legend; lower canvas.legendTop or move it up")
        for kind_a, kind_b, hint in self.rules:
            group_a = [s for s in self.shapes if s.kind == kind_a]
            group_b = [s for s in self.shapes if s.kind == kind_b]
            for i, a in enumerate(group_a):
                for j, b in enumerate(group_b):
                    if (kind_a == kind_b and j <= i) or (a.key == b.key and (kind_a, kind_b) in self.own):
                        continue
                    if self._hit(a, b):
                        issues.append(f"{a.kind} '{a.name}' overlaps {b.kind} '{b.name}'; {hint}")
        return list(dict.fromkeys(issues))

    def _parts(self, s: Shape) -> list[Polygon]:
        if s.polyline:
            return [[s.poly[i], s.poly[i + 1]] for i in range(len(s.poly) - 1)]
        return [s.poly]

    def _hit(self, a: Shape, b: Shape) -> bool:
        return any(self.geo.overlap(p, q, 1.0) for p in self._parts(a) for q in self._parts(b))


# ===================================================================== 2D inventory and draft


@dataclass
class Text2D:
    x: float
    y: float
    size: float
    bold: bool
    text: str
    owner: Box2D | None = None


@dataclass
class Box2D:
    x: float
    y: float
    w: float
    h: float
    fill: str
    stroke: str
    texts: list[Text2D] = field(default_factory=list[Text2D])
    children: list[Box2D] = field(default_factory=list)
    parent: Box2D | None = None
    kind: str = "shape"
    title: str = ""
    lines: list[str] = field(default_factory=list[str])
    key: str = ""

    @property
    def area(self) -> float:
        return self.w * self.h

    def contains(self, x: float, y: float, pad: float = 0.0) -> bool:
        return self.x - pad <= x <= self.x + self.w + pad and self.y - pad <= y <= self.y + self.h + pad

    def encloses(self, other: Box2D, tol: float = 1.5) -> bool:
        return (self.area > other.area and self.x - tol <= other.x and self.y - tol <= other.y
                and other.x + other.w <= self.x + self.w + tol and other.y + other.h <= self.y + self.h + tol)


@dataclass
class Path2D:
    points: list[Point]
    arrow: bool
    dashed: bool
    stroke: str
    both: bool = False
    source: Box2D | None = None
    target: Box2D | None = None
    label: str = ""


class SvgReader:
    """Collects rectangles, text and connectors from a flat SVG, resolving transforms and CSS classes."""

    def __init__(self) -> None:
        self.boxes: list[Box2D] = []
        self.texts: list[Text2D] = []
        self.paths: list[Path2D] = []
        self.rules: dict[str, dict[str, str]] = {}
        self.view: tuple[float, float, float, float] = (0.0, 0.0, 1600.0, 1000.0)
        self.skip = {"defs", "marker", "symbol", "clipPath", "mask", "pattern", "style", "title", "desc", "metadata"}
        self.inherited = ("fill", "stroke", "stroke-dasharray", "marker-end", "marker-start", "font-size", "font-weight",
                          "text-anchor")

    def read(self, path: Path) -> None:
        root = ET.parse(path).getroot()
        numbers = [float(v) for v in re.findall(r"-?[\d.]+", root.get("viewBox", ""))]
        if len(numbers) == 4:
            self.view = (numbers[0], numbers[1], numbers[2], numbers[3])
        else:
            self.view = (0.0, 0.0, self._length(root.get("width", "1600")), self._length(root.get("height", "1000")))
        for el in root.iter():
            if self._tag(el) == "style" and el.text:
                self._css(el.text)
        self._walk(root, (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), {})

    def _tag(self, el: ET.Element) -> str:
        return el.tag.split("}")[-1] if isinstance(el.tag, str) else ""

    def _length(self, value: str) -> float:
        match = re.match(r"-?[\d.]+", value.strip())
        return float(match.group(0)) if match else 0.0

    def _css(self, text: str) -> None:
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
        for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            props = self._declarations(body)
            for selector in selectors.split(","):
                self.rules.setdefault(selector.strip(), {}).update(props)

    def _declarations(self, body: str) -> dict[str, str]:
        props: dict[str, str] = {}
        for item in body.split(";"):
            if ":" in item:
                key, value = item.split(":", 1)
                props[key.strip()] = value.strip()
        return props

    def _props(self, el: ET.Element, tag: str, inherited: dict[str, str]) -> dict[str, str]:
        props = dict(inherited)
        props.update(self.rules.get(tag, {}))
        for cls in el.get("class", "").split():
            props.update(self.rules.get(f".{cls}", {}))
            props.update(self.rules.get(f"{tag}.{cls}", {}))
        for key in ("fill", "stroke", "stroke-dasharray", "marker-end", "marker-start", "font-size", "font-weight",
                    "text-anchor"):
            if el.get(key) is not None:
                props[key] = str(el.get(key))
        props.update(self._declarations(el.get("style", "")))
        return props

    def _transform(self, text: str) -> tuple[float, ...]:
        m: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
        for name, args in re.findall(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)", text):
            v = [float(a) for a in re.findall(r"-?[\d.]+(?:e-?\d+)?", args)]
            if name == "matrix" and len(v) == 6:
                step = tuple(v)
            elif name == "translate":
                step = (1.0, 0.0, 0.0, 1.0, v[0] if v else 0.0, v[1] if len(v) > 1 else 0.0)
            elif name == "scale":
                sx = v[0] if v else 1.0
                step = (sx, 0.0, 0.0, v[1] if len(v) > 1 else sx, 0.0, 0.0)
            elif name == "rotate":
                a = math.radians(v[0] if v else 0.0)
                cx, cy = (v[1], v[2]) if len(v) == 3 else (0.0, 0.0)
                cos, sin = math.cos(a), math.sin(a)
                step = (cos, sin, -sin, cos, cx - cos * cx + sin * cy, cy - sin * cx - cos * cy)
            elif name == "skewX":
                step = (1.0, 0.0, math.tan(math.radians(v[0] if v else 0.0)), 1.0, 0.0, 0.0)
            elif name == "skewY":
                step = (1.0, math.tan(math.radians(v[0] if v else 0.0)), 0.0, 1.0, 0.0, 0.0)
            else:
                continue
            m = self._compose(m, step)
        return m

    def _compose(self, m: tuple[float, ...], n: tuple[float, ...]) -> tuple[float, ...]:
        a, b, c, d, e, f = m
        a2, b2, c2, d2, e2, f2 = n
        return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f)

    def _apply(self, m: tuple[float, ...], x: float, y: float) -> Point:
        return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]

    def _walk(self, el: ET.Element, matrix: tuple[float, ...], inherited: dict[str, str]) -> None:
        tag = self._tag(el)
        if tag in self.skip:
            return
        props = self._props(el, tag, inherited)
        m = self._compose(matrix, self._transform(el.get("transform", "")))
        if tag == "rect":
            self._rect(el, m, props)
        elif tag in ("circle", "ellipse"):
            self._ellipse(el, tag, m, props)
        elif tag == "text":
            self._text(el, m, props)
            return
        elif tag in ("path", "line", "polyline", "polygon"):
            self._connector(el, tag, m, props)
        passed = {k: props[k] for k in self.inherited if k in props}
        for child in el:
            self._walk(child, m, passed)

    def _num(self, el: ET.Element, key: str) -> float:
        return self._length(el.get(key, "0") or "0")

    def _painted(self, props: dict[str, str]) -> bool:
        return props.get("fill", "#000000") not in ("none", "transparent") or props.get("stroke", "none") != "none"

    def _add_box(self, pts: list[Point], props: dict[str, str]) -> None:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        self.boxes.append(Box2D(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys),
                                props.get("fill", "#000000"), props.get("stroke", "none")))

    def _rect(self, el: ET.Element, m: tuple[float, ...], props: dict[str, str]) -> None:
        x, y, w, h = self._num(el, "x"), self._num(el, "y"), self._num(el, "width"), self._num(el, "height")
        if w <= 0 or h <= 0 or not self._painted(props):
            return
        self._add_box([self._apply(m, px, py) for px in (x, x + w) for py in (y, y + h)], props)

    def _ellipse(self, el: ET.Element, tag: str, m: tuple[float, ...], props: dict[str, str]) -> None:
        cx, cy = self._num(el, "cx"), self._num(el, "cy")
        rx = self._num(el, "r") if tag == "circle" else self._num(el, "rx")
        ry = self._num(el, "r") if tag == "circle" else self._num(el, "ry")
        if rx <= 0 or ry <= 0 or not self._painted(props):
            return
        self._add_box([self._apply(m, cx + rx * math.cos(a / 8 * math.pi), cy + ry * math.sin(a / 8 * math.pi))
                       for a in range(16)], props)

    def _text(self, el: ET.Element, m: tuple[float, ...], props: dict[str, str]) -> None:
        content = re.sub(r"\s+", " ", "".join(el.itertext())).strip()
        if not content:
            return
        x, y = self._num(el, "x"), self._num(el, "y")
        for child in el:
            if self._tag(child) == "tspan" and el.get("x") is None:
                x, y = self._num(child, "x"), self._num(child, "y")
                break
        px, py = self._apply(m, x, y)
        size = self._length(props.get("font-size", "16")) * math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
        weight = props.get("font-weight", "400")
        bold = weight == "bold" or (weight.isdigit() and int(weight) >= 600)
        anchor = props.get("text-anchor", "start")
        px += {"middle": 0.0, "end": -2.0}.get(anchor, 2.0)
        self.texts.append(Text2D(px, py - 0.35 * size, size, bold, content))

    def _connector(self, el: ET.Element, tag: str, m: tuple[float, ...], props: dict[str, str]) -> None:
        if tag == "line":
            subpaths = [[(self._num(el, "x1"), self._num(el, "y1")), (self._num(el, "x2"), self._num(el, "y2"))]]
        elif tag in ("polyline", "polygon"):
            values = [float(v) for v in re.findall(r"-?[\d.]+(?:e-?\d+)?", el.get("points", ""))]
            subpaths = [list(zip(values[0::2], values[1::2]))]
        else:
            subpaths = self._subpaths(el.get("d", ""))
        subpaths = [[self._apply(m, x, y) for x, y in sp] for sp in subpaths if sp]
        if not subpaths:
            return
        head_start = props.get("marker-start", "none") not in ("none", "")
        head_end = props.get("marker-end", "none") not in ("none", "")
        closed = tag == "polygon" or el.get("d", "").strip().lower().endswith("z")
        filled = props.get("fill", "#000000" if tag in ("path", "polygon") else "none") not in ("none", "transparent")
        if closed and filled and not (head_start or head_end):
            pts = [p for sp in subpaths for p in sp]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if len(pts) >= 3 and max(xs) - min(xs) > 20 and max(ys) - min(ys) > 20:
                self._add_box(pts, props)
            return
        if closed:
            return
        stroked = props.get("stroke", "none") != "none" and props.get("fill", "none") in ("none", "transparent")
        dashed = props.get("stroke-dasharray", "none") not in ("none", "")
        last = len(subpaths) - 1
        for i, pts in enumerate(subpaths):
            start, end = head_start and i == 0, head_end and i == last
            if len(pts) < 2 or Geometry().length(pts) < 8 or not (start or end or stroked):
                continue
            if start and not end:
                pts = list(reversed(pts))
            self.paths.append(Path2D(pts, start or end, dashed, props.get("stroke", ""), start and end))

    def _subpaths(self, d: str) -> list[list[Point]]:
        """Vertices of every sub-path (curves are reduced to their end points)."""
        tokens = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[eE][-+]?\d+)?", d)
        counts = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7}
        subpaths: list[list[Point]] = []
        pts: list[Point] = []
        cmd, i = "", 0
        x = y = sx = sy = 0.0
        while i < len(tokens):
            token = tokens[i]
            if token.isalpha():
                cmd, i = token, i + 1
                if cmd in "Zz":
                    x, y = sx, sy
                    pts.append((x, y))
                continue
            upper = cmd.upper()
            if upper not in counts or i + counts[upper] > len(tokens):
                break
            try:
                vals = [float(v) for v in tokens[i:i + counts[upper]]]
            except ValueError:
                break
            i += counts[upper]
            relative = cmd.islower()
            if upper == "H":
                x = vals[0] + (x if relative else 0.0)
            elif upper == "V":
                y = vals[0] + (y if relative else 0.0)
            else:
                x, y = (x + vals[-2], y + vals[-1]) if relative else (vals[-2], vals[-1])
            if upper == "M":
                if pts:
                    subpaths.append(pts)
                pts = []
                sx, sy = x, y
                cmd = "l" if relative else "L"
            pts.append((x, y))
        if pts:
            subpaths.append(pts)
        return subpaths


class Inventory:
    """Turns the raw shapes of a 2D SVG into zones, nodes, notes and flows."""

    def __init__(self, reader: SvgReader) -> None:
        self.reader = reader
        self.boxes: list[Box2D] = []
        self.flows: list[Path2D] = []
        self.loose: list[Path2D] = []
        self.free: list[Text2D] = []
        self.geo = Geometry()

    def build(self) -> Inventory:
        _, _, vw, vh = self.reader.view
        boxes = self._merge([b for b in self.reader.boxes if b.w > 2 and b.h > 2 and b.area < 0.85 * vw * vh])
        boxes.sort(key=lambda b: b.area)
        for i, b in enumerate(boxes):
            for p in boxes[i + 1:]:
                if p.encloses(b):
                    b.parent = p
                    p.children.append(b)
                    break
        for t in self.reader.texts:
            t.owner = next((b for b in boxes if b.contains(t.x, t.y)), None)
            if t.owner:
                t.owner.texts.append(t)
            else:
                self.free.append(t)
        for b in boxes:
            self._classify(b)
        self.boxes = [b for b in boxes if b.kind in ("zone", "node", "note")]
        self._implicit_zones()
        self._name()
        self._connect()
        return self

    def _merge(self, boxes: list[Box2D]) -> list[Box2D]:
        """Fuse shapes that draw one node (for example a cylinder drawn as rect + path + ellipse)."""
        kept: list[Box2D] = []
        for b in sorted(boxes, key=lambda q: -q.area):
            twin = next((k for k in kept if self._iou(k, b) > 0.7), None)
            if twin is None:
                kept.append(b)
                continue
            x1, y1 = max(twin.x + twin.w, b.x + b.w), max(twin.y + twin.h, b.y + b.h)
            twin.x, twin.y = min(twin.x, b.x), min(twin.y, b.y)
            twin.w, twin.h = x1 - twin.x, y1 - twin.y
            if twin.stroke in ("none", "") and b.stroke not in ("none", ""):
                twin.stroke = b.stroke
        return kept

    def _iou(self, a: Box2D, b: Box2D) -> float:
        w = min(a.x + a.w, b.x + b.w) - max(a.x, b.x)
        h = min(a.y + a.h, b.y + b.h) - max(a.y, b.y)
        if w <= 0 or h <= 0:
            return 0.0
        inter = w * h
        return inter / (a.area + b.area - inter)

    def _classify(self, b: Box2D) -> None:
        real = [c for c in b.children if c.kind in ("zone", "node", "note")]
        if b.w <= 30 and b.h <= 30:
            b.kind = "swatch"
        elif b.parent and b.h <= 34 and b.y <= b.parent.y + 8 and b.texts and not b.children:
            b.kind = "header"
            b.parent.title = b.parent.title or b.texts[0].text
        elif real:
            b.kind = "zone"
        elif len(b.texts) >= 6 or (len(b.texts) >= 4 and max(t.size for t in b.texts) - min(t.size for t in b.texts) < 2.5):
            b.kind = "note"
        elif b.texts:
            b.kind = "node"
        ordered = sorted(b.texts, key=lambda t: (round(t.y), t.x))
        b.lines = [t.text for t in ordered]
        if b.kind == "zone" and not b.title and ordered:
            b.title = max(ordered, key=lambda t: (t.size, t.bold, -t.y)).text
        elif b.kind in ("node", "note") and ordered:
            biggest = max(t.size for t in ordered)
            first = next(i for i, t in enumerate(ordered) if t.size >= biggest - 0.5)
            last = first + 1
            while last < len(ordered) and ordered[last].size >= biggest - 0.5:
                last += 1
            b.title = " ".join(t.text for t in ordered[first:last])
            b.lines = [t.text for t in ordered[:first] + ordered[last:]]

    def _name(self) -> None:
        used: set[str] = set()
        for b in sorted(self.boxes, key=lambda q: (q.y, q.x)):
            base = re.sub(r"[^a-z0-9]+", "-", b.title.lower()).strip("-")[:32] or b.kind
            key, n = base, 2
            while key in used:
                key, n = f"{base}-{n}", n + 1
            used.add(key)
            b.key = key

    def _implicit_zones(self) -> None:
        """An upper-case heading directly above a row of ungrouped boxes names a zone without a frame."""
        title, subtitle = self.title()
        for t in list(self.free):
            letters = re.sub(r"[^A-Za-z]", "", t.text)
            if len(letters) < 4 or not letters.isupper() or t.text in (title, subtitle):
                continue
            row = [b for b in self.boxes if b.kind == "node" and (b.parent is None or b.parent.kind != "zone")
                   and 0 < b.y - t.y < 70 and b.x >= t.x - 40]
            if not row:
                continue
            top = min(b.y for b in row)
            row = [b for b in row if b.y - top < 12]
            pad = 16.0
            x0, x1 = min(b.x for b in row) - pad, max(b.x + b.w for b in row) + pad
            y0, y1 = t.y - t.size, max(b.y + b.h for b in row) + pad
            zone = Box2D(x0, y0, x1 - x0, y1 - y0, "none", "#9AA5B1", kind="zone", title=t.text)
            for b in row:
                b.parent = zone
                zone.children.append(b)
            self.boxes.append(zone)
            self.free.remove(t)

    def _connect(self) -> None:
        """Resolve arrows to node pairs, following bus (trunk) lines that join several nodes."""
        targets = [b for b in self.boxes if b.kind in ("node", "note")]
        candidates = [t for t in self.reader.texts if t.size <= 13.5 and (t.owner is None or t.owner.kind == "zone")]
        lines = [p for p in self.reader.paths if not p.arrow]
        group = list(range(len(lines)))

        def find(i: int) -> int:
            while group[i] != i:
                group[i] = group[group[i]]
                i = group[i]
            return i

        for i, a in enumerate(lines):
            for j in range(i + 1, len(lines)):
                if self._touches(a, lines[j]):
                    group[find(i)] = find(j)
        members: dict[int, list[Box2D]] = {}
        for i, line in enumerate(lines):
            for end in (line.points[0], line.points[-1]):
                b = self._attach(end, targets, 14.0)
                if b is not None and b not in members.setdefault(find(i), []):
                    members[find(i)].append(b)
        found: list[Path2D] = []
        used_lines: set[int] = set()
        for path in (p for p in self.reader.paths if p.arrow):
            sources = self._resolve(path.points[0], targets, lines, find, members, path.points[-1], used_lines)
            sinks = self._resolve(path.points[-1], targets, lines, find, members, path.points[0], used_lines)
            label = self._label(path, candidates)
            for src in sources:
                for dst in sinks:
                    if src is not dst:
                        found.append(Path2D(path.points, True, path.dashed, path.stroke, path.both, src, dst, label))
            if not sources or not sinks:
                self.loose.append(path)
        for i, line in enumerate(lines):
            nodes = members.get(find(i), [])
            if find(i) in used_lines or len(nodes) != 2:
                continue
            used_lines.add(find(i))
            found.append(Path2D(line.points, False, line.dashed, line.stroke, False, nodes[0], nodes[1], ""))
        self.flows = self._dedupe(found)
        used = {f.label for f in self.flows}
        for b in self.boxes:
            if b.kind == "zone":
                b.lines = [line for line in b.lines if line != b.title and line not in used]

    def _resolve(self, point: Point, targets: list[Box2D], lines: list[Path2D], find: Any,
                 members: dict[int, list[Box2D]], other: Point, used: set[int]) -> list[Box2D]:
        direct = self._attach(point, targets, 14.0)
        if direct is not None:
            return [direct]
        for i, line in enumerate(lines):
            seg = self._segment_at(point, line)
            if seg is None:
                continue
            root = find(i)
            used.add(root)
            nodes = members.get(root, [])
            horizontal = abs(seg[1][0] - seg[0][0]) >= abs(seg[1][1] - seg[0][1])
            axis = 1 if horizontal else 0
            far = other[axis] - point[axis]
            opposite = [b for b in nodes if (b.y + b.h / 2 if axis else b.x + b.w / 2) - point[axis] < 0 < far
                        or (b.y + b.h / 2 if axis else b.x + b.w / 2) - point[axis] > 0 > far]
            return opposite or nodes
        zones = [b for b in self.boxes if b.kind == "zone" and b.contains(point[0], point[1], 14.0)]
        if zones:
            inside = self._descendants(min(zones, key=lambda b: b.area))
            if inside:
                return [min(inside, key=lambda b: self._gap(b, point))]
        loose = self._attach(point, targets, 60.0)
        return [loose] if loose is not None else []

    def _descendants(self, zone: Box2D) -> list[Box2D]:
        found: list[Box2D] = []
        for child in zone.children:
            if child.kind == "node":
                found.append(child)
            elif child.kind == "zone":
                found += self._descendants(child)
        return found

    def _segment_at(self, point: Point, line: Path2D) -> tuple[Point, Point] | None:
        for k in range(len(line.points) - 1):
            a, b = line.points[k], line.points[k + 1]
            if self.geo.distance(point, a, b) <= 4.0:
                return a, b
        return None

    def _touches(self, a: Path2D, b: Path2D) -> bool:
        return any(self._segment_at(p, b) is not None for p in (a.points[0], a.points[-1])) or \
            any(self._segment_at(p, a) is not None for p in (b.points[0], b.points[-1]))

    def _label(self, path: Path2D, candidates: list[Text2D]) -> str:
        near = [(min(self.geo.distance((t.x, t.y), path.points[k], path.points[k + 1])
                     for k in range(len(path.points) - 1)), t) for t in candidates]
        near = [item for item in near if item[0] <= 26]
        return min(near, key=lambda item: item[0])[1].text if near else ""

    def _dedupe(self, flows: list[Path2D]) -> list[Path2D]:
        """Drop repeats and fold A->B plus B->A into one two-way flow."""
        kept: list[Path2D] = []
        for f in flows:
            same = next((k for k in kept if k.source is f.source and k.target is f.target), None)
            if same is not None:
                same.label = same.label or f.label
                continue
            back = next((k for k in kept if k.source is f.target and k.target is f.source), None)
            if back is not None and f.arrow and back.arrow:
                back.both = True
                back.label = back.label or f.label
                continue
            kept.append(f)
        return kept

    def _attach(self, point: Point, targets: list[Box2D], reach: float) -> Box2D | None:
        hits = [b for b in targets if b.contains(point[0], point[1], min(reach, 14.0))]
        if hits:
            return min(hits, key=lambda b: b.area)
        scored = [(self._gap(b, point), b) for b in targets]
        scored = [item for item in scored if item[0] <= reach]
        return min(scored, key=lambda item: item[0])[1] if scored else None

    def _gap(self, b: Box2D, p: Point) -> float:
        dx = max(b.x - p[0], 0.0, p[0] - (b.x + b.w))
        dy = max(b.y - p[1], 0.0, p[1] - (b.y + b.h))
        return math.hypot(dx, dy)

    def origin(self) -> Point:
        zones = [b for b in self.boxes if b.parent is None] or self.boxes
        return min(b.x for b in zones), min(b.y for b in zones)

    def title(self) -> tuple[str, str]:
        texts = sorted(self.free, key=lambda t: (-t.size, t.y))
        if not texts:
            return "", ""
        main = texts[0]
        rest = [t for t in self.free if t is not main and t.y > main.y and t.y - main.y < 60]
        return main.text, (min(rest, key=lambda t: t.y).text if rest else "")

    def report(self, unit: float) -> str:
        ox, oy = self.origin()
        title, subtitle = self.title()

        def world(b: Box2D) -> str:
            return (f"world x {(b.x - ox) / unit:.1f}-{(b.x + b.w - ox) / unit:.1f}, "
                    f"y {(b.y - oy) / unit:.1f}-{(b.y + b.h - oy) / unit:.1f}")

        lines = [f"# Inventory of {self.reader.view[2]:.0f} x {self.reader.view[3]:.0f} diagram", ""]
        if title:
            lines.append(f"- title: {title}")
        if subtitle:
            lines.append(f"- subtitle: {subtitle}")
        lines += ["", f"## Zones, nodes and notes (world units = 2D px / {unit:g})", ""]

        def walk(b: Box2D, depth: int) -> None:
            pad = "  " * depth
            colour = b.stroke if b.kind == "zone" else b.fill
            extra = f" - {' / '.join(b.lines)}" if b.kind in ("node", "zone") and b.lines else ""
            if b.kind == "note":
                extra = f" ({len(b.lines) + 1} lines): {' '.join(b.lines)[:160]}"
            lines.append(f"{pad}- {b.kind} `{b.key}` **{b.title}**{extra} [{world(b)}; colour {colour}]")
            for c in sorted((c for c in b.children if c.kind in ("zone", "node", "note")), key=lambda q: (q.y, q.x)):
                walk(c, depth + 1)

        for b in sorted((b for b in self.boxes if b.parent is None or b.parent.kind not in ("zone", "node", "note")),
                        key=lambda q: (q.x, q.y)):
            walk(b, 0)
        lines += ["", "## Flows (arrows, in document order)", ""]
        for n, f in enumerate(self.flows, start=1):
            assert f.source and f.target
            kind = ("dashed " if f.dashed else "") + ("arrow" if f.arrow else "line")
            label = f' - label "{f.label}"' if f.label else ""
            link = "<->" if f.both else "->"
            lines.append(f"{n}. `{f.source.key}` {link} `{f.target.key}` ({kind}, colour {f.stroke}){label}")
        if self.loose:
            lines += ["", f"_{len(self.loose)} arrow(s) not attached to two nodes (legend samples?) were skipped._"]
        others = [t.text for t in self.free if t.text not in (title, subtitle)]
        if others:
            lines += ["", "## Other free text", ""] + [f"- {t}" for t in others]
        lines += ["", f"_Totals: {sum(b.kind == 'zone' for b in self.boxes)} zones, "
                      f"{sum(b.kind == 'node' for b in self.boxes)} nodes, {sum(b.kind == 'note' for b in self.boxes)} notes, "
                      f"{len(self.flows)} flows._"]
        return "\n".join(lines) + "\n"

    def as_json(self, unit: float) -> dict[str, Any]:
        ox, oy = self.origin()
        title, subtitle = self.title()
        return {
            "title": title,
            "subtitle": subtitle,
            "boxes": [{"key": b.key, "kind": b.kind, "title": b.title, "lines": b.lines,
                       "parent": b.parent.key if b.parent and b.parent.kind in ("zone", "node", "note") else None,
                       "x": [round((b.x - ox) / unit, 2), round((b.x + b.w - ox) / unit, 2)],
                       "y": [round((b.y - oy) / unit, 2), round((b.y + b.h - oy) / unit, 2)],
                       "fill": b.fill, "stroke": b.stroke} for b in self.boxes],
            "flows": [{"from": f.source.key if f.source else None, "to": f.target.key if f.target else None,
                       "both": f.both, "dashed": f.dashed, "colour": f.stroke, "label": f.label} for f in self.flows],
            "freeText": [t.text for t in self.free],
        }


class DraftWriter:
    """Builds a first-pass scene from an inventory. Expect to refine layout, labels and steps by hand."""

    def __init__(self, inventory: Inventory, unit: float) -> None:
        self.inv = inventory
        self.unit = unit
        self.palette = Palette()
        self.icon_rules = [
            (r"whats ?app", "whatsapp"), (r"\bweb\b|portal|site|browser", "web"), (r"mobile|\bapp\b|ios|android", "mobile"),
            (r"chat|messag", "chat"), (r"voice|ivr|call|phone", "voice"), (r"e-?mail", "email"),
            (r"\busers?\b|customers?\b|actor|person|people|client", "users"),
            (r"gateway|load ?balancer|ingress|proxy|firewall|waf", "gateway"), (r"\bapi\b|endpoint|\brest\b|grpc", "api"),
            (r"\bmcp\b|model context protocol", "mcp"), (r"model|llm|gpt|\bai\b|inference|foundation", "sparkle"),
            (r"orchestrat|router|routing|workflow", "router"), (r"agent|bot\b", "agent"),
            (r"evaluat|quality|test", "evaluation"),
            (r"monitor|observ|telemetry|trac|log|metric", "monitoring"), (r"tool|plugin|skill", "tools"),
            (r"catalog|product|price", "catalog"), (r"crm|profile|account", "customer"),
            (r"queue|bus|event|stream|kafka|topic|broker", "queue"), (r"function|lambda|serverless", "function"),
            (r"search|index", "search"), (r"document|file|blob|object stor", "document"),
            (r"secur|auth|identity|key ?vault|secret|iam", "lock"), (r"cloud|internet|cdn|saas|external", "cloud"),
            (r"region|global|dns", "globe"), (r"server|host|\bvm\b|node|cluster|container|pod|kubernetes|k8s", "server"),
            (r"data|db\b|sql|store|storage|cache|lake|warehouse", "database"),
        ]
        self.stores = re.compile(r"data|\bdb\b|database|\bsql\b|store|storage|cache|lake|warehouse|catalog|repository", re.I)
        self.actors = re.compile(r"^(end[- ]?)?(users?|customers?|actors?|persons?|people|clients?|admins?|operators?)$", re.I)

    def scene(self) -> dict[str, Any]:
        ox, oy = self.inv.origin()
        title, subtitle = self.inv.title()
        plates: list[dict[str, Any]] = []
        objects: list[dict[str, Any]] = []
        labels: list[dict[str, Any]] = []
        notes: list[str] = []
        nodes = [b for b in self.inv.boxes if b.kind == "node"]
        middle = (min(b.x for b in nodes) + max(b.x + b.w for b in nodes)) / 2 if nodes else 0.0
        for b in sorted(self.inv.boxes, key=lambda q: (q.y, q.x)):
            x = [round((b.x - ox) / self.unit, 2), round((b.x + b.w - ox) / self.unit, 2)]
            y = [round((b.y - oy) / self.unit, 2), round((b.y + b.h - oy) / self.unit, 2)]
            z = round(0.22 * self._depth(b), 2)
            if b.kind == "zone":
                plate: dict[str, Any] = {"id": b.key, "x": x, "y": y, "hue": self.palette.nearest(b.stroke),
                                         "label": b.title.upper()}
                if z:
                    plate.update({"z": z, "thickness": 0.22})
                plates.append(plate)
            elif b.kind == "note":
                notes.append(f"{b.title}: {' '.join(b.lines)}")
            else:
                objects.append(self._object(b, x, y, z))
                if b.lines:
                    right = b.x + b.w / 2 > middle
                    labels.append({"target": b.key, "title": b.title, "lines": b.lines[:3], "dx": 40 if right else -40,
                                   "dy": -50, "align": "start" if right else "end"})
        flows: list[dict[str, Any]] = []
        steps: list[dict[str, Any]] = []
        keys = {o["id"] for o in objects}
        for n, f in enumerate(self.inv.flows, start=1):
            if not f.source or not f.target or f.source.key not in keys or f.target.key not in keys:
                continue
            style = self._style(f)
            flow: dict[str, Any] = {"from": f.source.key, "to": f.target.key, "style": style, "badge": n}
            if f.both:
                flow["both"] = True
            if not f.arrow:
                flow["head"] = False
            flows.append(flow)
            steps.append({"style": style, "text": f.label or f"{f.source.title} to {f.target.title}"})
        return {
            "_todo": ["Draft generated from a 2D SVG: refine hues, heights, icons, flow styles, badges, labels and steps.",
                      "Render with `generate_3d.py render` and fix every reported issue."],
            "_notes2d": notes,
            "canvas": {"width": 1600, "scale": "auto", "origin": "auto"},
            "title": title,
            "subtitle": subtitle,
            "plates": plates,
            "objects": objects,
            "flows": flows,
            "labels": labels,
            "steps": steps,
        }

    def _style(self, f: Path2D) -> str:
        """Map an arrow's colour and dash pattern to the nearest built-in flow style."""
        hue = self.palette.nearest(f.stroke) if f.stroke.startswith("#") else "neutral"
        if hue in ("lavender", "violet"):
            return "model"
        if hue in ("green", "mint", "teal"):
            return "read" if f.dashed else "tool"
        if hue == "amber":
            return "telemetry" if f.dashed else "event"
        if hue == "rose":
            return "handoff"
        if hue in ("blue", "sky"):
            return "request"
        return "secondary" if f.dashed else "request"

    def _depth(self, b: Box2D) -> int:
        depth, p = 0, b.parent
        while p is not None:
            if p.kind == "zone":
                depth += 1
            p = p.parent
        return max(depth - (0 if b.kind == "zone" else 1), 0)

    def _object(self, b: Box2D, x: list[float], y: list[float], z: float) -> dict[str, Any]:
        text = f"{b.title} {' '.join(b.lines)}".lower()
        icon = next((name for pattern, name in self.icon_rules if re.search(pattern, text)), "")
        base: dict[str, Any] = {"id": b.key}
        centre = [round((x[0] + x[1]) / 2, 2), round((y[0] + y[1]) / 2, 2)]
        if self.actors.match(b.title.strip()):
            base.update({"type": "icon", "at": centre, "icon": "users"})
            icon = ""
        elif self.stores.search(b.title):
            r = round(0.42 * min(x[1] - x[0], y[1] - y[0]), 2)
            base.update({"type": "cylinder", "at": centre, "r": r, "h": 1.2})
        else:
            base.update({"type": "cube", "x": x, "y": y, "h": 1.2, "face": [b.title]})
            hue = self.palette.nearest(b.stroke if b.stroke not in ("none", "") else b.fill)
            if hue != "neutral":
                base["hue"] = hue
        if z:
            base["z"] = z
        if icon:
            base["icon"] = icon
        return base


# ===================================================================== preview, icon sheet, CLI


class Previewer:
    """Rasterises an SVG with cairosvg (optional dependency)."""

    def run(self, source: Path, output: Path, width: int, crop: str) -> int:
        try:
            cairosvg = importlib.import_module("cairosvg")
        except ImportError:
            print("preview needs the 'cairosvg' package, e.g. `uv run --with cairosvg python generate_3d.py preview ...` "
                  "or `pip install cairosvg`", file=sys.stderr)
            return 2
        svg = "\n".join(line for line in source.read_text(encoding="utf-8").splitlines() if HALO_MARKER not in line)
        if crop:
            x, y, w, h = (float(v) for v in crop.split(","))
            svg = re.sub(r"<svg\b[^>]*>", lambda m: self._crop(m.group(0), x, y, w, h), svg, count=1)
        getattr(cairosvg, "svg2png")(bytestring=svg.encode("utf-8"), write_to=str(output), output_width=width)
        print(f"wrote {output}")
        return 0

    def _crop(self, tag: str, x: float, y: float, w: float, h: float) -> str:
        tag = re.sub(r'\s(viewBox|width|height)="[^"]*"', "", tag)
        return tag[:-1] + f' viewBox="{x:g} {y:g} {w:g} {h:g}" width="{w:g}" height="{h:g}">'


class IconSheet:
    """Writes a catalogue of the built-in icons."""

    def write(self, output: Path) -> None:
        library = IconLibrary()
        names = library.names()
        columns, cell = 8, 130
        rows = math.ceil(len(names) / columns)
        parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{columns * cell}" height="{rows * cell}" '
                 f'viewBox="0 0 {columns * cell} {rows * cell}"><rect width="100%" height="100%" fill="#FFFFFF"/>']
        for i, name in enumerate(names):
            x, y = (i % columns) * cell, (i // columns) * cell
            parts.append(library.render(name, x + cell / 2 - 24, y + 22, 48))
            parts.append(f'<text x="{x + cell / 2:.0f}" y="{y + 100}" text-anchor="middle" '
                         f'font-family="Arial, sans-serif" font-size="14" fill="#2F3947">{name}</text>')
        parts.append("</svg>\n")
        output.write_text("".join(parts), encoding="utf-8")
        print(f"wrote {output} ({len(names)} icons)")


class Workspace:
    """Folder convention: 2D inputs in <root>/source, generated scene + 3D SVG in <root>/destination."""

    def __init__(self, root: Path | None) -> None:
        self.explicit = root

    def root_for(self, hint: Path | None = None) -> Path:
        if self.explicit is not None:
            return self.explicit
        if hint is not None:
            parent = hint.resolve().parent
            if parent.name in (SOURCE_DIR, DESTINATION_DIR):
                return parent.parent
        return Path.cwd()

    def source(self, hint: Path | None = None) -> Path:
        return self.root_for(hint) / SOURCE_DIR

    def destination(self, hint: Path | None = None) -> Path:
        return self.root_for(hint) / DESTINATION_DIR

    def base(self, path: Path) -> str:
        name = path.name
        for suffix in (".scene.json", ".json", ".svg"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        for tail in ("-2d", "_2d", ".2d", "-3d", "_3d", ".3d"):
            if name.endswith(tail):
                return name[: -len(tail)]
        return name

    def scene_for(self, svg: Path) -> Path:
        return self.destination(svg) / f"{self.base(svg)}.scene.json"

    def output_for(self, scene: Path) -> Path:
        return scene.parent / f"{self.base(scene)}-3d.svg"

    def inputs(self, given: list[Path]) -> list[Path]:
        if given:
            return given
        folder = self.source()
        if not folder.is_dir():
            raise SpecError(f"no input given and {folder} does not exist; create it and put 2D SVGs in it")
        found = sorted(folder.glob("*.svg"))
        if not found:
            raise SpecError(f"no .svg files in {folder}")
        return found


class Cli:
    """Command-line entry point."""

    def run(self, argv: list[str]) -> int:
        parser = argparse.ArgumentParser(prog="generate_3d.py", description=(__doc__ or "").split("\n\n")[0])
        sub = parser.add_subparsers(dest="command", required=True)
        root_help = "folder holding source/ and destination/ (default: inferred from the path, else the current folder)"
        conv = sub.add_parser("convert", help="source/ 2D SVG -> destination/ scene JSON (drafted if missing) + 3D SVG")
        conv.add_argument("svg", type=Path, nargs="*", help="2D SVGs to convert (default: every SVG in source/)")
        conv.add_argument("--root", type=Path, help=root_help)
        conv.add_argument("--redraft", action="store_true", help="overwrite an existing scene with a fresh draft")
        conv.add_argument("--unit", type=float, default=60.0, help="2D pixels per world unit for drafts (default 60)")
        conv.add_argument("--strict", action="store_true", help="exit with status 1 when layout issues remain")
        inv = sub.add_parser("inventory", help="list the content of a 2D SVG")
        inv.add_argument("svg", type=Path)
        inv.add_argument("--unit", type=float, default=60.0, help="2D pixels per world unit (default 60)")
        inv.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
        draft = sub.add_parser("draft", help="write a first-pass scene JSON (default destination/<name>.scene.json)")
        draft.add_argument("svg", type=Path)
        draft.add_argument("-o", "--output", type=Path)
        draft.add_argument("--root", type=Path, help=root_help)
        draft.add_argument("--force", action="store_true", help="overwrite an existing scene file")
        draft.add_argument("--unit", type=float, default=60.0, help="2D pixels per world unit (default 60)")
        render = sub.add_parser("render", help="render a scene JSON to <name>-3d.svg next to it")
        render.add_argument("scene", type=Path)
        render.add_argument("-o", "--output", type=Path)
        render.add_argument("--strict", action="store_true", help="exit with status 1 when layout issues remain")
        render.add_argument("--debug", action="store_true", help="overlay object ids, plate corners and axes")
        preview = sub.add_parser("preview", help="rasterise an SVG to PNG (needs cairosvg)")
        preview.add_argument("svg", type=Path)
        preview.add_argument("-o", "--output", type=Path)
        preview.add_argument("--width", type=int, default=1600, help="output width in px (default 1600)")
        preview.add_argument("--crop", default="", help="zoom into x,y,w,h (SVG units)")
        icons = sub.add_parser("icons", help="write a catalogue of the built-in icons")
        icons.add_argument("-o", "--output", type=Path, default=Path("icons.svg"))
        args = parser.parse_args(argv)
        try:
            return self._dispatch(args)
        except (SpecError, OSError, ET.ParseError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1

    def _dispatch(self, args: argparse.Namespace) -> int:
        if args.command == "convert":
            return self._convert(args)
        if args.command == "inventory":
            inventory = self._inventory(args.svg)
            print(json.dumps(inventory.as_json(args.unit), indent=2) if args.json else inventory.report(args.unit))
            return 0
        if args.command == "draft":
            output = args.output or Workspace(args.root).scene_for(args.svg)
            if output.exists() and not args.force:
                raise SpecError(f"{output} already exists; it may hold manual refinements (use --force to overwrite)")
            self._draft(args.svg, output, args.unit)
            print(f"wrote {output}; refine it, then run `render {output}`")
            return 0
        if args.command == "render":
            return self._render(args.scene, args.output or Workspace(None).output_for(args.scene), args.debug, args.strict)
        if args.command == "preview":
            return Previewer().run(args.svg, args.output or args.svg.with_suffix(".png"), args.width, args.crop)
        IconSheet().write(args.output)
        return 0

    def _inventory(self, svg: Path) -> Inventory:
        reader = SvgReader()
        reader.read(svg)
        return Inventory(reader).build()

    def _draft(self, svg: Path, output: Path, unit: float) -> None:
        scene = DraftWriter(self._inventory(svg), unit).scene()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(scene, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def _render(self, scene_path: Path, output: Path, debug: bool, strict: bool) -> int:
        renderer = Renderer(SceneLoader().load(scene_path), debug=debug)
        svg = renderer.render()
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(svg, encoding="utf-8")
        size = re.search(r'width="(\d+)" height="(\d+)"', svg)
        print(f"wrote {output} ({size.group(1)} x {size.group(2)} px)" if size else f"wrote {output}")
        print(f"scale {renderer.proj.scale:.1f} px/unit, origin ({renderer.proj.ox:.0f}, {renderer.proj.oy:.0f})")
        if renderer.issues:
            print(f"layout check: {len(renderer.issues)} issue(s)")
            for issue in renderer.issues:
                print(f"  - {issue}")
            return 1 if strict else 0
        print("layout check: no issues")
        return 0

    def _convert(self, args: argparse.Namespace) -> int:
        workspace = Workspace(args.root)
        status = 0
        for svg in workspace.inputs(list(args.svg)):
            scene = workspace.scene_for(svg)
            print(f"== {svg}")
            if args.redraft or not scene.exists():
                self._draft(svg, scene, args.unit)
                print(f"drafted {scene} (first pass: refine it, then run convert again)")
            else:
                print(f"using existing {scene}")
            status = max(status, self._render(scene, workspace.output_for(scene), False, args.strict))
        return status


if __name__ == "__main__":
    sys.exit(Cli().run(sys.argv[1:]))
