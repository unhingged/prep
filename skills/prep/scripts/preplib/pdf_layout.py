"""PDF to Markdown that keeps the document's structure, via PDFKit.

A small Swift helper (compiled on first use, macOS only) reads every line with
its font size, weight and position, and cuts page regions out as PNG. This
module turns those lines into Markdown (headings by font size, paragraphs by
line spacing, lists by indent or bullet, tables by column alignment, figures
as images) and remembers where on which page each piece of Markdown came
from, so a segment can be shown exactly as it looks in the PDF.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import List, Optional, Tuple

from . import store

HELPER_SRC = Path(__file__).with_name("pdfkit_helper.swift")
BULLET = re.compile(r"^([•◦▪‣∙·●○■–\-*])\s+")
NUMBERED = re.compile(r"^(\d{1,3}[.)])\s+")
EDGE = 0.1  # running headers and footers sit in the top and bottom tenth of a page


# ---------------------------------------------------------------- the helper

def helper() -> Optional[Path]:
    """The compiled helper, built once per helper version; None off macOS."""
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        return None
    digest = hashlib.sha1(HELPER_SRC.read_bytes()).hexdigest()[:10]
    out = store.home() / "bin" / f"pdfkit-helper-{digest}"
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + f".{os.getpid()}.tmp")
    try:
        res = subprocess.run(["swiftc", "-O", "-o", str(tmp), str(HELPER_SRC)], capture_output=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if res.returncode != 0 or not tmp.exists():
        return None
    os.replace(tmp, out)
    return out


def read_pages(pdf: Path) -> Optional[list]:
    exe = helper()
    if exe is None:
        return None
    try:
        res = subprocess.run([str(exe), "lines", str(pdf)], capture_output=True, timeout=300)
        return json.loads(res.stdout) if res.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return None


def render(pdf: Path, jobs: List[dict]) -> List[str]:
    """Crop page regions to PNG: jobs are {page, x, y, w, h, scale, out}."""
    exe = helper()
    if exe is None or not jobs:
        return []
    try:
        res = subprocess.run([str(exe), "render", str(pdf)], input=json.dumps(jobs).encode(),
                             capture_output=True, timeout=300)
        return json.loads(res.stdout) if res.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return []


# ---------------------------------------------------------------- lines to blocks

def _key(text: str) -> str:
    return re.sub(r"\d+", "#", text.strip().lower())


def _strip_running(pages: list) -> None:
    """Remove lines near a page edge that repeat on most pages."""
    if len(pages) < 2:
        return
    edge = lambda ln, p: ln["y"] < p["h"] * EDGE or ln["y"] + ln["h"] > p["h"] * (1 - EDGE)  # noqa: E731
    seen: Counter = Counter()
    for p in pages:
        seen.update({_key(ln["text"]) for ln in p["lines"] if edge(ln, p)})
    running = {k for k, n in seen.items() if n >= max(2, (len(pages) + 1) // 2)}
    for p in pages:
        p["lines"] = [ln for ln in p["lines"] if not (edge(ln, p) and _key(ln["text"]) in running)]


def _body_size(pages: list) -> float:
    sizes: Counter = Counter()
    for p in pages:
        for ln in p["lines"]:
            sizes[round(ln["size"] * 2) / 2] += len(ln["text"])
    return sizes.most_common(1)[0][0] if sizes else 10.0


def _inline(ln: dict) -> str:
    """The line's text with **bold** and *italic* runs, when only part of it is."""
    runs = [r for r in ln.get("runs") or [] if r["text"]]
    text = _escape(ln["text"])
    if len(runs) < 2 or all(r["bold"] for r in runs) or not any(r["bold"] or r["italic"] for r in runs):
        return text
    out = []
    for r in runs:
        t = _escape(r["text"].replace("\n", " "))
        core = t.strip()
        if core and (r["bold"] or r["italic"]):
            mark = "**" if r["bold"] else "*"
            lead, trail = t[: len(t) - len(t.lstrip())], t[len(t.rstrip()):]
            t = f"{lead}{mark}{core}{mark}{trail}"
        out.append(t)
    return "".join(out).strip()


def _escape(text: str) -> str:
    text = text.replace("￼", "").replace("*", "\\*")
    for a, b in (("ﬀ", "ff"), ("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬃ", "ffi"), ("ﬄ", "ffl")):
        text = text.replace(a, b)
    return text


def _table_at(lines: list, i: int) -> Tuple[Optional[list], int]:
    """A table starting at lines[i]: column starts from a multi-cell line, or
    from cells that sit side by side on one baseline. Returns (rows, next i)."""
    first = lines[i]
    cols = [c["x"] for c in first["cells"]] if len(first["cells"]) > 1 else None
    if cols is None and i + 1 < len(lines):
        nxt = lines[i + 1]
        if abs(nxt["y"] - first["y"]) <= 2 and nxt["x"] > first["x"] + first["w"] + 8:
            cols = [first["x"], nxt["x"]]
    if cols is None:
        return None, i
    size = first["size"]
    cells: List[Tuple[int, dict, dict]] = []  # (column, cell, line)
    bottom = first["y"]
    j = i
    while j < len(lines):
        ln = lines[j]
        if j > i and (ln["y"] - bottom > 2.6 * ln["h"] or abs(ln["size"] - size) > 1.6):
            break
        placed = []
        for c in ln["cells"]:
            col = next((k for k, x in enumerate(cols) if abs(c["x"] - x) <= 6), None)
            limit = cols[col + 1] if col is not None and col + 1 < len(cols) else None
            if col is None or (limit is not None and c["maxX"] > limit + 4):
                placed = None
                break
            placed.append((col, c, ln))
        if placed is None:
            break
        cells += placed
        bottom = max(bottom, ln["y"] + ln["h"])
        j += 1
    # rows: bands of lines separated by a real vertical gap
    rows: List[dict] = []
    band_bottom = None
    for col, c, ln in sorted(cells, key=lambda t: (t[2]["y"], t[1]["x"])):
        if band_bottom is None or ln["y"] - band_bottom > 0.45 * ln["h"]:
            rows.append({})
        rows[-1].setdefault(col, []).append((c, ln))
        band_bottom = max(band_bottom or 0.0, ln["y"] + ln["h"])
    if len(rows) < 2:
        return None, i
    return [{"cols": len(cols), "cells": r} for r in rows], j


def _blocks(pages: list, body: float) -> List[dict]:
    blocks: List[dict] = []
    heading_x = None
    for pi, p in enumerate(pages):
        lines = p["lines"]
        i = 0
        while i < len(lines):
            ln = lines[i]
            ln["page"] = pi
            text = ln["text"].strip()
            if text.replace("￼", "").strip() == "":
                # a figure: from here down to the next line, across the text column
                nxt = lines[i + 1]["y"] if i + 1 < len(lines) else p["h"] * (1 - EDGE)
                xs = [x["x"] for x in lines] or [ln["x"]]
                right = max((x["x"] + x["w"] for x in lines), default=p["w"])
                top = ln["y"] - 4
                blocks.append({"kind": "figure", "page": pi, "rect": [min(xs), top, right - min(xs), max(20, nxt - top - 6)],
                               "lines": [ln]})
                i += 1
                continue
            rows, j = _table_at(lines, i)
            if rows:
                for k in range(i, j):
                    lines[k]["page"] = pi
                blocks.append({"kind": "table", "rows": rows, "page": pi})
                i = j
                continue
            ratio = ln["size"] / body
            if ratio >= 1.15 and ln["thin"]:
                kind = "subtitle"
            elif ratio >= 1.15:
                kind = "heading"
            elif BULLET.match(text) or NUMBERED.match(text):
                kind = "item"
            else:
                kind = "para"
            prev = blocks[-1] if blocks else None
            last = prev["lines"][-1] if prev and prev.get("lines") else None
            joins = (prev is not None and last is not None and last.get("page") == pi
                     and prev["kind"] in (kind, "item") and not (kind == "item" and prev["kind"] == "item")
                     and abs(ln["size"] - last["size"]) <= 0.6
                     and -0.6 * last["h"] <= ln["y"] - (last["y"] + last["h"]) <= max(0.65 * last["h"], 3)
                     and (abs(ln["x"] - prev["x"]) <= 4 or (prev["kind"] == "item" and ln["x"] >= prev["x"])))
            if prev and prev["kind"] == "item" and kind == "para" and joins:
                prev["lines"].append(ln)
            elif joins and prev["kind"] == kind:
                prev["lines"].append(ln)
            else:
                blocks.append({"kind": kind, "lines": [ln], "x": ln["x"], "size": ln["size"], "page": pi})
                if kind == "heading":
                    heading_x = ln["x"]
            if blocks[-1]["kind"] == "para":
                blocks[-1]["heading_x"] = heading_x
            i += 1
    # labels: a short line above a block of smaller text; indented paragraphs: list items
    for k, b in enumerate(blocks):
        if b["kind"] != "para":
            continue
        text = " ".join(x["text"] for x in b["lines"])
        nxt = blocks[k + 1] if k + 1 < len(blocks) else None
        if (len(b["lines"]) == 1 and len(text.split()) <= 4 and not re.search(r"[.!?:;,]$", text)
                and nxt and nxt.get("size") and b["size"] >= nxt["size"] * 1.08):
            b["kind"] = "label"
        elif all(x["bold"] for x in b["lines"]) and len(b["lines"]) == 1 and len(text.split()) <= 10 \
                and not re.search(r"[.!?]$", text):
            b["kind"] = "heading3"
    for k, b in enumerate(blocks):
        hx = b.get("heading_x")
        prev = blocks[k - 1] if k else None
        if (b["kind"] == "para" and hx is not None and 8 <= b["x"] - hx <= 30
                and not (prev and prev["kind"] == "label")):
            b["kind"] = "item"
    return blocks


# ---------------------------------------------------------------- blocks to markdown

class _Writer:
    """Builds the Markdown and records, per source line, where it landed."""

    def __init__(self):
        self.parts: List[str] = []
        self.pos = 0
        self.layout: List[dict] = []

    def put(self, text: str, line: Optional[dict] = None) -> None:
        if line is not None and text:
            self.layout.append({"start": self.pos, "end": self.pos + len(text), "page": line["page"],
                                "x": line["x"], "y": line["y"], "w": line["w"], "h": line["h"]})
        self.parts.append(text)
        self.pos += len(text)

    def lines(self, lines: list, sep: str = " ", fmt=_inline) -> None:
        for n, ln in enumerate(lines):
            if n:
                self.put(sep)
            self.put(fmt(ln), ln)


def to_markdown(pages: list) -> Tuple[str, List[dict], List[dict]]:
    """(markdown, layout, figures). layout maps Markdown ranges to page rects."""
    _strip_running(pages)
    body = _body_size(pages)
    blocks = _blocks(pages, body)
    w = _Writer()
    figures: List[dict] = []
    prev_kind = None
    for b in blocks:
        if w.parts:
            w.put("\n" if b["kind"] == "item" and prev_kind == "item" else "\n\n")
        kind = b["kind"]
        if kind == "heading":
            ratio = b["size"] / body
            level = 1 if ratio >= 2.4 else 2 if ratio >= 1.3 else 3
            w.put("#" * level + " ")
            w.lines(b["lines"])
        elif kind == "heading3":
            w.put("### ")
            w.lines(b["lines"])
        elif kind == "subtitle":
            w.put("*")
            w.lines(b["lines"])
            w.put("*")
        elif kind == "label":
            w.put("**")
            w.lines(b["lines"])
            w.put("**")
        elif kind == "item":
            first = b["lines"][0]
            t = first["text"].strip()
            m = BULLET.match(t) or NUMBERED.match(t)
            marker = (m.group(1) + " ") if m and NUMBERED.match(t) else "- "
            w.put(marker)
            strip_first = dict(first, text=t[m.end():] if m else t, runs=[])
            w.lines([strip_first] + b["lines"][1:])
        elif kind == "figure":
            name = f"p{b['page'] + 1}-{len(figures) + 1}.png"
            figures.append({"name": name, "page": b["page"], "rect": b["rect"]})
            x, y, ww, hh = b["rect"]
            fake = {"page": b["page"], "x": x, "y": y, "w": ww, "h": hh}
            w.put(f"![Figure {len(figures)}](figures/{name})", fake)
        elif kind == "table":
            rows = b["rows"]
            ncol = rows[0]["cols"]
            for r, row in enumerate(rows):
                if r:
                    w.put("\n")
                w.put("|")
                for col in range(ncol):
                    w.put(" ")
                    pieces = row["cells"].get(col, [])
                    for n, (cell, ln) in enumerate(pieces):
                        if n:
                            w.put(" ")
                        text = _escape(cell["text"]).replace("|", "\\|")
                        w.put(text, {"page": ln["page"], "x": cell["x"], "y": ln["y"],
                                     "w": cell["maxX"] - cell["x"], "h": ln["h"]})
                    w.put(" |")
                if r == 0:
                    w.put("\n|" + "---|" * ncol)
        else:
            w.lines(b["lines"])
        prev_kind = kind
    return "".join(w.parts) + "\n", w.layout, figures


# ---------------------------------------------------------------- regions

def regions(layout: List[dict], start: int, end: int, pad: float = 10.0) -> List[dict]:
    """One rectangle per page covering the layout entries within [start, end)."""
    by_page: dict = {}
    for e in layout:
        if e["end"] <= start or e["start"] >= end:
            continue
        r = by_page.setdefault(e["page"], [e["x"], e["y"], e["x"] + e["w"], e["y"] + e["h"]])
        r[0], r[1] = min(r[0], e["x"]), min(r[1], e["y"])
        r[2], r[3] = max(r[2], e["x"] + e["w"]), max(r[3], e["y"] + e["h"])
    return [{"page": p, "x": max(0.0, r[0] - pad), "y": max(0.0, r[1] - pad),
             "w": r[2] - r[0] + 2 * pad, "h": r[3] - r[1] + 2 * pad}
            for p, r in sorted(by_page.items())]
