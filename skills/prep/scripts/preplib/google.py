"""Copies in Google Docs, Sheets and Slides that look like the page: the same fonts (or Google's nearest), sizes, colors,
spacing, tables, column widths and slide layouts, built from the page's look (look.py).

prep holds no passwords, so Claude carries everything there and back, and everything it carries it types into the
call. So the files stay small: the Doc goes as HTML with one class per distinct style, the way Google's own export
writes it, and the rest goes as the exact requests the Docs, Sheets and Slides APIs take. Google's HTML import doesn't
keep everything, so after it Claude reads the Doc back and `docs_match` lists the requests that set what came out
different, until nothing is left. Sheets and Slides are built with requests from the start (`sheet_match`,
`deck_match`), shaped by a read of the file as it is (its sheet id and size, its page size and slides).
"""

from __future__ import annotations

import difflib
import html as htmllib
import json
import re
import secrets
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import look as lookmod
from .store import PrepError

PX = 0.75  # points in a CSS pixel
EMU = 12700  # EMU in a point
IMAGE_MAX, IMAGES_MAX = 24_000, 72_000  # bytes of images one copy carries in its call; bigger ones are listed instead
INSET_X, INSET_Y = 91440, 45720  # the space Slides keeps inside a text box, which its API can't change
NAMED = {"h1": "HEADING_1", "h2": "HEADING_2", "h3": "HEADING_3", "h4": "HEADING_4", "h5": "HEADING_5", "h6": "HEADING_6"}
ALIGN = {"left": "START", "center": "CENTER", "right": "END", "justify": "JUSTIFIED"}
CSS_ALIGN = {"START": "left", "CENTER": "center", "END": "right", "JUSTIFIED": "justify"}
DASH = {"dotted": "DOT", "dashed": "DASH"}
BASE = {"super": "SUPERSCRIPT", "sub": "SUBSCRIPT"}
BULLETS = {"decimal": "NUMBERED_DECIMAL_ALPHA_ROMAN", "decimal-leading-zero": "NUMBERED_ZERODECIMAL_ALPHA_ROMAN",
           "upper-alpha": "NUMBERED_UPPERALPHA_ALPHA_ROMAN", "upper-latin": "NUMBERED_UPPERALPHA_ALPHA_ROMAN",
           "upper-roman": "NUMBERED_UPPERROMAN_UPPERALPHA_DECIMAL", "lower-alpha": "NUMBERED_DECIMAL_ALPHA_ROMAN",
           "lower-latin": "NUMBERED_DECIMAL_ALPHA_ROMAN", "lower-roman": "NUMBERED_DECIMAL_ALPHA_ROMAN"}
A4 = (595.3, 841.9)


def length(v) -> Optional[float]:
    """A CSS length (mm, cm, in, pt, px) in points."""
    m = re.fullmatch(r"([\d.]+)(mm|cm|in|pt|px)?", str(v or "").strip())
    return float(m.group(1)) * {"mm": 72 / 25.4, "cm": 72 / 2.54, "in": 72, "pt": 1, "px": PX, None: PX}[m.group(2)] if m else None


def half(v: float) -> float:
    return round((v or 0) * 2) / 2


def rgb(h: str) -> dict:
    h = h.lstrip("#")
    return {k: round(int(h[i:i + 2], 16) / 255, 4) for k, i in (("red", 0), ("green", 2), ("blue", 4))}


def _hex(c: Optional[dict]) -> Optional[str]:
    """A color from Google's JSON (an OptionalColor, Color or RgbColor) as #rrggbb; None when there's none."""
    if not isinstance(c, dict):
        return None
    for k in ("color", "opaqueColor"):
        if k in c:
            return _hex(c[k]) if c[k] else None
    c = c.get("rgbColor", c)
    return "#" + "".join(f"{round(float(c.get(k, 0)) * 255):02x}" for k in ("red", "green", "blue"))


def _near(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return (a or None) == (b or None)
    return sum(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) for i in (1, 3, 5)) <= 6


def _mag(d, default=0.0) -> float:
    return float((d or {}).get("magnitude", default) or 0) if isinstance(d, dict) else default


def esc(s: str) -> str:
    return htmllib.escape(s, quote=True)


def u16(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2


class Fonts:
    """Picks Google's font for each CSS font stack and remembers what stood in for what, to say once."""

    def __init__(self, look: dict):
        self.have, self.google, self.swaps = look.get("have") or [], look.get("google") or [], {}

    def __call__(self, stack: str) -> str:
        fam, was = lookmod.font(stack, self.have, self.google)
        if was and was.lower() != fam.lower():
            self.swaps.setdefault(was, fam)
        return fam

    def said(self) -> List[dict]:
        return [{"from": k, "to": v} for k, v in self.swaps.items()]


class Images:
    """Which images travel with the copy: ones on the web go as their address, small ones inside it, the rest are
    listed for the person to put in by hand. Decided once per image, so the HTML and the check agree."""

    def __init__(self, data: bool = True):
        self.data, self.used, self.sent, self.missing, self.seen = data, 0, 0, [], {}

    def __call__(self, m: dict) -> Optional[str]:
        key = id(m)
        if key not in self.seen:
            self.seen[key] = self._decide(m)
        return self.seen[key]

    def _decide(self, m: dict) -> Optional[str]:
        src, data, n = m.get("img") or m.get("src") or "", m.get("data"), int(m.get("bytes") or 0)
        if re.match(r"https?://", src):
            self.sent += 1
            return src
        if self.data and data and n <= IMAGE_MAX and self.used + n <= IMAGES_MAX:
            self.used += n
            self.sent += 1
            return data
        why = (f"too big to send ({max(1, round(n / 1000))} KB)" if data and n > IMAGE_MAX else "too many images to send" if data and self.data
               else "Google can only fetch an image from a public address" if not self.data else "couldn't be read")
        self.missing.append({"name": name_of(m), "why": why, "w": m.get("w"), "h": m.get("h")})
        return None

    def note(self) -> dict:
        return {"sent": self.sent, "missing": self.missing}


def name_of(m: dict) -> str:
    src = m.get("img") or m.get("src") or ""
    if src and not src.startswith("data:"):
        return Path(re.sub(r"[?#].*$", "", src)).name or src[:60]
    return m.get("alt") or m.get("kind") or "image"


def placeholder(m: dict) -> str:
    return f"[image: {name_of(m)}]"


# ---------------------------------------------------------------- what a paragraph and its text look like there
def tstyle(st: dict, fonts: Fonts, scale: float = PX) -> dict:
    """A run's look, as the Google copy states it. `scale`: points per CSS pixel."""
    return {"font": fonts(st["f"]), "weight": min(900, max(100, int(st.get("w") or 400))), "size": half(st["s"] * scale),
            "italic": bool(st.get("i")), "underline": bool(st.get("u")), "strike": bool(st.get("k")), "smallcaps": bool(st.get("sc")),
            "color": st.get("c") or "#000000", "bg": st.get("h"), "base": BASE.get(st.get("v"), "NONE"), "link": st.get("a")}


def gray(t: dict) -> dict:
    return dict(t, italic=True, color="#80868b", underline=False, link=None, bg=None, weight=400)


def pstyle(b: dict, fonts: Fonts, last: bool = False, scale: float = PX) -> dict:
    """A paragraph's look, as Docs states it: its named style, alignment, line spacing, space above and below, indents,
    shading and borders. The space above is the gap the page leaves above it; the space below only closes a cell."""
    ps = b["ps"]
    fam = fonts(ps.get("ff") or "")
    lh = ps.get("lh") or 0
    start = half(max(0, ps.get("il") or 0) * scale)
    first = start - 13.5 if b.get("li") else half(max(0, (ps.get("il") or 0) + (ps.get("ti") or 0)) * scale)
    d = {"named": NAMED.get(b.get("tag"), "NORMAL_TEXT"), "align": ALIGN.get(ps.get("al"), "START"),
         "line": max(50, min(500, round(lh / lookmod.natural(fam) * 100))) if lh else 100,
         "above": half((b.get("gap") or 0) * scale), "below": half(max((b.get("after") or 0) if last else 0, b.get("under") or 0) * scale),
         "start": start, "end": half(max(0, ps.get("ir") or 0) * scale), "first": max(0.0, first), "shade": ps.get("bg")}
    for k, e in (ps.get("b") or {}).items():
        d["b" + k] = (half(e["w"] * scale), e["c"], DASH.get(e.get("s"), "SOLID"), half((e.get("p") or 0) * scale))
    return d


def _chars(b: dict, fonts: Fonts, images: Images, scale: float = PX) -> Tuple[str, list]:
    """A paragraph's text as the copy has it, with each character's look (None for a line break or an image)."""
    text, looks, base = [], [], None
    for r in b["runs"]:
        if "x" in r:
            t = tstyle(r["st"], fonts, scale)
            base = base or t
            text.append(r["x"])
            looks += [t] * len(r["x"])
        elif r.get("br"):
            text.append("\u000b")
            looks.append(None)
        elif images(r):
            text.append("￼")
            looks.append(None)
        else:
            p = placeholder(r)
            t = gray(base or tstyle({"f": b["ps"].get("ff", ""), "s": b["ps"].get("fs", 16)}, fonts, scale))
            text.append(p)
            looks += [t] * len(p)
    return "".join(text), looks


# ---------------------------------------------------------------- tables, boxes and columns as one grid
def space_tables(blocks: list) -> list:
    """Docs gives a table no space above it: the space the page leaves goes below the paragraph before it instead."""
    for i, b in enumerate(blocks):
        if b["t"] in ("table", "box", "cols"):
            if i and blocks[i - 1]["t"] == "p" and b.get("gap"):
                blocks[i - 1]["under"] = b["gap"]
            for c in (b.get("cells") or []) + [c for r in b.get("rows") or [] for c in r["cells"]]:
                space_tables(c.get("flow") or [])
            space_tables(b.get("flow") or [])
    return blocks


def grid(b: dict) -> dict:
    """A table, a box (one cell) or blocks side by side (one row), as a grid: column widths (px) and rows of cells, each
    cell placed at its column. Borders shared by two cells are made the same on both, the way the page draws them."""
    if b["t"] == "box":
        rows = [{"h": None, "cells": [dict(b, cs=1, rs=1)]}]
        widths = [b["w"]]
    elif b["t"] == "cols":
        rows = [{"h": None, "cells": [], "frame": b.get("frame")}]
        widths = _columns(b, rows[0]["cells"])
    else:
        rows = [{"h": r.get("h"), "cells": r["cells"], "head": r.get("head")} for r in b["rows"]]
        widths = None
    taken, placed = {}, []
    for ri, r in enumerate(rows):
        col, out = 0, []
        for c in r["cells"]:
            while (ri, col) in taken:
                col += 1
            out.append((col, c))
            for dr in range(c.get("rs", 1)):
                for dc in range(c.get("cs", 1)):
                    taken[(ri + dr, col + dc)] = c
            col += c.get("cs", 1)
        placed.append(out)
    ncols = max([k[1] + 1 for k in taken] or [1])
    if widths is None:
        widths = b.get("cols") if b.get("cols") and len(b["cols"]) == ncols else [b["w"] / ncols] * ncols
    # one border between two cells: the stronger of the two, on both
    sides = {}
    for ri, out in enumerate(placed):
        for col, c in out:
            e = c.get("b") or {}
            sides[id(c)] = {k: e.get(k) for k in "trbl"}
    strong = lambda a, b: a if (a and (not b or a["w"] >= b["w"])) else b  # noqa: E731
    for (ri, col), c in taken.items():
        if (ri, col + 1) in taken and taken[(ri, col + 1)] is not c:
            n = taken[(ri, col + 1)]
            s = strong(sides[id(c)]["r"], sides[id(n)]["l"])
            sides[id(c)]["r"] = sides[id(n)]["l"] = s
        if (ri + 1, col) in taken and taken[(ri + 1, col)] is not c:
            n = taken[(ri + 1, col)]
            s = strong(sides[id(c)]["b"], sides[id(n)]["t"])
            sides[id(c)]["b"] = sides[id(n)]["t"] = s
    return {"widths": widths, "rows": rows, "placed": placed, "ncols": ncols, "sides": sides, "il": b.get("il") or 0}


def _columns(b: dict, cells: list) -> list:
    """Blocks side by side as one row of cells, and their widths. The room between them goes into a cell's padding,
    or into an empty cell of its own when a neighbor has a look of its own (cards keep their gaps). A row with a
    look of its own (its frame) spans its whole width, in its color, with its border round the outside."""
    fr = b.get("frame") or {}
    fbg, fe = fr.get("bg"), fr.get("b") or {}
    cs = b["cells"]
    x0 = fr["box"]["x"] if fr else cs[0]["box"]["x"]
    right = fr["box"]["x"] + fr["box"]["w"] if fr else cs[-1]["box"]["x"] + cs[-1]["box"]["w"]
    segs, pos = [], x0
    for c in cs:
        if c["box"]["x"] - pos > 0.5:
            segs.append((c["box"]["x"] - pos, None))
        segs.append((c["box"]["w"], c))
        pos = c["box"]["x"] + c["box"]["w"]
    if right - pos > 0.5:
        segs.append((right - pos, None))
    widths, carry = [], 0.0
    deco = lambda c: bool(c and (c.get("bg") or c.get("b")))  # noqa: E731
    for k, (w, c) in enumerate(segs):
        if c is not None:
            pad = list(c.get("pad") or [0, 0, 0, 0])
            if fr:  # the cell fills the row's height: where its content sits becomes its padding
                pad[0] += max(0, c["box"]["y"] - fr["box"]["y"])
                pad[2] += max(0, fr["box"]["y"] + fr["box"]["h"] - c["box"]["y"] - c["box"]["h"])
            pad[3] += carry
            cells.append(dict(c, cs=1, rs=1, pad=pad, bg=c.get("bg") or fbg, b=dict(c.get("b") or {})))
            widths.append(w + carry)
            carry = 0.0
            continue
        near = [s[1] for s in (segs[k - 1] if k else (0, None), segs[k + 1] if k + 1 < len(segs) else (0, None))]
        if w >= 6 and any(deco(x) for x in near):
            cells.append({"cs": 1, "rs": 1, "flow": [], "pad": [0, 0, 0, 0], "bg": fbg, "b": {}, "va": "top"})
            widths.append(w)
        elif cells:
            cells[-1]["pad"][1] += w
            widths[-1] += w
        else:
            carry += w
    for i, c in enumerate(cells):  # the row's own border goes round the outside
        for k in "tb":
            if fe.get(k):
                c["b"].setdefault(k, fe[k])
        if fe.get("l") and i == 0:
            c["b"].setdefault("l", fe["l"])
        if fe.get("r") and i == len(cells) - 1:
            c["b"].setdefault("r", fe["r"])
        c["b"] = c["b"] or None
    return widths


def cstyle(c: dict, sides: dict, scale: float = PX) -> dict:
    """A cell's look: background, borders, padding, vertical alignment."""
    pad = c.get("pad") or [0, 0, 0, 0]
    d = {"bg": c.get("bg"), "va": {"middle": "MIDDLE", "bottom": "BOTTOM"}.get(c.get("va"), "TOP")}
    for i, k in enumerate("trbl"):
        e = sides.get(k)
        d["b" + k] = (half(e["w"] * scale), e["c"], DASH.get(e.get("s"), "SOLID")) if e else (0.0, None, "SOLID")
        d["p" + k] = half(pad[i] * scale)
    return d


# ---------------------------------------------------------------- Google Docs: the page
def docs_page(look: dict) -> dict:
    """Page size, margins and color, in points: the page's own column width with its margins, so lines break where
    they do on the page."""
    p, pp = look["page"], look.get("paper")
    col = p["w"] * PX
    if pp:  # a print stylesheet says it
        w, h, t, r, b, l = (length(pp.get(k)) for k in ("width", "height", "top", "right", "bottom", "left"))
        if w:
            return {"w": half(w), "h": half(h or w * A4[1] / A4[0]), "mt": half(t or 0), "mb": half(b or 0), "ml": half(l or 0),
                    "mr": half(r or 0), "bg": p.get("bg") or "#ffffff"}
    if p.get("sheet") and p.get("pad"):
        t, r, b, l = (half(v * PX) for v in p["pad"])
        r, l = max(r, 18.0), max(l, 18.0)
        w = col + l + r
    else:
        w = max(A4[0], col + 72)
        l = r = half((w - col) / 2)
        t, b = 54.0, 54.0
    return {"w": half(w), "h": half(max(A4[1], w * A4[1] / A4[0])), "mt": max(t, 18.0), "mb": max(b, 18.0), "ml": l, "mr": r,
            "bg": p.get("bg") or "#ffffff"}


# ---------------------------------------------------------------- Google Docs: the HTML Drive turns into a Doc
class DocsHtml:
    def __init__(self, look: dict, fonts: Fonts, images: Images):
        self.look, self.fonts, self.images, self.classes = look, fonts, images, {}

    def cls(self, css: str) -> str:
        if not css:
            return ""
        return f' class="{self.classes.setdefault(css, "c%d" % (len(self.classes) + 1))}"'

    def html(self, title: str) -> str:
        pg = docs_page(self.look)
        body = self.blocks(space_tables(self.look["flow"]))
        page_css = (f"background-color:{pg['bg']};max-width:{half(pg['w'] - pg['ml'] - pg['mr'])}pt;"
                    f"padding:{pg['mt']}pt {pg['mr']}pt {pg['mb']}pt {pg['ml']}pt")
        style = "".join(f".{n}{{{css}}}" for css, n in self.classes.items())
        return (f'<!doctype html><html><head><meta charset="utf-8"><title>{esc(title)}</title>'
                f"<style>body{{{page_css}}}{style}</style></head><body>{body}</body></html>")

    def blocks(self, blocks: list, cell: bool = False) -> str:
        out, i = [], 0
        while i < len(blocks):
            b = blocks[i]
            if b["t"] == "p" and b.get("li"):
                j = i
                while j < len(blocks) and blocks[j]["t"] == "p" and blocks[j].get("li"):
                    j += 1
                out.append(self.list(blocks[i:j], cell and j == len(blocks)))
                i = j
                continue
            last = cell and i == len(blocks) - 1
            if b["t"] == "p":
                tag = b["tag"] if b["tag"] in NAMED else "p"
                out.append(f"<{tag}{self.cls(self.pcss(b, last))}>{self.runs(b)}</{tag}>")
            elif b["t"] == "hr":  # a rule: an empty line with a border under it, in the rule's color
                e, gap = b["e"], half((b.get("gap") or 0) * PX)
                css = f"margin:0;padding-top:{gap}pt;padding-bottom:0;line-height:1;font-size:1pt;border-bottom:{half(e['w'] * PX)}pt solid {e['c']}"
                out.append(f"<p{self.cls(css)}>&nbsp;</p>")
            else:
                out.append(self.table(b))
            i += 1
        return "".join(out)

    def pcss(self, b: dict, last: bool = False) -> str:
        d = pstyle(b, self.fonts, last)
        css = [f"margin:0;padding-top:{d['above']}pt;padding-bottom:{d['below']}pt", f"line-height:{d['line'] / 100:.2f}",
               f"text-align:{CSS_ALIGN[d['align']]}"]
        if d["start"]:
            css.append(f"margin-left:{d['start']}pt")
        if d["first"] != d["start"]:
            css.append(f"text-indent:{half(d['first'] - d['start'])}pt")
        if d["end"]:
            css.append(f"margin-right:{d['end']}pt")
        if d["shade"]:
            css.append(f"background-color:{d['shade']}")
        for k, side in (("bt", "top"), ("br", "right"), ("bb", "bottom"), ("bl", "left")):
            if k in d:
                w, c, dash, _ = d[k]
                css.append(f"border-{side}-width:{w}pt;border-{side}-style:{ {'DOT': 'dotted', 'DASH': 'dashed'}.get(dash, 'solid') };border-{side}-color:{c}")
        return ";".join(css)

    def rcss(self, t: dict) -> str:
        css = [f'font-family:"{t["font"]}"', f"font-size:{t['size']}pt", f"font-weight:{t['weight']}", f"color:{t['color']}",
               "font-style:" + ("italic" if t["italic"] else "normal"),
               "text-decoration:" + (" ".join(x for x, on in (("underline", t["underline"]), ("line-through", t["strike"])) if on) or "none")]
        if t["bg"]:
            css.append(f"background-color:{t['bg']}")
        if t["base"] != "NONE":
            css.append("vertical-align:" + ("super" if t["base"] == "SUPERSCRIPT" else "sub"))
        if t["smallcaps"]:
            css.append("font-variant:small-caps")
        return ";".join(css)

    def runs(self, b: dict) -> str:
        out, base = [], None
        for r in b["runs"]:
            if "x" in r:
                t = tstyle(r["st"], self.fonts)
                base = base or t
                txt = esc(r["x"]).replace("  ", " &nbsp;")
                out.append(f'<a href="{esc(t["link"])}"{self.cls(self.rcss(t))}>{txt}</a>' if t["link"] else f"<span{self.cls(self.rcss(t))}>{txt}</span>")
            elif r.get("br"):
                out.append("<br>")
            else:
                src = self.images(r)
                if src:
                    out.append(f'<img src="{esc(src)}" alt="{esc(r.get("alt") or "")}" width="{round(r["w"])}" height="{round(r["h"])}" '
                               f'style="width:{r["w"]}px;height:{r["h"]}px">')
                else:
                    t = gray(base or tstyle({"f": b["ps"].get("ff", ""), "s": b["ps"].get("fs", 16)}, self.fonts))
                    out.append(f"<span{self.cls(self.rcss(t))}>{esc(placeholder(r))}</span>")
        return "".join(out)

    def list(self, items: list, last_in_cell: bool) -> str:
        out, stack = [], []  # the lists open: (tag, level)
        for k, b in enumerate(items):
            li = b["li"]
            level = li.get("level", 0)
            tag = "ol" if li.get("type") in BULLETS else "ul"
            while stack and stack[-1][1] > level:
                out.append(f"</li></{stack.pop()[0]}>")
            if stack and stack[-1][1] == level:
                out.append("</li>")
                if stack[-1][0] != tag:
                    out.append(f"</{stack.pop()[0]}>")
            if not stack or stack[-1][1] < level:
                start = f' start="{li["n"]}"' if tag == "ol" and li.get("n", 1) != 1 else ""
                out.append(f'<{tag}{start}{self.cls("margin:0;padding:0")}>')
                stack.append((tag, level))
            css = self.pcss(b, last_in_cell and k == len(items) - 1) + f";list-style-type:{li.get('type') or 'disc'}"
            out.append(f"<li{self.cls(css)}>{self.runs(b)}")
        while stack:
            out.append(f"</li></{stack.pop()[0]}>")
        return "".join(out)

    def table(self, b: dict) -> str:
        g = grid(b)
        cols = "".join(f'<col style="width:{half(w * PX)}pt">' for w in g["widths"])
        rows = []
        for r, placed in zip(g["rows"], g["placed"]):
            cells = []
            for col, c in placed:
                d = cstyle(c, g["sides"][id(c)])
                w = sum(g["widths"][col:col + c.get("cs", 1)])
                css = [f"width:{half(w * PX)}pt", f"vertical-align:{d['va'].lower()}",
                       f"padding:{d['pt']}pt {d['pr']}pt {d['pb']}pt {d['pl']}pt"]
                if d["bg"]:
                    css.append(f"background-color:{d['bg']}")
                for k, side in (("bt", "top"), ("br", "right"), ("bb", "bottom"), ("bl", "left")):
                    bw, bc, dash = d[k]
                    css.append(f"border-{side}-width:{bw}pt;border-{side}-style:" + ({"DOT": "dotted", "DASH": "dashed"}.get(dash, "solid") if bw else "none")
                               + (f";border-{side}-color:{bc}" if bc else ""))
                span = (f' colspan="{c["cs"]}"' if c.get("cs", 1) > 1 else "") + (f' rowspan="{c["rs"]}"' if c.get("rs", 1) > 1 else "")
                inner = self.blocks(c.get("flow") or [], cell=True) or "<p>&nbsp;</p>"
                cells.append(f"<td{span}{self.cls(';'.join(css))}>{inner}</td>")
            h = f' style="height:{half(r["h"] * PX)}pt"' if r.get("h") else ""
            rows.append(f"<tr{h}>{''.join(cells)}</tr>")
        ml = f";margin-left:{half(g['il'] * PX)}pt" if g["il"] else ""
        return f'<table{self.cls("border-collapse:collapse;border-spacing:0" + ml)}><colgroup>{cols}</colgroup>{"".join(rows)}</table>'


def docs_html(look: dict, title: str) -> Tuple[str, dict]:
    """The HTML Drive converts into a Google Doc that looks like the page, and what to tell the person (fonts that
    stand in for others, images that couldn't go)."""
    fonts, images = Fonts(look), Images()
    out = DocsHtml(look, fonts, images).html(title)
    return out, {"fonts": fonts.said(), "images": images.note(), "page": docs_page(look), "loose": len(look.get("loose") or [])}


# ---------------------------------------------------------------- Google Docs: what the Doc should be, paragraph by paragraph
def docs_model(look: dict, fonts: Fonts, images: Images) -> dict:
    paras, tables = [], []

    def walk(blocks, cell=False):
        for i, b in enumerate(blocks):
            last = cell and i == len(blocks) - 1
            if b["t"] == "p":
                text, looks = _chars(b, fonts, images)
                paras.append({"text": text, "looks": looks, "ps": pstyle(b, fonts, last), "li": b.get("li"), "part": b.get("part")})
            elif b["t"] in ("table", "box", "cols"):
                g = grid(b)
                tables.append({"rows": len(g["rows"]), "cols": g["ncols"], "widths": [half(w * PX) for w in g["widths"]],
                               "cells": {(ri, col): (c, cstyle(c, g["sides"][id(c)])) for ri, placed in enumerate(g["placed"]) for col, c in placed}})
                for placed in g["placed"]:
                    for _, c in placed:
                        walk(c.get("flow") or [], cell=True)

    walk(space_tables(look["flow"]))
    return {"paras": paras, "tables": tables, "page": docs_page(look)}


def unwrap(obj):
    """A saved tool result as the API's own JSON: unpacks the ways an app saves one (content blocks, a "content" or
    "result" field, a JSON string)."""
    for _ in range(8):
        if isinstance(obj, (bytes, str)):
            try:
                obj = json.loads(obj)
            except ValueError:
                return None
            continue
        if isinstance(obj, list):
            texts = [b.get("text") for b in obj if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str)]
            if not texts:
                return obj
            obj = "".join(texts)
            continue
        if isinstance(obj, dict):
            if any(k in obj for k in ("documentId", "presentationId", "spreadsheetId", "body", "tabs", "slides", "sheets")):
                return obj
            for k in ("content", "result", "document", "presentation", "spreadsheet", "data", "text"):
                if k in obj:
                    obj = obj[k]
                    break
            else:
                return obj
            continue
        return obj
    return obj


def what(read: dict) -> str:
    if "presentationId" in read or "slides" in read:
        return "slides"
    if "spreadsheetId" in read or "sheets" in read:
        return "sheets"
    if "documentId" in read or "body" in read or "tabs" in read:
        return "docs"
    raise PrepError("that isn't a read of a Google Doc, Sheet or Slides deck")


def _doc_parts(read: dict, tab: Optional[str]) -> dict:
    if read.get("tabs"):
        tabs, flat = list(read["tabs"]), []
        while tabs:
            t = tabs.pop(0)
            flat.append(t)
            tabs[0:0] = t.get("childTabs") or []
        t = next((x for x in flat if (x.get("tabProperties") or {}).get("tabId") == tab), flat[0]) if tab else flat[0]
        dt = t.get("documentTab") or {}
        return {"content": (dt.get("body") or {}).get("content") or [], "style": dt.get("documentStyle") or {},
                "named": dt.get("namedStyles") or {}, "tab": (t.get("tabProperties") or {}).get("tabId")}
    return {"content": (read.get("body") or {}).get("content") or [], "style": read.get("documentStyle") or {},
            "named": read.get("namedStyles") or {}, "tab": None}


def _doc_walk(content: list, paras: list, tables: list) -> None:
    for el in content:
        if "paragraph" in el:
            p, chars, idx, looks = el["paragraph"], [], [], []
            for e in p.get("elements") or []:
                at = e.get("startIndex", 0)
                if "textRun" in e:
                    st = e["textRun"].get("textStyle") or {}
                    for ch in e["textRun"].get("content") or "":
                        chars.append(ch)
                        idx.append(at)
                        looks.append(st)
                        at += 2 if ord(ch) > 0xFFFF else 1
                else:
                    kind = next((k for k in e if k not in ("startIndex", "endIndex")), "")
                    chars.append("￼")
                    idx.append(at)
                    looks.append((e.get(kind) or {}).get("textStyle") or {} if isinstance(e.get(kind), dict) else {})
            if chars and chars[-1] == "\n":
                chars.pop(), idx.pop(), looks.pop()
            paras.append({"text": "".join(chars), "idx": idx, "looks": looks, "ps": p.get("paragraphStyle") or {}, "bullet": p.get("bullet"),
                          "start": el.get("startIndex", 0), "end": el.get("endIndex", 0)})
        elif "table" in el:
            t = el["table"]
            tables.append({"start": el.get("startIndex", 0), "table": t})
            for r in t.get("tableRows") or []:
                for c in r.get("tableCells") or []:
                    _doc_walk(c.get("content") or [], paras, tables)
        elif "tableOfContents" in el:
            _doc_walk(el["tableOfContents"].get("content") or [], paras, tables)


def _text_now(ts: dict) -> dict:
    wff = ts.get("weightedFontFamily") or {}
    w, bold = int(wff.get("weight") or 400), bool(ts.get("bold"))
    base = ts.get("baselineOffset") or "NONE"
    return {"font": wff.get("fontFamily") or ts.get("fontFamily") or "Arial",
            "weight": (400 if w < 400 else 700 if w < 700 else w) if bold else w, "size": _mag(ts.get("fontSize"), 11),
            "italic": bool(ts.get("italic")), "underline": bool(ts.get("underline")), "strike": bool(ts.get("strikethrough")),
            "smallcaps": bool(ts.get("smallCaps")), "color": _hex(ts.get("foregroundColor")) or "#000000",
            "bg": _hex(ts.get("backgroundColor")), "base": "NONE" if base == "BASELINE_OFFSET_UNSPECIFIED" else base,
            "link": (ts.get("link") or {}).get("url")}


def _text_diff(want: dict, now: dict) -> dict:
    d = {}
    if want["font"].lower() != now["font"].lower() or want["weight"] != now["weight"]:
        d["font"], d["weight"] = want["font"], want["weight"]
    if abs(want["size"] - now["size"]) > 0.3:
        d["size"] = want["size"]
    for k in ("italic", "underline", "strike", "smallcaps", "base"):
        if want[k] != now[k]:
            d[k] = want[k]
    for k in ("color", "bg"):
        if not _near(want[k], now[k]):
            d[k] = want[k]
    if (want["link"] or "").rstrip("/") != (now["link"] or "").rstrip("/"):
        d["link"] = want["link"]
    return d


def _text_request(fields: dict, colorkey: str = "color") -> Tuple[dict, str]:
    """A text style for Docs (colorkey "color") or Slides ("opaqueColor") from the fields to set, and its field mask."""
    st, names = {}, []
    if "font" in fields:
        w = fields["weight"]
        st["weightedFontFamily"] = {"fontFamily": fields["font"], "weight": 400 if w == 700 else w}
        st["bold"] = w >= 700
        names += ["weightedFontFamily", "bold"]
    if "size" in fields:
        st["fontSize"] = {"magnitude": fields["size"], "unit": "PT"}
        names.append("fontSize")
    for k, api in (("italic", "italic"), ("underline", "underline"), ("strike", "strikethrough"), ("smallcaps", "smallCaps")):
        if k in fields:
            st[api] = fields[k]
            names.append(api)
    if "color" in fields:
        st["foregroundColor"] = {colorkey: {"rgbColor": rgb(fields["color"])}}
        names.append("foregroundColor")
    if "bg" in fields:
        if fields["bg"]:
            st["backgroundColor"] = {colorkey: {"rgbColor": rgb(fields["bg"])}}
        names.append("backgroundColor")
    if "base" in fields:
        st["baselineOffset"] = fields["base"]
        names.append("baselineOffset")
    if "link" in fields:
        if fields["link"]:
            st["link"] = {"url": fields["link"]}
        names.append("link")
    return st, ",".join(names)


PARA_KEYS = ("align", "line", "above", "below", "start", "end", "first", "shade", "bt", "br", "bb", "bl")


def _para_now(ps: dict) -> dict:
    d = {"named": ps.get("namedStyleType") or "NORMAL_TEXT", "align": ps.get("alignment") or "START",
         "line": float(ps.get("lineSpacing") or 100), "above": _mag(ps.get("spaceAbove")), "below": _mag(ps.get("spaceBelow")),
         "start": _mag(ps.get("indentStart")), "end": _mag(ps.get("indentEnd")), "first": _mag(ps.get("indentFirstLine")),
         "shade": _hex((ps.get("shading") or {}).get("backgroundColor"))}
    for k, api in (("bt", "borderTop"), ("br", "borderRight"), ("bb", "borderBottom"), ("bl", "borderLeft")):
        e = ps.get(api)
        if e and _mag(e.get("width")) > 0:
            d[k] = (_mag(e.get("width")), _hex(e.get("color")), e.get("dashStyle") or "SOLID", _mag(e.get("padding")))
    return d


def _para_diff(want: dict, now: dict) -> dict:
    d = {}
    if want["align"] != now["align"]:
        d["align"] = want["align"]
    if abs(want["line"] - now["line"]) > 3:
        d["line"] = want["line"]
    for k in ("above", "below"):
        if abs(want[k] - now[k]) > 1.5:
            d[k] = want[k]
    for k in ("start", "end", "first"):
        if abs(want[k] - now[k]) > 2:
            d[k] = want[k]
    if not _near(want["shade"], now["shade"]):
        d["shade"] = want["shade"]
    for k in ("bt", "br", "bb", "bl"):
        a, b = want.get(k), now.get(k)
        if bool(a) != bool(b) or (a and (abs(a[0] - b[0]) > 0.5 or not _near(a[1], b[1]) or a[2] != b[2] or abs(a[3] - b[3]) > 1.5)):
            d[k] = a
    return d


def _para_request(fields: dict) -> Tuple[dict, str]:
    st, names = {}, []
    for k, api in (("align", "alignment"), ("line", "lineSpacing")):
        if k in fields:
            st[api] = fields[k]
            names.append(api)
    for k, api in (("above", "spaceAbove"), ("below", "spaceBelow"), ("start", "indentStart"), ("end", "indentEnd"), ("first", "indentFirstLine")):
        if k in fields:
            st[api] = {"magnitude": fields[k], "unit": "PT"}
            names.append(api)
    if "shade" in fields:
        if fields["shade"]:
            st["shading"] = {"backgroundColor": {"color": {"rgbColor": rgb(fields["shade"])}}}
        names.append("shading")
    for k, api in (("bt", "borderTop"), ("br", "borderRight"), ("bb", "borderBottom"), ("bl", "borderLeft")):
        if k in fields:
            if fields[k]:
                w, c, dash, pad = fields[k]
                st[api] = {"color": {"color": {"rgbColor": rgb(c)}}, "width": {"magnitude": w, "unit": "PT"}, "dashStyle": dash,
                           "padding": {"magnitude": pad, "unit": "PT"}}
            names.append(api)
    return st, ",".join(names)


def _coalesce(items: list, make) -> list:
    """Requests for runs of positions that need the same change: (start, end, wanted, diff) in order. A run goes on
    across positions that need nothing, or less, as long as setting its values there changes nothing."""
    out, cur = [], None
    for s, e, want, diff in items:
        if cur and s <= cur[1] + 1 and all(cur[2].get(k, object()) == v for k, v in diff.items()) \
                and all(want.get(k) == v for k, v in cur[2].items()):
            cur[1] = max(cur[1], e)
            continue
        if cur:
            out.append(make(*cur))
            cur = None
        if diff:
            cur = [s, e, dict(diff)]
    if cur:
        out.append(make(*cur))
    return out


def _norm(t: str) -> str:  # one character for one, so positions stay right
    return t.translate(str.maketrans({" ": " ", "\u000b": "\n", "\t": " ", "‘": "'", "’": "'", "“": '"', "”": '"'}))


def _pairs(want: list, now: list) -> List[Tuple[int, int]]:
    key = lambda p: " ".join(_norm(p["text"]).split())  # noqa: E731
    a, b = [key(p) for p in want], [key(p) for p in now]
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            out += [(i1 + k, j1 + k) for k in range(i2 - i1)]
        elif tag == "replace" and i2 - i1 == j2 - j1:
            out += [(i1 + k, j1 + k) for k in range(i2 - i1) if difflib.SequenceMatcher(None, a[i1 + k], b[j1 + k]).ratio() > 0.75]
    return out


def _charmap(a: str, b: str) -> List[Tuple[int, int]]:
    na, nb = _norm(a), _norm(b)
    if na == nb:
        return [(i, i) for i in range(len(na))]
    return [(m.a + k, m.b + k) for m in difflib.SequenceMatcher(None, na, nb, autojunk=False).get_matching_blocks() for k in range(m.size)]


def docs_match(look: dict, read: dict, tab: Optional[str] = None) -> dict:
    """The requests that make a Google Doc look like the page, from a read of it (`read_doc`): the page setup, each
    paragraph's style, each character's look, lists, and each table's cells and column widths. Only what differs, in
    as few requests as the differences allow. Empty when the Doc already looks like the page."""
    fonts, images = Fonts(look), Images()
    model = docs_model(look, fonts, images)
    doc = _doc_parts(read, tab)
    tid = doc["tab"]
    loc = (lambda d: dict(d, tabId=tid)) if tid else (lambda d: d)
    named = {s.get("namedStyleType"): s for s in (doc["named"].get("styles") or [])}
    reqs: Dict[str, list] = {k: [] for k in ("page", "named", "bullets", "para", "text", "cells", "cols")}
    left = []

    # the page
    pg, ds = model["page"], doc["style"]
    now = {"w": _mag((ds.get("pageSize") or {}).get("width")), "h": _mag((ds.get("pageSize") or {}).get("height")),
           "mt": _mag(ds.get("marginTop")), "mb": _mag(ds.get("marginBottom")), "ml": _mag(ds.get("marginLeft")),
           "mr": _mag(ds.get("marginRight")), "bg": _hex(((ds.get("background") or {}).get("color") or {})) or "#ffffff"}
    st, names = {}, []
    if abs(now["w"] - pg["w"]) > 1 or abs(now["h"] - pg["h"]) > 1:
        st["pageSize"] = {"width": {"magnitude": pg["w"], "unit": "PT"}, "height": {"magnitude": pg["h"], "unit": "PT"}}
        names.append("pageSize")
    for k, api in (("mt", "marginTop"), ("mb", "marginBottom"), ("ml", "marginLeft"), ("mr", "marginRight")):
        if abs(now[k] - pg[k]) > 1:
            st[api] = {"magnitude": pg[k], "unit": "PT"}
            names.append(api)
    if not _near(now["bg"], pg["bg"]):
        st["background"] = {"color": {"color": {"rgbColor": rgb(pg["bg"])}}}
        names.append("background")
    if names:
        reqs["page"].append({"updateDocumentStyle": {**({"tabId": tid} if tid else {}), "documentStyle": st, "fields": ",".join(names)}})

    # paragraphs, matched by their text
    paras, tables = [], []
    _doc_walk(doc["content"], paras, tables)
    want = [p for p in model["paras"] if p["text"].strip()]
    have = [p for p in paras if p["text"].strip()]
    pairs = _pairs(want, have)
    names_items, bullet_items, para_items, text_items = [], [], [], []
    for i, j in pairs:
        w, h = want[i], have[j]
        ntype = w["ps"]["named"]  # styles inherit from the named style it will have once the requests are in
        base_ps = {**((named.get("NORMAL_TEXT") or {}).get("paragraphStyle") or {}), **((named.get(ntype) or {}).get("paragraphStyle") or {})}
        pnow = _para_now({**base_ps, **h["ps"]})
        if w["ps"]["named"] != (h["ps"].get("namedStyleType") or "NORMAL_TEXT"):
            names_items.append((h["start"], h["end"], {"named": w["ps"]["named"]}, {"named": w["ps"]["named"]}))
        pd = _para_diff(w["ps"], pnow)
        para_items.append((h["start"], h["end"], w["ps"], pd))
        if w["li"] and not h["bullet"]:  # a new bullet brings its own indents: set them again after it
            pd.update(start=w["ps"]["start"], first=w["ps"]["first"])
            preset = BULLETS.get(w["li"].get("type"), "BULLET_DISC_CIRCLE_SQUARE")
            bullet_items.append((h["start"], h["end"], {"bullet": (w["li"]["list"], preset)}, {"bullet": (w["li"]["list"], preset)}))
        elif not w["li"] and h["bullet"]:
            bullet_items.append((h["start"], h["end"], {"bullet": None}, {"bullet": None}))
        elif w["li"] and h["bullet"] and int(h["bullet"].get("nestingLevel") or 0) != w["li"].get("level", 0):
            left.append(f"a list item is at another level there: {w['text'][:50]!r}")
        base_ts = {**((named.get("NORMAL_TEXT") or {}).get("textStyle") or {}), **((named.get(ntype) or {}).get("textStyle") or {})}
        for a, b in _charmap(w["text"], h["text"]):
            t = w["looks"][a]
            if t is None or b >= len(h["idx"]):
                continue
            s = h["idx"][b]
            text_items.append((s, s + (2 if ord(h["text"][b]) > 0xFFFF else 1), t, _text_diff(t, _text_now({**base_ts, **h["looks"][b]}))))
    rng = lambda s, e: loc({"startIndex": s, "endIndex": e})  # noqa: E731
    reqs["named"] = _coalesce(names_items, lambda s, e, f: {"updateParagraphStyle": {"range": rng(s, e), "paragraphStyle": {"namedStyleType": f["named"]}, "fields": "namedStyleType"}})

    def bullet(s, e, f):
        if f["bullet"] is None:
            return {"deleteParagraphBullets": {"range": rng(s, e)}}
        return {"createParagraphBullets": {"range": rng(s, e), "bulletPreset": f["bullet"][1]}}
    reqs["bullets"] = _coalesce(bullet_items, bullet)

    def para(s, e, f):
        st, names = _para_request(f)
        return {"updateParagraphStyle": {"range": rng(s, e), "paragraphStyle": st, "fields": names}}
    reqs["para"] = _coalesce(sorted(para_items, key=lambda x: x[0]), para)

    def text(s, e, f):
        st, names = _text_request(f)
        return {"updateTextStyle": {"range": rng(s, e), "textStyle": st, "fields": names}}
    reqs["text"] = _coalesce(sorted(text_items, key=lambda x: x[0]), text)

    # tables: each in order, when it has the same shape there
    for k, wt in enumerate(model["tables"]):
        if k >= len(tables):
            left.append(f"table {k + 1} isn't there")
            continue
        t, start = tables[k]["table"], tables[k]["start"]
        rows = t.get("tableRows") or []
        ncols = int(t.get("columns") or max((len(r.get("tableCells") or []) for r in rows), default=0))
        if len(rows) != wt["rows"] or ncols != wt["cols"]:
            left.append(f"table {k + 1} has {len(rows)}×{ncols} cells there, {wt['rows']}×{wt['cols']} here")
            continue
        full = all(len(r.get("tableCells") or []) == ncols for r in rows)
        taken, cellnow = set(), {}
        for ri, r in enumerate(rows):
            col = 0
            for c in r.get("tableCells") or []:
                if not full:
                    while (ri, col) in taken:
                        col += 1
                cs = c.get("tableCellStyle") or {}
                for dr in range(int(cs.get("rowSpan") or 1)):
                    for dc in range(int(cs.get("columnSpan") or 1)):
                        taken.add((ri + dr, col + dc))
                cellnow[(ri, col)] = cs
                col += 1 if full else int(cs.get("columnSpan") or 1)
        tstart = loc({"index": start})
        cell_items = {}
        for (ri, col), (c, want_c) in wt["cells"].items():
            cs = cellnow.get((ri, col)) or {}
            now_c = {"bg": _hex(cs.get("backgroundColor")), "va": cs.get("contentAlignment") or "TOP"}
            for side, api in (("t", "Top"), ("r", "Right"), ("b", "Bottom"), ("l", "Left")):
                e = cs.get("border" + api)
                now_c["b" + side] = (_mag((e or {}).get("width"), -1), _hex((e or {}).get("color")), (e or {}).get("dashStyle") or "SOLID")
                now_c["p" + side] = _mag(cs.get("padding" + api), -1)
            diff = {}
            if not _near(want_c["bg"], now_c["bg"]):
                diff["bg"] = want_c["bg"]
            if want_c["va"] != now_c["va"]:
                diff["va"] = want_c["va"]
            for side in "trbl":
                a, b = want_c["b" + side], now_c["b" + side]
                if abs(a[0] - b[0]) > 0.3 or (a[0] and (not _near(a[1], b[1]) or a[2] != b[2])):
                    diff["b" + side] = a
                if abs(want_c["p" + side] - now_c["p" + side]) > 1:
                    diff["p" + side] = want_c["p" + side]
            if diff:
                cell_items[(ri, col)] = (c.get("rs", 1), c.get("cs", 1), tuple(sorted(diff.items(), key=lambda x: x[0])))
        for (ri, col), (rs, cs, diff) in _rects(cell_items):
            st, names = {}, []
            for key, v in diff:
                if key == "bg":
                    if v:
                        st["backgroundColor"] = {"color": {"rgbColor": rgb(v)}}
                    names.append("backgroundColor")
                elif key == "va":
                    st["contentAlignment"] = v
                    names.append("contentAlignment")
                elif key[0] == "b":
                    api = "border" + {"t": "Top", "r": "Right", "b": "Bottom", "l": "Left"}[key[1]]
                    st[api] = {"color": {"color": {"rgbColor": rgb(v[1] or "#000000")}}, "width": {"magnitude": v[0], "unit": "PT"}, "dashStyle": v[2]}
                    names.append(api)
                else:
                    api = "padding" + {"t": "Top", "r": "Right", "b": "Bottom", "l": "Left"}[key[1]]
                    st[api] = {"magnitude": v, "unit": "PT"}
                    names.append(api)
            reqs["cells"].append({"updateTableCellStyle": {"tableRange": {"tableCellLocation": {"tableStartLocation": tstart, "rowIndex": ri, "columnIndex": col},
                                                                          "rowSpan": rs, "columnSpan": cs}, "tableCellStyle": st, "fields": ",".join(names)}})
        props = (t.get("tableStyle") or {}).get("tableColumnProperties") or []
        room = pg["w"] - pg["ml"] - pg["mr"]
        widths = wt["widths"]
        if sum(widths) > room:  # Docs keeps a table inside the margins
            widths = [half(w * room / sum(widths)) for w in widths]
        byw: Dict[float, list] = {}
        for i, w in enumerate(widths):
            p = props[i] if i < len(props) else {}
            if p.get("widthType") != "FIXED_WIDTH" or abs(_mag(p.get("width")) - w) > 2:
                byw.setdefault(max(5.0, w), []).append(i)
        for w, idx in byw.items():
            reqs["cols"].append({"updateTableColumnProperties": {"tableStartLocation": tstart, "columnIndices": idx,
                                                                 "tableColumnProperties": {"widthType": "FIXED_WIDTH", "width": {"magnitude": w, "unit": "PT"}},
                                                                 "fields": "widthType,width"}})
    if len(tables) > len(model["tables"]):
        left.append(f"{len(tables) - len(model['tables'])} table(s) there that aren't here")
    if images.missing:
        left.append(f"{len(images.missing)} image(s) couldn't go: " + ", ".join(m["name"] for m in images.missing[:5]))
    unmatched = len(want) - len(pairs)
    if unmatched:
        left.append(f"{unmatched} paragraph(s) read differently there, so their look wasn't checked")
    out = [r for k in ("page", "named", "bullets", "para", "text", "cells", "cols") for r in reqs[k]]
    return {"file": "doc", "tab": tid, "revisionId": read.get("revisionId"), "requests": out, "fixes": len(out),
            "paragraphs": {"here": len(want), "there": len(have), "matched": len(pairs)}, "fonts": fonts.said(), "left": left}


def _rects(items: dict) -> List[Tuple[Tuple[int, int], Tuple[int, int, tuple]]]:
    """Cells needing the same change, joined into rectangles: across a row first, then down."""
    runs = []  # [row, col, rows, cols, diff, plain]: merged cells stay on their own
    for (ri, col) in sorted(items):
        rs, cs, diff = items[(ri, col)]
        plain = rs == 1 and cs == 1
        last = runs[-1] if runs else None
        if last and plain and last[5] and last[0] == ri and last[1] + last[3] == col and last[4] == diff:
            last[3] += 1
            continue
        runs.append([ri, col, rs, cs, diff, plain])
    out = []
    for r in runs:
        above = next((p for p in reversed(out) if r[5] and p[5] and p[1] == r[1] and p[3] == r[3] and p[4] == r[4] and p[0] + p[2] == r[0]), None)
        if above:
            above[2] += 1
            continue
        out.append(r)
    return [((r[0], r[1]), (r[2], r[3], r[4])) for r in out]


# ---------------------------------------------------------------- Google Sheets: the table, cell by cell
NUMBER = re.compile(r"^([-−]?)([$€£]?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(%?)$")


def number(text: str) -> Optional[Tuple[float, dict]]:
    """A cell's text as a number and the format that shows it the same way; None when it's text (or would lose
    something as a number: leading zeros, long ids)."""
    m = NUMBER.match(text.strip())
    if not m or (len(m.group(3)) > 1 and m.group(3)[0] == "0" and "," not in m.group(3)) or len(m.group(3).replace(",", "")) > 15:
        return None
    sign, cur, whole, frac, pct = m.groups()
    v = float(whole.replace(",", "") + (frac or "")) * (-1 if sign else 1)
    dec = "." + "0" * (len(frac) - 1) if frac else ""
    body = ("#,##0" if "," in whole else "0") + dec
    if pct:
        return v / 100, {"type": "PERCENT", "pattern": body + "%"}
    if cur:
        return v, {"type": "CURRENCY", "pattern": f'"{cur}"{body}'}
    return v, {"type": "NUMBER", "pattern": body}


def biggest_table(blocks: list) -> Optional[dict]:
    best, stack = None, list(blocks)
    while stack:
        b = stack.pop()
        if b.get("t") == "table":
            n = sum(len(r["cells"]) for r in b["rows"])
            if not best or n > best[0]:
                best = (n, b)
        for c in (b.get("cells") or []) + [c for r in b.get("rows") or [] for c in r["cells"]]:
            stack += c.get("flow") or []
        stack += b.get("flow") or []
    return best[1] if best else None


def _sheet_border(e) -> Optional[dict]:
    if not e:
        return None
    style = {"DOT": "DOTTED", "DASH": "DASHED"}.get(DASH.get(e.get("s")), "SOLID")
    if style == "SOLID":
        style = "SOLID" if e["w"] <= 1.5 else "SOLID_MEDIUM" if e["w"] <= 2.5 else "SOLID_THICK"
    if e.get("s") == "double":
        style = "DOUBLE"
    return {"style": style, "color": rgb(e["c"])}


def sheet_match(look: dict, read: dict) -> dict:
    """The requests that write the page's table into the first sheet of a Google Sheet so it looks the same: every
    value (numbers as numbers, shown as on the page), font, color, fill, alignment, wrapping, padding and border; merged
    cells, column widths, row heights, the header row frozen and gridlines hidden, as on a page."""
    t = biggest_table(look["flow"])
    if not t:
        raise PrepError("there's no table on this page to put in a sheet")
    fonts = Fonts(look)
    sheets = read.get("sheets") or [{}]
    props = sheets[0].get("properties") or {}
    sid = int(props.get("sheetId") or 0)
    gp = props.get("gridProperties") or {}
    g = grid(t)
    nrows, ncols = len(g["rows"]), g["ncols"]
    reqs = []
    if ncols > int(gp.get("columnCount") or 26):
        reqs.append({"appendDimension": {"sheetId": sid, "dimension": "COLUMNS", "length": ncols - int(gp.get("columnCount") or 26)}})
    if nrows > int(gp.get("rowCount") or 1000):
        reqs.append({"appendDimension": {"sheetId": sid, "dimension": "ROWS", "length": nrows - int(gp.get("rowCount") or 1000)}})
    reqs.append({"unmergeCells": {"range": {"sheetId": sid}}})
    reqs.append({"updateCells": {"range": {"sheetId": sid}, "fields": "userEnteredValue,userEnteredFormat,textFormatRuns"}})
    rows, merges, heads = [], [], 0
    for ri, (r, placed) in enumerate(zip(g["rows"], g["placed"])):
        at = {col: c for col, c in placed}
        values = []
        for col in range(ncols):
            c = at.get(col)
            if c is None:
                values.append({})
                continue
            if c.get("cs", 1) > 1 or c.get("rs", 1) > 1:
                merges.append({"mergeCells": {"range": {"sheetId": sid, "startRowIndex": ri, "endRowIndex": ri + c.get("rs", 1),
                                                        "startColumnIndex": col, "endColumnIndex": col + c.get("cs", 1)}, "mergeType": "MERGE_ALL"}})
            values.append(_sheet_cell(c, g["sides"][id(c)], fonts))
        rows.append({"values": values})
        if heads == ri and (r.get("head") or all(c.get("th") for _, c in placed)):
            heads += 1
    reqs.append({"updateCells": {"start": {"sheetId": sid, "rowIndex": 0, "columnIndex": 0}, "rows": rows,
                                 "fields": "userEnteredValue,userEnteredFormat,textFormatRuns"}})
    reqs += merges
    for dim, sizes in (("COLUMNS", [round(w) for w in g["widths"]]), ("ROWS", [round(r.get("h") or 21) for r in g["rows"]])):
        i = 0
        while i < len(sizes):
            j = i
            while j < len(sizes) and sizes[j] == sizes[i]:
                j += 1
            reqs.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": dim, "startIndex": i, "endIndex": j},
                                                       "properties": {"pixelSize": max(sizes[i], 5)}, "fields": "pixelSize"}})
            i = j
    reqs.append({"updateSheetProperties": {"properties": {"sheetId": sid, "gridProperties": {"frozenRowCount": heads, "hideGridlines": True}},
                                           "fields": "gridProperties.frozenRowCount,gridProperties.hideGridlines"}})
    return {"file": "sheet", "sheetId": sid, "rows": nrows, "cols": ncols, "requests": reqs, "fixes": len(reqs), "fonts": fonts.said(), "left": []}


def _sheet_text(t: dict) -> dict:
    f = {"fontFamily": t["font"], "fontSize": max(1, round(t["size"])), "bold": t["weight"] >= 600, "italic": t["italic"],
         "underline": t["underline"], "strikethrough": t["strike"], "foregroundColor": rgb(t["color"])}
    if t["link"]:
        f["link"] = {"uri": t["link"]}
    return f


def _sheet_cell(c: dict, sides: dict, fonts: Fonts) -> dict:
    paras = [b for b in c.get("flow") or [] if b["t"] == "p"]
    text, runs, al = "", [], "left"
    for k, p in enumerate(paras):
        if k:
            text += "\n"
        al = p["ps"].get("al", al) if not k else al
        for r in p["runs"]:
            if "x" in r:
                runs.append((u16(text), tstyle(r["st"], fonts)))
                text += r["x"]
            elif r.get("br"):
                text += "\n"
    fmt: dict = {"verticalAlignment": {"middle": "MIDDLE", "bottom": "BOTTOM"}.get(c.get("va"), "TOP"),
                 "horizontalAlignment": {"center": "CENTER", "right": "RIGHT"}.get(al, "LEFT"),
                 "wrapStrategy": "OVERFLOW_CELL" if "nowrap" in (c.get("ws") or "") else "WRAP"}
    pad = c.get("pad") or [0, 0, 0, 0]
    fmt["padding"] = {k: round(pad[i]) for i, k in enumerate(("top", "right", "bottom", "left"))}
    if c.get("bg"):
        fmt["backgroundColor"] = rgb(c["bg"])
    borders = {k: _sheet_border(sides.get(k[0])) for k in ("top", "right", "bottom", "left")}
    if any(borders.values()):
        fmt["borders"] = {k: v for k, v in borders.items() if v}
    cell: dict = {}
    if runs:
        # the look most of its text has goes on the cell; the rest as runs
        main = max(runs, key=lambda x: sum(1 for y in runs if y[1] == x[1]))[1]
        fmt["textFormat"] = _sheet_text(main)
        if len({json.dumps(r[1], sort_keys=True) for r in runs}) > 1:
            cell["textFormatRuns"] = [{"startIndex": s, "format": _sheet_text(t)} for s, t in runs]
    n = number(text) if text and "\n" not in text else None
    if n:
        cell["userEnteredValue"] = {"numberValue": n[0]}
        fmt["numberFormat"] = n[1]
        cell.pop("textFormatRuns", None)
    elif text:
        cell["userEnteredValue"] = {"stringValue": text}
    cell["userEnteredFormat"] = fmt
    return cell


# ---------------------------------------------------------------- Google Slides: each slide, everything where it sits
def _size(x, y, w, h, page_id) -> dict:
    return {"pageObjectId": page_id, "size": {"width": {"magnitude": max(1, round(w)), "unit": "EMU"}, "height": {"magnitude": max(1, round(h)), "unit": "EMU"}},
            "transform": {"scaleX": 1, "scaleY": 1, "translateX": round(x), "translateY": round(y), "unit": "EMU"}}


def _fill(c: Optional[str]) -> dict:
    return {"solidFill": {"color": {"rgbColor": rgb(c)}}} if c else {"propertyState": "NOT_RENDERED"}


class Deck:
    def __init__(self, look: dict, page: Tuple[int, int], prefix: str):
        self.look, self.W, self.H, self.prefix = look, page[0], page[1], prefix
        self.fonts, self.images = Fonts(look), Images(data=False)
        self.left: List[str] = []

    def slide(self, n: int, s: dict, at: int) -> Tuple[str, list]:
        k = min(self.W / s["w"], self.H / s["h"])
        ox, oy = (self.W - s["w"] * k) / 2, (self.H - s["h"] * k) / 2
        sid = f"{self.prefix}s{n}"
        reqs = [{"createSlide": {"objectId": sid, "insertionIndex": at, "slideLayoutReference": {"predefinedLayout": "BLANK"}}},
                {"updatePageProperties": {"objectId": sid, "pageProperties": {"pageBackgroundFill": _fill(s["bg"])}, "fields": "pageBackgroundFill"}}]
        place = lambda it: (ox + it["x"] * k, oy + it["y"] * k, it["w"] * k, it["h"] * k)  # noqa: E731
        items = list(s["items"])
        if s.get("bgimg"):
            items.insert(0, {"k": "img", "x": 0, "y": 0, "w": s["w"], "h": s["h"], "src": s["bgimg"], "alt": "background"})
        for i, it in enumerate(items):
            oid = f"{sid}e{i}"
            if it["k"] == "box":
                reqs += self.box(oid, sid, place(it), it, k)
            elif it["k"] == "text":
                reqs += self.text(oid, sid, place(it), it, k)
            elif it["k"] == "img":
                reqs += self.image(oid, sid, place(it), it.get("m") or it)
            elif it["k"] == "line" and it.get("e"):
                x, y, w, _ = place(it)
                hh = max(it["e"]["w"] * k, EMU / 2)
                reqs += self.rect(oid, sid, (x, y, w, hh), it["e"]["c"])
            elif it["k"] == "table":
                reqs += self.table(oid, sid, place(it), it["table"], k)
        return sid, reqs

    def rect(self, oid, sid, geo, color, shape="RECTANGLE", outline=None) -> list:
        props = {"shapeBackgroundFill": _fill(color), "outline": outline or {"propertyState": "NOT_RENDERED"}}
        return [{"createShape": {"objectId": oid, "shapeType": shape, "elementProperties": _size(*geo, sid)}},
                {"updateShapeProperties": {"objectId": oid, "shapeProperties": props, "fields": "shapeBackgroundFill,outline"}}]

    def box(self, oid, sid, geo, it, k) -> list:
        e = it.get("b") or {}
        same = len(e) == 4 and len({(v["w"], v["c"], v.get("s")) for v in e.values()}) == 1
        outline = None
        if same:
            v = e["t"]
            outline = {"outlineFill": {"solidFill": {"color": {"rgbColor": rgb(v["c"])}}}, "weight": {"magnitude": max(0.25, round(v["w"] * k / EMU, 2)), "unit": "PT"},
                       "dashStyle": {"DOT": "DOT", "DASH": "DASH"}.get(DASH.get(v.get("s")), "SOLID")}
        reqs = self.rect(oid, sid, geo, it.get("bg"), "ROUND_RECTANGLE" if (it.get("rad") or 0) > 2 else "RECTANGLE", outline)
        if not same:  # a rule on some sides only: a thin bar on each
            x, y, w, h = geo
            for side, v in e.items():
                t = max(v["w"] * k, EMU / 2)
                bar = {"t": (x, y, w, t), "b": (x, y + h - t, w, t), "l": (x, y, t, h), "r": (x + w - t, y, t, h)}[side]
                reqs += self.rect(f"{oid}{side}", sid, bar, v["c"])
        return reqs

    def image(self, oid, sid, geo, m) -> list:
        src = self.images(m)
        if src:
            return [{"createImage": {"objectId": oid, "url": src, "elementProperties": _size(*geo, sid)}}]
        outline = {"outlineFill": {"solidFill": {"color": {"rgbColor": rgb("#dadce0")}}}, "weight": {"magnitude": 1, "unit": "PT"}, "dashStyle": "DASH"}
        return self.rect(oid, sid, geo, "#f1f3f4", outline=outline) + [
            {"insertText": {"objectId": oid, "insertionIndex": 0, "text": placeholder(m)}},
            {"updateTextStyle": {"objectId": oid, "textRange": {"type": "ALL"}, "style": {"fontSize": {"magnitude": 10, "unit": "PT"},
                                 "foregroundColor": {"opaqueColor": {"rgbColor": rgb("#80868b")}}, "italic": True}, "fields": "fontSize,foregroundColor,italic"}},
            {"updateParagraphStyle": {"objectId": oid, "textRange": {"type": "ALL"}, "style": {"alignment": "CENTER"}, "fields": "alignment"}},
            {"updateShapeProperties": {"objectId": oid, "shapeProperties": {"contentAlignment": "MIDDLE"}, "fields": "contentAlignment"}}]

    def styled(self, oid, paras, k, cell=None) -> Tuple[str, list]:
        """The text of some paragraphs and the requests that give it its look: the look most of it has over all of it,
        then each run and paragraph that differs."""
        scale = k / EMU
        where = {"cellLocation": cell} if cell else {}
        text, runs, pspans = "", [], []
        for n, p in enumerate(paras):
            if n:
                text += "\n"
            start = u16(text)
            for r in p["runs"]:
                if "x" in r:
                    runs.append((u16(text), u16(text) + u16(r["x"]), tstyle(r["st"], self.fonts, scale)))
                    text += r["x"]
                elif r.get("br"):
                    text += "\u000b"
            pspans.append((start, u16(text) + 1, pstyle(p, self.fonts, scale=scale), p.get("li"), n))
        if not text.strip():
            return "", []
        reqs = [{"insertText": {"objectId": oid, **where, "insertionIndex": 0, "text": text}}]
        weight = {}
        for s, e, t in runs:
            key = json.dumps(t, sort_keys=True)
            weight[key] = weight.get(key, 0) + e - s
        main = json.loads(max(weight, key=weight.get))
        st, names = _text_request(main, "opaqueColor")
        reqs.append({"updateTextStyle": {"objectId": oid, **where, "textRange": {"type": "ALL"}, "style": st, "fields": names}})
        for s, e, t in runs:
            diff = _text_diff(t, main)
            if diff:
                st, names = _text_request(diff, "opaqueColor")
                reqs.append({"updateTextStyle": {"objectId": oid, **where, "textRange": {"type": "FIXED_RANGE", "startIndex": s, "endIndex": e},
                                                 "style": st, "fields": names}})
        end = u16(text)
        for s, e, d, li, n in pspans:
            st = {"alignment": d["align"], "lineSpacing": d["line"]}
            names = ["alignment", "lineSpacing"]
            if n:
                st["spaceAbove"] = {"magnitude": d["above"], "unit": "PT"}
                names.append("spaceAbove")
            if li or d["start"]:
                st["indentStart"] = {"magnitude": d["start"], "unit": "PT"}
                st["indentFirstLine"] = {"magnitude": d["first"], "unit": "PT"}
                names += ["indentStart", "indentFirstLine"]
            reqs.append({"updateParagraphStyle": {"objectId": oid, **where, "textRange": {"type": "FIXED_RANGE", "startIndex": s, "endIndex": min(e, end)},
                                                  "style": st, "fields": ",".join(names)}})
        i = 0
        while i < len(pspans):  # bullets: one request for each run of list items of one list
            li = pspans[i][3]
            if not li:
                i += 1
                continue
            j = i
            while j + 1 < len(pspans) and pspans[j + 1][3] and pspans[j + 1][3]["list"] == li["list"]:
                j += 1
            reqs.append({"createParagraphBullets": {"objectId": oid, **where, "textRange": {"type": "FIXED_RANGE", "startIndex": pspans[i][0], "endIndex": min(pspans[j][1], end)},
                                                    "bulletPreset": BULLETS.get(li.get("type"), "BULLET_DISC_CIRCLE_SQUARE")}})
            i = j + 1
        return text, reqs

    def text(self, oid, sid, geo, it, k) -> list:
        x, y, w, h = geo
        al = (it["ps"][0]["ps"].get("al") if it["ps"] else "left") or "left"
        slack = w * 0.03  # a little room, so a font that runs a hair wider there doesn't break a line the page doesn't
        x -= {"left": 0, "center": slack / 2, "right": slack}.get(al, 0)
        _, styled = self.styled(oid, it["ps"], k)
        if not styled:
            return []
        return [{"createShape": {"objectId": oid, "shapeType": "TEXT_BOX", "elementProperties": _size(x - INSET_X, y - INSET_Y, w + slack + 2 * INSET_X, h + 2 * INSET_Y, sid)}},
                {"updateShapeProperties": {"objectId": oid, "shapeProperties": {"contentAlignment": "TOP"}, "fields": "contentAlignment"}}] + styled

    def table(self, oid, sid, geo, t, k) -> list:
        g = grid(t)
        R, C = len(g["rows"]), g["ncols"]
        reqs = [{"createTable": {"objectId": oid, "elementProperties": _size(*geo, sid), "rows": R, "columns": C}}]
        for i, w in enumerate(g["widths"]):
            reqs.append({"updateTableColumnProperties": {"objectId": oid, "columnIndices": [i],
                                                         "tableColumnProperties": {"columnWidth": {"magnitude": max(406400, round(w * k)), "unit": "EMU"}}, "fields": "columnWidth"}})
        for i, r in enumerate(g["rows"]):
            if r.get("h"):
                reqs.append({"updateTableRowProperties": {"objectId": oid, "rowIndices": [i], "tableRowProperties": {"minRowHeight": {"magnitude": round(r["h"] * k), "unit": "EMU"}},
                                                          "fields": "minRowHeight"}})
        reqs.append({"updateTableBorderProperties": {"objectId": oid, "tableRange": {"location": {"rowIndex": 0, "columnIndex": 0}, "rowSpan": R, "columnSpan": C},
                                                     "borderPosition": "ALL", "tableBorderProperties": {"tableBorderFill": {"solidFill": {"color": {"rgbColor": rgb("#ffffff")}, "alpha": 0}}},
                                                     "fields": "tableBorderFill"}})
        for ri, placed in enumerate(g["placed"]):
            for col, c in placed:
                loc = {"rowIndex": ri, "columnIndex": col}
                if c.get("cs", 1) > 1 or c.get("rs", 1) > 1:
                    reqs.append({"mergeTableCells": {"objectId": oid, "tableRange": {"location": loc, "rowSpan": c.get("rs", 1), "columnSpan": c.get("cs", 1)}}})
                d = cstyle(c, g["sides"][id(c)], k / EMU)
                reqs.append({"updateTableCellProperties": {"objectId": oid, "tableRange": {"location": loc, "rowSpan": 1, "columnSpan": 1},
                                                           "tableCellProperties": {"tableCellBackgroundFill": _fill(d["bg"]), "contentAlignment": d["va"]},
                                                           "fields": "tableCellBackgroundFill,contentAlignment"}})
                for side, pos in (("t", "TOP"), ("r", "RIGHT"), ("b", "BOTTOM"), ("l", "LEFT")):
                    w, color, dash = d["b" + side]
                    if w and color:
                        reqs.append({"updateTableBorderProperties": {"objectId": oid, "tableRange": {"location": loc, "rowSpan": 1, "columnSpan": 1}, "borderPosition": pos,
                                                                     "tableBorderProperties": {"tableBorderFill": {"solidFill": {"color": {"rgbColor": rgb(color)}}},
                                                                                               "weight": {"magnitude": w, "unit": "PT"}, "dashStyle": dash},
                                                                     "fields": "tableBorderFill,weight,dashStyle"}})
                _, styled = self.styled(oid, [b for b in c.get("flow") or [] if b["t"] == "p"], k, loc)
                reqs += styled
        return reqs


def deck_match(look: dict, read: dict, changed: Optional[List[int]] = None, prefix: Optional[str] = None) -> dict:
    """The requests that build the page's slides in a Google Slides deck so each looks the same: its background, and
    every box, text, image, rule and table where it sits on the page, scaled to the deck's page size (centered when
    the shapes differ). From a read of the deck: on a deck prep hasn't filled yet every slide there makes way for the
    page's; afterwards only the slides that changed (`changed`, numbered from 1) are rebuilt, in their place."""
    slides = look.get("slides") or []
    if not slides:
        raise PrepError("there are no slides on this page")
    size = read.get("pageSize") or {}
    W, H = int(_mag(size.get("width"), 9144000) or 9144000), int(_mag(size.get("height"), 5143500) or 5143500)
    if (size.get("width") or {}).get("unit") == "PT":
        W, H = W * EMU, H * EMU
    there = [s.get("objectId") for s in read.get("slides") or [] if s.get("objectId")]
    deck = Deck(look, (W, H), prefix or "pp" + secrets.token_hex(2))
    todo = list(range(1, len(slides) + 1)) if changed is None else sorted(n for n in changed if 1 <= n <= len(slides))
    fresh = changed is None
    reqs = []
    for n in todo:
        sid, rs = deck.slide(n, slides[n - 1], n - 1)
        reqs += rs
        if not fresh and n - 1 < len(there):
            reqs.append({"deleteObject": {"objectId": there[n - 1]}})  # its old slide, right after the new one
    # a new deck's own first slide, or a deck that was linked: the page's slides take their place; later, slides there
    # beyond the page's
    gone = there if fresh else there[len(slides):]
    reqs += [{"deleteObject": {"objectId": o}} for o in gone]
    k = min(W / slides[0]["w"], H / slides[0]["h"])
    boxed = abs(W / H - slides[0]["w"] / slides[0]["h"]) > 0.02
    left = ([f"the page's slides are {slides[0]['w']:.0f}×{slides[0]['h']:.0f}; the deck's page has another shape, so they sit centered on it"] if boxed else [])
    if deck.images.missing:
        left.append(f"{len(deck.images.missing)} image(s) couldn't go (Google fetches slide images only from a public address): "
                    + ", ".join(m["name"] for m in deck.images.missing[:5]))
    return {"file": "deck", "revisionId": read.get("revisionId"), "slides": todo, "page": {"width": W, "height": H}, "scale": round(k / EMU, 4),
            "requests": reqs, "fixes": len(reqs), "fonts": deck.fonts.said(), "left": left}
