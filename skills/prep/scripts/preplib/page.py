"""Page mode: review a designed HTML document in place.

The document keeps its own look. Every block gets an id on its tag
(data-prep="e07"), the window shows the page with those ids, and the user
turns blocks off or leaves a comment on them, all in one window. Claude
reworks the commented blocks (`prep.py rework`), the next round shows the
changes in place, and `assemble` writes the same HTML without the blocks
that are off, printed to PDF when the input was one.

Ids are inserted into the start tags and nothing else in the file changes,
so the output is the author's HTML byte for byte outside the edits.
"""

from __future__ import annotations

import base64
import difflib
import html as htmllib
import json
import mimetypes
import re
import secrets
from html.parser import HTMLParser
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote

from . import store
from .store import PrepError

ATTR = "data-prep"
UI = Path(__file__).resolve().parents[2] / "ui"

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
SKIP = {"head", "script", "style", "template", "noscript", "title", "textarea", "select", "button", "input"}
INLINE = {"a", "abbr", "b", "bdi", "bdo", "br", "cite", "code", "data", "dfn", "em", "font", "i", "img", "kbd",
          "label", "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "u", "var", "wbr",
          "del", "ins"}
# nothing inside these gets an id of its own
LEAF = {"h1": "heading", "h2": "heading", "h3": "heading", "h4": "heading", "h5": "heading", "h6": "heading",
        "p": "paragraph", "pre": "code", "figcaption": "caption", "caption": "caption", "dt": "term",
        "dd": "definition", "tr": "row", "img": "image", "svg": "graphic", "canvas": "graphic", "video": "media",
        "picture": "image"}
GROUP = {"table": "table", "ul": "list", "ol": "list", "dl": "list", "figure": "figure", "blockquote": "quote",
         "section": "section", "article": "section", "aside": "aside", "header": "header", "footer": "footer",
         "nav": "navigation", "main": "main", "div": "block", "details": "block", "address": "block"}
ALWAYS = {"table", "figure"}  # an id even with a single part inside
TRANSPARENT = {"html", "body", "thead", "tbody", "tfoot", "colgroup", "form", "center"}
CLOSES_P = {"address", "article", "aside", "blockquote", "details", "div", "dl", "fieldset", "figcaption", "figure",
            "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "main", "nav", "ol", "p", "pre",
            "section", "table", "ul"}
NOTE = "note"  # the request id of the note for the whole document


# ---------------------------------------------------------------- parsing

class Node:
    __slots__ = ("tag", "attrs", "start", "open_end", "end", "children", "parent", "text")

    def __init__(self, tag: str, attrs: dict, start: int, open_end: int, parent: Optional["Node"]):
        self.tag, self.attrs, self.start, self.open_end = tag, attrs, start, open_end
        self.end = open_end
        self.children: List[Node] = []
        self.parent = parent
        self.text = False  # has text of its own, outside its child tags


class _Parser(HTMLParser):
    """Builds a light tree with source offsets, closing what HTML closes implicitly."""

    def __init__(self, src: str):
        super().__init__(convert_charrefs=True)
        self.src = src
        self.lines = [0] + [m.end() for m in re.finditer("\n", src)]
        self.root = Node("#root", {}, 0, 0, None)
        self.stack = [self.root]

    def _pos(self) -> int:
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def _open(self, tag, attrs, void):
        start = self._pos()
        raw = self.get_starttag_text() or ""
        self._implied(tag, start)
        node = Node(tag, {k: (v or "") for k, v in attrs}, start, start + len(raw), self.stack[-1])
        self.stack[-1].children.append(node)
        if not void:
            self.stack.append(node)

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, tag in VOID)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, True)

    def handle_endtag(self, tag):
        start = self._pos()
        end = self.src.find(">", start) + 1 or len(self.src)
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                for n in self.stack[i + 1:]:
                    n.end = start
                self.stack[i].end = end
                del self.stack[i:]
                return

    def handle_data(self, data):
        if data.strip():
            self.stack[-1].text = True

    def _close(self, names, stop, at):
        for i in range(len(self.stack) - 1, 0, -1):
            t = self.stack[i].tag
            if t in names:
                for n in self.stack[i:]:
                    n.end = at
                del self.stack[i:]
                return
            if t in stop:
                return

    def _implied(self, tag, at):
        if tag == "li":
            self._close({"li"}, {"ul", "ol", "menu"}, at)
        elif tag in ("dt", "dd"):
            self._close({"dt", "dd"}, {"dl"}, at)
        elif tag == "tr":
            self._close({"tr"}, {"table", "thead", "tbody", "tfoot"}, at)
        elif tag in ("td", "th"):
            self._close({"td", "th"}, {"tr", "table"}, at)
        elif tag in ("thead", "tbody", "tfoot"):
            self._close({"thead", "tbody", "tfoot"}, {"table"}, at)
        if tag in CLOSES_P and self.stack[-1].tag == "p":
            self._close({"p"}, set(), at)

    def finish(self) -> Node:
        self.close()
        for n in self.stack[1:]:
            n.end = len(self.src)
        self.root.end = len(self.src)
        return self.root


def parse(src: str) -> Node:
    p = _Parser(src)
    p.feed(src)
    return p.finish()


def _has_block(n: Node) -> bool:
    return any(c.tag not in INLINE for c in n.children)


def _has_text(n: Node) -> bool:
    return n.text or any(_has_text(c) for c in n.children if c.tag in INLINE)


def _decide(n: Node, marks: Dict[Node, str]) -> int:
    """Marks the blocks under n; returns how many marked blocks sit directly under it."""
    count = 0
    for c in n.children:
        t = c.tag
        if t in SKIP:
            continue
        if t in LEAF:
            marks[c] = LEAF[t]
            count += 1
        elif t == "li":
            marks[c] = "item"
            _decide(c, marks)
            count += 1
        elif t in TRANSPARENT:
            count += _decide(c, marks)
        elif t in INLINE:
            continue
        else:  # a group, or a tag we don't know, read like a div
            kind = GROUP.get(t, "block")
            if not _has_block(c):
                if _has_text(c) or any(x.tag in ("img", "svg") for x in c.children):
                    marks[c] = kind if t not in ("div", "section") else "block"
                    count += 1
                continue
            inner = _decide(c, marks)
            if c.text or inner >= 2 or (t in ALWAYS and inner >= 1):
                marks[c] = kind
                count += 1
            else:
                count += inner
    return count


def scan(src: str) -> Tuple[Node, Dict[Node, str]]:
    root = parse(src)
    marks: Dict[Node, str] = {}
    _decide(root, marks)
    return root, marks


def _attr_span(src: str, n: Node) -> Optional[Tuple[int, int]]:
    m = re.search(r'\s' + ATTR + r'="[^"]*"', src[n.start:n.open_end])
    return (n.start + m.start(), n.start + m.end()) if m else None


def _walk(n: Node):
    for c in n.children:
        yield c
        yield from _walk(c)


def tag(src: str, next_id: int = 1) -> Tuple[str, int]:
    """Gives every block an id; keeps ids already there, renumbers duplicates and
    drops ids from tags that are no longer blocks. Returns (html, next free number)."""
    root, marks = scan(src)
    edits: List[Tuple[int, int, str]] = []
    seen = set()
    for n in sorted(marks, key=lambda x: x.start):
        old = n.attrs.get(ATTR)
        if old and old not in seen and re.fullmatch(r"e\d+", old):
            seen.add(old)
            next_id = max(next_id, int(old[1:]) + 1)
    taken = set()
    for n in sorted(marks, key=lambda x: x.start):
        old = n.attrs.get(ATTR)
        if old and re.fullmatch(r"e\d+", old) and old not in taken:
            taken.add(old)
            continue
        eid = f"e{next_id:02d}"
        next_id += 1
        taken.add(eid)
        span = _attr_span(src, n)
        if span:
            edits.append((span[0], span[1], f' {ATTR}="{eid}"'))
        else:
            raw = src[n.start:n.open_end]
            at = n.open_end - (2 if raw.endswith("/>") else 1)
            edits.append((at, at, f' {ATTR}="{eid}"'))
    for n in _walk(root):
        if n not in marks and ATTR in n.attrs:
            span = _attr_span(src, n)
            if span:
                edits.append((span[0], span[1], ""))
    for s, e, rep in sorted(edits, reverse=True):
        src = src[:s] + rep + src[e:]
    return src, next_id


def strip_ids(src: str) -> str:
    root = parse(src)
    spans = [s for s in (_attr_span(src, n) for n in _walk(root) if ATTR in n.attrs) if s]
    for s, e in sorted(spans, reverse=True):
        src = src[:s] + src[e:]
    return src


_GONE = re.compile(r"<(script|style|svg|template|head)\b.*?</\1\s*>", re.S | re.I)


def text_of(fragment: str) -> str:
    flat = re.sub(r"<[^>]+>", " ", _GONE.sub(" ", fragment))
    return " ".join(htmllib.unescape(flat).split())


def preview(text: str, n: int = 90) -> str:
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


def elements(src: str) -> List[dict]:
    """The blocks in document order: id, kind, first class, parent block, depth, text."""
    _, marks = scan(src)
    out = []
    for n in sorted(marks, key=lambda x: x.start):
        eid = n.attrs.get(ATTR)
        if not eid:
            continue
        up, depth, parent = n.parent, 0, None
        while up is not None:
            if up in marks and up.attrs.get(ATTR):
                parent = parent or up.attrs[ATTR]
                depth += 1
            up = up.parent
        cls = (n.attrs.get("class") or "").split()
        out.append({"id": eid, "kind": marks[n], "tag": n.tag, "cls": cls[0] if cls else "", "parent": parent,
                    "depth": depth, "text": text_of(src[n.start:n.end]), "start": n.start, "end": n.end})
    return out


def _find(src: str, eid: str) -> Tuple[Node, Dict[Node, str]]:
    root, marks = scan(src)
    for n in marks:
        if n.attrs.get(ATTR) == eid:
            return n, marks
    raise PrepError(f"no element {eid} on the page")


def outer(src: str, eid: str) -> str:
    """The element's HTML as it stands, ids included."""
    node, _ = _find(src, eid)
    return src[node.start:node.end]


# ---------------------------------------------------------------- edits

def replace(src: str, eid: str, new: str) -> str:
    """Puts `new` (one element) where element eid is. The root takes the id; ids
    inside it survive only if they were inside the old element."""
    node, marks = _find(src, eid)
    new = new.strip()
    frag = parse(new)
    tops = frag.children
    if frag.text or len(tops) != 1:
        up = node.parent
        while up is not None and not (up in marks and up.attrs.get(ATTR)):
            up = up.parent
        hint = f"rework its parent {up.attrs[ATTR]} instead" if up is not None else "keep it in one element"
        raise PrepError(f"send exactly one element, the new version of {eid}; to turn it into several, {hint}")
    old_ids = {x.attrs[ATTR] for x in _walk(node) if ATTR in x.attrs}
    top = tops[0]
    edits: List[Tuple[int, int, str]] = []
    span = _attr_span(new, top)
    if span:
        edits.append((span[0], span[1], f' {ATTR}="{eid}"'))
    else:
        raw = new[top.start:top.open_end]
        at = top.open_end - (2 if raw.endswith("/>") else 1)
        edits.append((at, at, f' {ATTR}="{eid}"'))
    kept = set()
    for x in _walk(top):
        v = x.attrs.get(ATTR)
        if v is None:
            continue
        if v not in old_ids or v == eid or v in kept:
            s = _attr_span(new, x)
            if s:
                edits.append((s[0], s[1], ""))
        else:
            kept.add(v)
    for s, e, rep in sorted(edits, reverse=True):
        new = new[:s] + rep + new[e:]
    return src[:node.start] + new + src[node.end:]


def _children(marks: Dict[Node, str]) -> Dict[Node, List[Node]]:
    kids: Dict[Node, List[Node]] = {n: [] for n in marks}
    for n in marks:
        up = n.parent
        while up is not None and up not in marks:
            up = up.parent
        if up is not None:
            kids[up].append(n)
    return kids


def without(src: str, off) -> str:
    """The page without the blocks that are off. A group whose parts are all off
    goes too (a table counts its data rows, not its header)."""
    off = set(off)
    _, marks = scan(src)
    kids = _children(marks)
    memo: Dict[Node, bool] = {}

    def gone(n: Node) -> bool:
        if n in memo:
            return memo[n]
        res = n.attrs.get(ATTR) in off
        if not res and kids[n] and marks[n] != "item" and not n.text:
            parts = kids[n]
            if n.tag == "table":
                data = [k for k in parts if k.tag == "tr" and any(c.tag == "td" for c in k.children)]
                parts = data or parts
            res = all(gone(k) for k in parts)
        memo[n] = res
        return res

    spans = sorted((n.start, n.end) for n in marks if gone(n))
    outer: List[Tuple[int, int]] = []
    for s, e in spans:
        if outer and s < outer[-1][1]:
            continue
        outer.append((s, e))
    for s, e in reversed(outer):
        ls = src.rfind("\n", 0, s) + 1
        if src[ls:s].strip() == "":
            le = src.find("\n", e)
            le = len(src) if le == -1 else le
            if src[e:le].strip() == "":
                s, e = ls, min(le + 1, len(src))
        src = src[:s] + src[e:]
    return src


# ---------------------------------------------------------------- source and session

def designed(src: str) -> bool:
    """HTML with its own styling: worth reviewing as a page, not as text."""
    return bool(re.search(r"<style\b|<link\b[^>]*stylesheet", src, re.I))


def html_source(path: Path) -> Optional[Path]:
    """The HTML a document was built from: the file itself for HTML, or for a PDF
    an HTML of the same name next to it or in a build/ or html/ folder."""
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        try:
            return path if designed(path.read_text(encoding="utf-8", errors="replace")) else None
        except OSError:
            return None
    if suffix != ".pdf":
        return None
    for folder in (path.parent, path.parent / "build", path.parent / "html", path.parent.parent / "build"):
        for ext in (".html", ".htm"):
            cand = folder / (path.stem + ext)
            if cand.exists():
                return cand
    return None


def new_state(next_id: int) -> dict:
    return {"round": 1, "next_id": next_id, "off": [], "requests": [], "changed": {}, "replies": {},
            "restored": [], "history": []}


def path(sid: str) -> Path:
    return store.session_dir(sid) / "page.html"


def load(sid: str) -> str:
    try:
        return path(sid).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise PrepError(f"session {sid} has no page") from None


def save(sid: str, src: str) -> None:
    store.write_text(path(sid), src)


def _draft_path(sid: str, rnd: int) -> Path:
    return store.session_dir(sid) / f"draft-{int(rnd)}.json"


# ---------------------------------------------------------------- files attached to comments, for Claude to look at

ATTACH_MAX = 25 * 1024 * 1024
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}  # previewed in the window; anything else downloads
SEE_ATTACHED = "See the attached reference."


def _attach_dir(sid: str) -> Path:
    return store.session_dir(sid) / "attachments"


def _safe_name(name: str) -> str:
    name = re.sub(r"[^\w.\- ]+", "_", Path(str(name).replace("\\", "/")).name).strip(" ._")[:80]
    return name or "file"


def attachments(sid: str) -> Dict[str, dict]:
    return store.read_json(_attach_dir(sid) / "index.json") or {}


def save_attachment(sid: str, name: str, ctype: str, data: bytes) -> dict:
    """A file the person attached to a comment (a screenshot, a sample, a logo), kept in the session for Claude."""
    if not data:
        raise PrepError("that file is empty")
    if len(data) > ATTACH_MAX:
        raise PrepError("that file is too big: 25 MB at most")
    d = _attach_dir(sid)
    d.mkdir(parents=True, exist_ok=True)
    aid, name = secrets.token_hex(6), _safe_name(name)
    (d / f"{aid}-{name}").write_bytes(data)
    ctype = (ctype or "").split(";")[0].strip().lower()
    if not ctype or ctype == "application/octet-stream":
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    idx = attachments(sid)
    idx[aid] = {"id": aid, "name": name, "type": ctype, "size": len(data)}
    store.write_json(d / "index.json", idx)
    return idx[aid]


def attachment_path(sid: str, aid: str) -> Optional[Path]:
    meta = attachments(sid).get(aid)
    return _attach_dir(sid) / f"{aid}-{meta['name']}" if meta else None


def files_of(sid: str, ids) -> List[dict]:
    """Attached files as Claude gets them: the name, the type and the path to read."""
    idx = attachments(sid)
    return [{"name": idx[i]["name"], "type": idx[i]["type"], "path": str(attachment_path(sid, i))}
            for i in dict.fromkeys(map(str, ids or [])) if i in idx][:20]


def _area(a) -> Optional[dict]:
    """The area of an image a comment is about: fractions of its width and height, from its top left corner."""
    if not isinstance(a, dict):
        return None
    try:
        x, y, w, h = (float(a[k]) for k in ("x", "y", "w", "h"))
    except (KeyError, TypeError, ValueError):
        return None
    if not (0 <= x <= 1 and 0 <= y <= 1 and 0 < w <= 1 and 0 < h <= 1):
        return None
    return {"x": round(x, 3), "y": round(y, 3), "w": round(min(w, 1 - x), 3), "h": round(min(h, 1 - y), 3)}


def _group(g) -> Optional[int]:
    """The number shared by the comments that are one comment on several parts."""
    return g if isinstance(g, int) and not isinstance(g, bool) and g > 0 else None


def save_draft(sid: str, rnd: int, obj: dict) -> None:
    """Marks made in the window but not sent yet, so a closed or expired window loses nothing."""
    keep = {}
    for k in ("off", "restore"):
        keep[k] = [str(x) for x in (obj.get(k) or [])][:2000]
    keep["comments"] = []
    for c in (obj.get("comments") or [])[:2000]:
        if isinstance(c, list) and len(c) == 2 and isinstance(c[1], dict):  # an older draft: [id, {text, quote}]
            c = dict(c[1], id=c[0])
        if not isinstance(c, dict) or not c.get("id"):
            continue
        rng = [c.get("start"), c.get("end")]
        keep["comments"].append({"id": str(c["id"]), "text": str(c.get("text") or "")[:4000], "quote": str(c.get("quote") or "")[:2000],
                                 **({"start": int(rng[0]), "end": int(rng[1])} if all(isinstance(x, int) for x in rng) else {}),
                                 **({"area": _area(c["area"])} if _area(c.get("area")) else {}),
                                 **({"group": _group(c.get("group"))} if _group(c.get("group")) else {}),
                                 **({"remote": c["remote"][:200]} if isinstance(c.get("remote"), str) and c["remote"].strip() else {}),
                                 **({"files": [str(x) for x in c["files"]][:20]} if isinstance(c.get("files"), list) and c["files"] else {})})
    keep["note"] = str(obj.get("note") or "")[:8000]
    keep["note_files"] = [str(x) for x in (obj.get("note_files") or [])][:20]
    for k in ("accepted", "dismissed"):  # what was done with Claude's suggestions
        keep[k] = [str(x) for x in (obj.get(k) or [])][:2000]
    for k in ("ids", "hide", "drawer", "diffs"):
        if isinstance(obj.get(k), bool):
            keep[k] = obj[k]
    store.write_json(_draft_path(sid, rnd), keep)


def load_draft(sid: str, rnd: int) -> Optional[dict]:
    return store.read_json(_draft_path(sid, rnd))


def draft_answer(sess: dict) -> dict:
    """What Send in the window would send for this document now: its unsent marks, as its draft keeps them."""
    d = load_draft(sess["id"], sess["page"]["round"]) or {}
    return {"action": "page", "off": d.get("off", sess["page"]["off"]), "comments": d.get("comments") or [], "restore": d.get("restore") or [],
            "note": d.get("note") or "", "note_files": d.get("note_files") or [], "accepted": d.get("accepted") or [],
            "dismissed": d.get("dismissed") or []}


def draft_counts(sess: dict) -> dict:
    """The unsent marks a card shows: comments (one shared by several parts counts once) and parts off."""
    a = draft_answer(sess)
    cs = [c for c in a["comments"] if isinstance(c, dict) and (c.get("text") or c.get("files"))]
    return {"asks": len({("g", c["group"]) if _group(c.get("group")) else ("n", i) for i, c in enumerate(cs)}), "off": len(a["off"])}


_SLIDE = re.compile(r"""class=["'][^"']*\b(slide|reveal|deck-page)\b""", re.I)
_LANDSCAPE = re.compile(r"@page\s*\{[^}]*size\s*:\s*(?:[^;}]*\blandscape\b|(\d+(?:\.\d+)?)(px|in|mm|cm|pt)\s+(\d+(?:\.\d+)?)\2)", re.I)


def kind_of(sess: dict, src: Optional[str] = None) -> str:
    """What kind of document it is, for where a finished one can go: email, document, presentation, spreadsheet or
    page (a designed page). Told by its source file, and for HTML by its shape: slides, or one table."""
    src = load(sess["id"]) if src is None else src
    ext = Path(sess.get("source_file") or "").suffix.lower()
    if ext in (".pptx", ".key", ".odp"):
        return "presentation"
    if ext in (".xlsx", ".xls", ".ods", ".csv", ".tsv", ".numbers"):
        return "spreadsheet"
    if sess.get("textpage"):
        return "email" if 'class="subj"' in src else "document"
    m = _LANDSCAPE.search(src)
    if len(_SLIDE.findall(src)) >= 3 or (m and (not m.group(1) or float(m.group(1)) > float(m.group(3)))):
        return "presentation"
    els = elements(src)
    parents = {e.get("parent") for e in els}
    leaves = [e for e in els if e["id"] not in parents]
    rows = sum(1 for e in leaves if e["kind"] == "row")
    if rows >= 5 and rows >= 0.6 * len(leaves):
        return "spreadsheet"
    return "page"


def own_files(sess: dict) -> List[dict]:
    """The document's own files, outside prep's data: what a discard that deletes it moves to the Trash."""
    html, src = sess.get("html_file"), sess.get("source_file")
    out = []
    for f, what in ((html, "the document" if html == src or not src else "the HTML it's built from"),
                    (src, "the document" if src == html or not html or not src.lower().endswith(".pdf") else "the PDF made from it")):
        if not f or any(x["path"] == f for x in out) or not Path(f).is_file():
            continue
        try:
            Path(f).resolve().relative_to(store.home().resolve())
            continue  # a copy prep made for itself: part of the review
        except ValueError:
            out.append({"path": f, "what": what})
    return out


def pdf_now(sess: dict, off=None) -> bytes:
    """The document as it stands, without the parts that are off, printed to a PDF: a quick download from the window."""
    from . import output
    src = load(sess["id"])
    keep = {e["id"] for e in elements(src)}
    html = strip_ids(without(src, [i for i in (draft_answer(sess)["off"] if off is None else off) if i in keep]))
    origin = sess.get("html_file") or sess.get("source_file")
    # its own scripts stay off, as in the window (an alert() would hold the printer forever); printed from prep's folder,
    # its images and stylesheets need a pointer back to its own
    head = """<meta http-equiv="Content-Security-Policy" content="script-src 'none'">"""
    if origin:
        head += f'<base href="{Path(origin).resolve().parent.as_uri()}/">'
    html = re.sub(r"(<head\b[^>]*>)", lambda m: m.group(1) + head, html, count=1, flags=re.I) if re.search(r"<head\b", html, re.I) else head + html
    d = store.session_dir(sess["id"])
    store.write_text(d / "download.html", html)
    why = output.print_pdf(d / "download.html", d / "download.pdf", d / ".chrome")
    if why:
        raise PrepError(why)
    return (d / "download.pdf").read_bytes()


def pending(sess: dict) -> List[dict]:
    return list(sess["page"]["requests"])


def _prune(sess: dict, src: str) -> None:
    """Forget marks on ids that are no longer on the page."""
    ids = {e["id"] for e in elements(src)}
    p = sess["page"]
    p["off"] = [i for i in p["off"] if i in ids]
    p["changed"] = {k: v for k, v in p["changed"].items() if k in ids}
    p["replies"] = {k: v for k, v in p["replies"].items() if k in ids}


def apply_answer(sess: dict, ans: dict) -> dict:
    """Records one round from the window: what is off, what goes back to the
    original, and the comments Claude has to work on."""
    sid, p = sess["id"], sess["page"]
    if ans.get("action") == "abandon":  # stop here, write nothing; the session stays, so it can be reopened
        p["requests"] = []
        p["history"].append({"round": p["round"], "abandoned": True})
        sess["state"] = "abandoned"
        _draft_path(sid, p["round"]).unlink(missing_ok=True)
        return {"action": "abandon", "round": p["round"], "off": [], "comments": []}
    if ans.get("action") != "page":
        raise PrepError("unknown answer for a page")
    src = load(sid)
    els = {e["id"]: e for e in elements(src)}

    restored = []
    for eid in ans.get("restore") or []:
        ch = p["changed"].get(eid)
        if ch and eid in els:
            src = replace(src, eid, ch["original"])
            restored.append(eid)
    if restored:
        src, p["next_id"] = tag(src, p["next_id"])
        save(sid, src)
        for eid in restored:
            p["changed"].pop(eid, None)
        p["restored"] = sorted(set(p["restored"]) | set(restored))
        els = {e["id"]: e for e in elements(src)}

    before = set(p["off"])
    off = [i for i in dict.fromkeys(ans.get("off") or []) if i in els]
    p["off"] = off
    requests = []
    for c in ans.get("comments") or []:  # several per part are fine: one per selection, plus one on the whole part
        eid, text = c.get("id"), (c.get("text") or "").strip()
        files = files_of(sid, c.get("files"))  # what the person attached to show what they mean
        if eid not in els or not (text or files):
            continue
        if len(text) > 4000:
            raise PrepError("a comment is too long")
        req = {"id": eid, "text": text or SEE_ATTACHED, "quote": (c.get("quote") or "").strip()[:2000], "round": p["round"]}
        if isinstance(c.get("start"), int) and isinstance(c.get("end"), int):
            req.update(start=c["start"], end=c["end"])
        area = _area(c.get("area"))  # a comment on an area of an image
        if area:
            req["area"] = area
        if files:
            req["files"] = files
        if _group(c.get("group")):
            req["group"] = c["group"]
        if isinstance(c.get("remote"), str) and c["remote"].strip():  # a comment from the synced copy, made the person's own
            req["remote"] = c["remote"].strip()[:200]
        requests.append(req)
    shared: Dict[int, List[str]] = {}  # one comment on several parts: each part gets it, with the others named
    for r in requests:
        if "group" in r:
            shared.setdefault(r["group"], []).append(r["id"])
    pos = {e: i for i, e in enumerate(els)}
    for r in requests:
        g = r.pop("group", None)
        others = sorted({i for i in shared.get(g, []) if i != r["id"]}, key=pos.__getitem__)
        if others:
            r["with"] = others
    note, note_files = (ans.get("note") or "").strip(), files_of(sid, ans.get("note_files"))
    if note or note_files:
        note = note or SEE_ATTACHED
        requests.append({"id": NOTE, "text": note[:8000], "quote": "", "round": p["round"], **({"files": note_files} if note_files else {})})
    p["requests"] = requests
    p["replies"] = {}
    sugg, suggested = p.get("suggestions") or [], None
    if sugg:  # an accepted suggestion arrives as an ordinary comment; one dismissed isn't suggested again for the same reason
        accepted, dismissed = set(map(str, ans.get("accepted") or [])), set(map(str, ans.get("dismissed") or []))
        suggested = {"accepted": [x["id"] for x in sugg if x["id"] in accepted],
                     "dismissed": [x["id"] for x in sugg if x["id"] in dismissed and x["id"] not in accepted],
                     "unanswered": [x["id"] for x in sugg if x["id"] not in accepted | dismissed]}
        p.setdefault("declined", []).extend({"id": x["id"], "because": x["because"]} for x in sugg if x["id"] in suggested["dismissed"])
        p["suggestions"] = []
    p["history"].append({"round": p["round"], "off": off, "comments": requests, "restored": restored})
    _draft_path(sid, p["round"]).unlink(missing_ok=True)
    sess["state"] = "rework" if requests else "marked"

    comments = asks(requests, src)
    newly = [i for i in off if i not in before]
    from . import places
    deliver = places.deliver(ans) if not requests else None  # where the person asked the finished document to go
    res = {"action": "rework" if requests else "finish", "round": p["round"], "off": off,
           "newly_off": newly, "back_on": sorted(before - set(off)),
           "restored": restored, "comments": comments}
    gone = [i for i in newly if not _off_above(els, i, set(off))]
    if gone:  # what was just taken out, in full, so Claude can check what still leans on it
        res["removed"] = [{"id": i, "kind": els[i]["kind"], "text": preview(els[i]["text"], 600)} for i in gone]
    if suggested:
        res["suggested"] = suggested
    if deliver:
        res["deliver"] = deliver
    if note:
        res["note"] = note
        if note_files:
            res["note_files"] = note_files
        res["outline"] = outline(sess, src)
    return res


def _off_above(els: dict, eid: str, off: set) -> bool:
    p = els[eid].get("parent")
    while p:
        if p in off:
            return True
        p = els.get(p, {}).get("parent")
    return False


def take_answer(sess: dict) -> Optional[dict]:
    """An answer sent from the shared window and not handed to Claude yet. The window keeps it in the session, so it
    reaches the next `ask` even when none was waiting, or the window's host was restarted in between."""
    res = sess.get("page", {}).pop("undelivered", None)
    if res is not None:
        store.save_session(sess)
    return res


def just_removed(sess: dict) -> List[dict]:
    """The parts the last round turned off, in full: for the desktop app, which reads the round after it was sent."""
    p = sess["page"]
    rounds = [h for h in p["history"] if "off" in h]
    if not rounds:
        return []
    prev, off = set(rounds[-2]["off"]) if len(rounds) > 1 else set(), set(rounds[-1]["off"])
    els = {e["id"]: e for e in elements(load(sess["id"]))}
    return [{"id": i, "kind": els[i]["kind"], "text": preview(els[i]["text"], 600)}
            for i in rounds[-1]["off"] if i not in prev and i in els and not _off_above(els, i, off)]


def suggest(sess: dict, items) -> dict:
    """Claude's suggestions for parts that lean on what the person turned off: a total, a count, a reference.
    The next round shows each one on its part, to accept (it becomes a comment) or dismiss. Nothing changes by itself."""
    p = sess["page"]
    if not isinstance(items, list):
        raise PrepError('suggestions are a JSON list of {"id", "text", "because"}')
    els = {e["id"]: e for e in elements(load(sess["id"]))}
    order = {e: i for i, e in enumerate(els)}
    declined = {(d["id"], tuple(sorted(d["because"]))) for d in p.get("declined", [])}
    out, skipped = {}, []
    for it in items:
        if not isinstance(it, dict):
            raise PrepError('each suggestion is {"id", "text", "because"}')
        eid, text = str(it.get("id") or ""), str(it.get("text") or "").strip()
        if eid not in els:
            raise PrepError(f"there is no part {eid or '(none)'} on this page")
        if eid in p["off"]:
            raise PrepError(f"{eid} is off; suggest only for parts that stay")
        if not text:
            raise PrepError(f"the suggestion for {eid} says nothing")
        if len(text) > 1000:
            raise PrepError(f"the suggestion for {eid} is too long; one or two sentences")
        because = sorted({str(b) for b in (it.get("because") or []) if str(b) in els})
        if (eid, tuple(because)) in declined:
            skipped.append(eid)  # the person dismissed this already
            continue
        out[eid] = {"id": eid, "text": text, "because": because}
    p["suggestions"] = sorted(out.values(), key=lambda x: order[x["id"]])
    if p["suggestions"]:
        sess["state"] = "reviewing"  # back in review, even after Finish: the person answers the suggestions first
    return {"session": sess["id"], "suggestions": [x["id"] for x in p["suggestions"]], "skipped": skipped}


def asks(requests: List[dict], src: str) -> List[dict]:
    """The open comments, one entry per part in document order: its kind, current HTML, and every comment on it
    (each with the words it is about, or the area of an image, or neither for the whole part; one comment the person
    gave several parts at once names the others in `with`)."""
    els = {e["id"]: e for e in elements(src)}
    order = {e: i for i, e in enumerate(els)}
    out: Dict[str, dict] = {}
    for r in requests:
        if r["id"] == NOTE or r["id"] not in els:
            continue
        entry = out.setdefault(r["id"], {"id": r["id"], "kind": els[r["id"]]["kind"], "html": outer(src, r["id"]), "asks": []})
        entry["asks"].append({"comment": r["text"], "quote": r.get("quote", ""), **({"area": r["area"]} if r.get("area") else {}),
                              **({"with": r["with"]} if r.get("with") else {}), **({"files": r["files"]} if r.get("files") else {})})
    return sorted(out.values(), key=lambda x: order[x["id"]])


def rework(sess: dict, eid: str, new: Optional[str], reply: Optional[str]) -> dict:
    """Claude's new version of one element (or no change, with a reply). Comments on parts inside it that the new
    version leaves out are answered by it: parts merged, or put in a new order, in the element around them."""
    sid, p = sess["id"], sess["page"]
    reply = (reply or "").strip() or None
    asked = [r for r in p["requests"] if r["id"] == eid]
    if eid == NOTE:
        if not asked:
            raise PrepError("there is no open note to answer")
        if new:
            raise PrepError("rework the elements the note is about, one by one; then close the note "
                            "with `rework --el note --none --reply …`")
    res: dict = {"el": eid}
    merged: List[dict] = []  # comments on parts this version leaves out: a merge, or a new order, made in the part around them
    if eid != NOTE and new is None:
        if not reply:
            raise PrepError("--none needs a --reply that tells the user why nothing changed")
        _find(load(sid), eid)
        p["replies"][eid] = reply
    elif eid != NOTE:
        src = load(sid)
        node, _ = _find(src, eid)
        old = src[node.start:node.end]
        out = replace(src, eid, new)
        out, p["next_id"] = tag(out, p["next_id"])
        if out == src:
            raise PrepError(f"the new version of {eid} is identical to the current one")
        was = [e["id"] for e in elements(src)]
        before = set(was)
        gone = before - {e["id"] for e in elements(out)}
        merged = [r for r in p["requests"] if r["id"] in gone]
        ch = p["changed"].setdefault(eid, {"original": old, "asked": []})
        ch["asked"] += list(dict.fromkeys(r["text"] for r in asked + merged)) or [r["text"] for r in p["requests"] if r["id"] == NOTE]
        ch["round"] = p["round"]
        ch["reply"] = reply
        save(sid, out)
        _prune(sess, out)
        res["new_ids"] = [e["id"] for e in elements(out) if e["id"] not in before]
        if merged:
            res["answered"] = [i for i in was if any(r["id"] == i for r in merged)]
    elif reply:
        p["replies"][NOTE] = reply
    from . import sync
    for r in asked + merged:  # their comment came from the synced copy: Claude answers on their thread there
        if r.get("remote"):
            sync.queue_reply(sid, r["remote"], f"Changed in prep: {reply}" if new is not None and reply
                             else "Changed in prep." if new is not None else f"Left as it was: {reply}")
    p["requests"] = [r for r in p["requests"] if r["id"] != eid and r not in merged]
    res["left"] = [r["id"] for r in p["requests"]]
    if (asked or merged) and not res["left"] and sync.load(sid).get("auto") and sync.want(sid, "round"):
        res["sync"] = "due"  # the new round goes to the synced copy before the next ask
    if (asked or merged) and not res["left"]:
        p["round"] += 1
        sess["state"] = "reviewing"
    return res


def update(sess: dict, new_html: str, reply: Optional[str] = None, html_file: Optional[Path] = None,
           force: bool = False) -> dict:
    """A new version of the whole document, made at its source (rebuilt by a script, or changed throughout, like code
    highlighting), taken into the same review instead of a new one. Parts that stay the same keep their ids and marks;
    every part that changed, in its words or only its markup, shows as changed (word by word) in the next round."""
    if sess.get("textpage"):
        raise PrepError("update is for a designed HTML page; on a text page, rework the parts")
    sid, p = sess["id"], sess["page"]
    old = load(sid)
    new, next_id = tag(strip_ids(new_html), p["next_id"])
    olds, news = elements(old), elements(new)
    norm = lambda t: " ".join((t or "").split())  # noqa: E731
    key = lambda e: (e["tag"], norm(e["text"]))  # noqa: E731
    keep: Dict[str, str] = {}  # the new version's ids -> the ids the same parts had
    sm = difflib.SequenceMatcher(None, [key(e) for e in olds], [key(e) for e in news], autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            keep.update((b["id"], a["id"]) for a, b in zip(olds[i1:i2], news[j1:j2]))
        elif op == "replace":  # changed where they stand: each paired with the most alike part of its kind
            free = list(news[j1:j2])
            for a in olds[i1:i2]:
                kin = [b for b in free if b["tag"] == a["tag"]]
                if not kin:
                    continue
                alike = lambda b: difflib.SequenceMatcher(None, norm(a["text"]), norm(b["text"])).ratio()  # noqa: E731
                b = max(kin, key=alike)
                alone = len(kin) == 1 and sum(x["tag"] == a["tag"] for x in olds[i1:i2]) == 1  # rewritten through, but unmistakable
                if alone or alike(b) >= 0.35:
                    keep[b["id"]] = a["id"]
                    free.remove(b)
    new = re.sub(r'data-prep="(e\d+)"', lambda m: f'data-prep="{keep.get(m.group(1), m.group(1))}"', new)
    news = elements(new)
    same = lambda a, b: norm(strip_ids(a)) == norm(strip_ids(b))  # noqa: E731
    was = {e["id"]: old[e["start"]:e["end"]] for e in olds}
    now = {e["id"]: new[e["start"]:e["end"]] for e in news}
    # a rework made here, that the new version doesn't have: never undone silently
    undone = [i for i, ch in p["changed"].items() if i in now and i in was and not same(was[i], ch["original"]) and same(now[i], ch["original"])]
    if undone and not force:
        raise PrepError(f"the new version undoes the reworks already made here to {', '.join(undone)}; make those changes "
                        "at the source too and build it again (or pass --force to drop them)")
    containers = {e["parent"] for e in news if e["parent"]}
    asked = {}
    for r in p["requests"]:
        asked.setdefault(r["id"], []).append(r["text"])
    changed = []
    for e in news:
        eid = e["id"]
        if eid in containers or eid not in was or same(now[eid], was[eid]):
            continue  # a container shows through its parts; a new part is simply there
        prev = p["changed"].get(eid)
        p["changed"][eid] = {"original": prev["original"] if prev else was[eid],
                             "asked": (prev["asked"] if prev else []) + (asked.get(eid) or asked.get(NOTE) or []),
                             "round": p["round"], "reply": reply or (prev or {}).get("reply")}
        changed.append(eid)
    ids = set(now)
    p["changed"] = {k: v for k, v in p["changed"].items() if k in ids}
    p["off"] = [i for i in p["off"] if i in ids]
    p["suggestions"] = [x for x in p.get("suggestions", []) if x["id"] in ids]
    p["replies"] = {k: v for k, v in p["replies"].items() if k in ids or k == NOTE}
    leaves = lambda els: {e["id"] for e in els if e["id"] not in {x["parent"] for x in els if x["parent"]}}  # noqa: E731
    res = {"session": sid, "changed": changed, "added": sorted(leaves(news) - set(keep.values()) - set(was)),
           "removed": len(leaves(olds) - ids)}
    if p["requests"]:  # the open comments are answered by this version
        for i in asked:
            if i != NOTE and i not in changed and i in ids:
                p["replies"][i] = reply or "Changed with the whole document."
        if NOTE in asked:
            p["replies"][NOTE] = reply or "Done in a new version of the whole document."
        p["requests"] = []
        p["round"] += 1
        sess["state"] = "reviewing"
    p["next_id"] = next_id
    p["history"].append({"round": p["round"], "updated": True, "changed": changed})
    save(sid, new)
    if html_file is not None:
        if sess.get("source_file") == sess.get("html_file"):
            sess["source_file"] = str(html_file)
        sess["html_file"] = str(html_file)
    res["round"] = p["round"]
    return res


def outline(sess: dict, src: Optional[str] = None) -> List[dict]:
    src = src if src is not None else load(sess["id"])
    p = sess["page"]
    asked = {r["id"] for r in p["requests"]}
    out = []
    for e in elements(src):
        state = "off" if e["id"] in p["off"] else "changed" if e["id"] in p["changed"] else ""
        if e["id"] in asked:
            state = (state + " comment").strip()
        out.append({"id": e["id"], "kind": e["kind"], "depth": e["depth"], "text": preview(e["text"], 70),
                    **({"state": state} if state else {})})
    return out


def tally(sess: dict) -> dict:
    p = sess["page"]
    return {"round": p["round"], "off": len(p["off"]), "changed": len(p["changed"]),
            "open_requests": len(p["requests"])}


def final(sess: dict) -> str:
    return strip_ids(without(load(sess["id"]), sess["page"]["off"]))


def changes_md(sess: dict) -> str:
    sid, p = sess["id"], sess["page"]
    src = load(sid)
    els = {e["id"]: e for e in elements(src)}
    out = [f"# Changes: {sess['title']}", ""]
    outer = [i for i in p["off"] if not any(a in p["off"] for a in _ancestors(els, i))]
    if outer:
        out += ["## Left out", ""]
        out += [f"- {i} ({els[i]['kind']}): {preview(els[i]['text'], 160)}" for i in outer if i in els]
        out.append("")
    if p["changed"]:
        out += ["## Reworked", ""]
        for i, ch in p["changed"].items():
            if i not in els:
                continue
            out.append(f"- {i} ({els[i]['kind']})" + (f", asked: {'; '.join(ch['asked'])}" if ch["asked"] else ""))
            out.append(f"  - before: {preview(text_of(ch['original']), 300)}")
            out.append(f"  - after: {preview(els[i]['text'], 300)}")
        out.append("")
    if p["restored"]:
        out += ["## Back to the original", "", ", ".join(p["restored"]), ""]
    if len(out) == 2:
        out.append("No changes.")
    return "\n".join(out).rstrip() + "\n"


def _ancestors(els: dict, eid: str) -> List[str]:
    out, cur = [], els.get(eid, {}).get("parent")
    while cur:
        out.append(cur)
        cur = els.get(cur, {}).get("parent")
    return out


# ---------------------------------------------------------------- the window

PAGE_RULE = re.compile(r"@page\s*\{((?:[^{}]|\{[^{}]*\})*)\}", re.I)
SIZES = {"a3": ("297mm", "420mm"), "a4": ("210mm", "297mm"), "a5": ("148mm", "210mm"),
         "letter": ("8.5in", "11in"), "legal": ("8.5in", "14in")}


def paper(src: str) -> Optional[dict]:
    """Page size and margins of a print stylesheet (its first plain @page rule)."""
    m = PAGE_RULE.search(src)
    if not m:
        return None
    body = re.sub(r"@[\w-]+\s*\{[^{}]*\}", "", m.group(1))
    decl = dict((k.strip().lower(), v.strip()) for k, v in
                (d.split(":", 1) for d in body.split(";") if ":" in d))
    width, height = "210mm", "297mm"
    size = decl.get("size", "").lower().split()
    named = [s for s in size if s in SIZES]
    lengths = [s for s in size if re.fullmatch(r"[\d.]+(mm|cm|in|pt|px)", s)]
    if named:
        w, h = SIZES[named[0]]
        width, height = (h, w) if "landscape" in size else (w, h)
    elif lengths:
        width = lengths[0]
        height = lengths[1] if len(lengths) > 1 else lengths[0]
    margin = decl.get("margin", "15mm").split()
    top = bottom = left = right = "15mm"
    if margin:
        top = margin[0]
        right = margin[1] if len(margin) > 1 else margin[0]
        bottom = margin[2] if len(margin) > 2 else top
        left = margin[3] if len(margin) > 3 else right
    return {"width": width, "height": height, "top": top, "right": right, "bottom": bottom, "left": left}


def paper_css(pp: Optional[dict]) -> str:
    """A document with a print stylesheet, shown on screen as its paper: a sheet of that width, with its margins."""
    if not pp:
        return ""
    return ("@media screen { html { background: #e9e8e4 !important; } "
            f"body {{ box-sizing: border-box !important; width: {pp['width']} !important; max-width: none !important; "
            f"margin: 28px auto 160px !important; padding: 16mm {pp['right']} 16mm {pp['left']} !important; "
            "box-shadow: 0 1px 3px rgba(0,0,0,.12), 0 10px 36px rgba(0,0,0,.12); } }")


def question(sess: dict, src: str) -> dict:
    p = sess["page"]
    els = elements(src)
    return {
        "session": sess["id"], "title": sess["title"], "round": p["round"], "paper": paper(src),
        "elements": [{k: e[k] for k in ("id", "kind", "cls", "parent", "depth")} | {"text": preview(e["text"], 120)}
                     for e in els],
        "off": p["off"],
        "changed": {k: {"original": v["original"], "asked": v["asked"], "reply": v.get("reply")}
                    for k, v in p["changed"].items()},
        "replies": p["replies"],
        "suggestions": [x for x in p.get("suggestions", []) if x["id"] not in p["off"] and any(e["id"] == x["id"] for e in els)],
        "attachments": attachments(sess["id"]),
        "draft": load_draft(sess["id"], p["round"]),
        "ui_css": (UI / "page-ui.css").read_text(encoding="utf-8"),
    }


def render(src: str, data: dict, script: bool = True) -> Tuple[bytes, str]:
    """The page with the review layer injected; returns (body, script nonce).
    Without the script (the MCP App), only the styles go in; the view brings its own code."""
    nonce = secrets.token_urlsafe(16)
    raw = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    css = (UI / "page.css").read_text(encoding="utf-8") + paper_css(data.get("paper"))
    inject = f'<style id="prep-style">{css}</style>'
    if script:
        inject += (f'<script type="application/json" id="prep-data">{raw}</script>'
                   f'<script nonce="{nonce}">{(UI / "page.js").read_text(encoding="utf-8")}</script>')
    src = re.sub(r"<meta\b[^>]*http-equiv\s*=\s*[\"']?refresh[^>]*>", "", src, flags=re.I)
    at = src.lower().rfind("</body>")
    src = src[:at] + inject + src[at:] if at >= 0 else src + inject
    return src.encode("utf-8"), nonce


IMAGES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
          ".avif": "image/avif", ".svg": "image/svg+xml"}


def inline_images(src: str, base: Path, limit: int = 8_000_000) -> str:
    """The page's own images (<img src="logo.png">) as data: URLs, for a view that can't load files (the desktop app's).
    Only files in the document's folder or below it, only images, and no more than `limit` bytes in all."""
    root, used = base.resolve(), [0]

    def one(m):
        url = htmllib.unescape(m.group(2)).split("#")[0].split("?")[0]
        if not url or re.match(r"[a-z][a-z0-9+.-]*:|//", url, re.I):
            return m.group(0)
        f = (root / unquote(url)).resolve()
        try:
            f.relative_to(root)
        except ValueError:
            return m.group(0)
        ctype = IMAGES.get(f.suffix.lower())
        if not ctype or not f.is_file() or used[0] + f.stat().st_size > limit:
            return m.group(0)
        data = f.read_bytes()
        used[0] += len(data)
        return f"{m.group(1)}data:{ctype};base64,{base64.b64encode(data).decode('ascii')}{m.group(3)}"

    return re.sub(r"""(<img\b[^>]*?\bsrc\s*=\s*["'])([^"']+)(["'])""", one, src, flags=re.I)


def csp(nonce: str) -> str:
    return ("default-src 'none'; "
            f"script-src 'nonce-{nonce}'; style-src 'self' 'unsafe-inline' https:; "
            "img-src 'self' data: blob: https:; font-src 'self' data: https:; media-src data: https:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-src 'none'")


# ---------------------------------------------------------------- sessions, for the CLI and the MCP server

def create_session(src: Path, html_file: Path, title: Optional[str] = None) -> dict:
    """A page session for a designed HTML document (or the PDF built from it)."""
    raw = html_file.read_text(encoding="utf-8", errors="replace")
    tagged, next_id = tag(raw)
    els = elements(tagged)
    if not els:
        raise PrepError("found no blocks to review on this page")
    title = title or src.stem
    sid = store.new_session_id(title)
    text = text_of(raw)
    store.write_text(store.source_path(sid), text)
    save(sid, tagged)
    store.write_text(store.session_dir(sid) / "original.html", tagged)
    sess = {"id": sid, "title": title, "source_file": str(src), "html_file": str(html_file), "method": "html",
            "mode": "page", "format": "html", "kind": "pdf" if src.suffix.lower() == ".pdf" else "html",
            "created": store.now_ts(), "state": "new", "segments": [], "output_base": None, "page": new_state(next_id)}
    store.save_session(sess)
    res = {"session": sid, "title": title, "mode": "page", "html": str(html_file), "elements": len(els),
           "words": len(re.findall(r"\w+", text)), "outline": outline(sess, tagged)}
    if src != html_file:
        res["note"] = "reviewing the HTML this PDF was built from, so the output keeps its design"
        age = src.stat().st_mtime - html_file.stat().st_mtime
        if age > 600:
            res["warning"] = (f"the HTML is {int(age // 60)} minutes older than the PDF; if the PDF was edited "
                              "after it was built, rebuild the HTML first or use --segments")
    return res


def assemble_session(sess: dict, out: Optional[str] = None, copy: bool = True) -> dict:
    """Writes the result (HTML beside its source, the PDF) and the change log."""
    from . import output
    if sess["page"]["requests"]:
        raise PrepError("some comments are still waiting for a rework")
    d = store.session_dir(sess["id"])
    store.write_text(d / "changes.md", changes_md(sess))
    if sess.get("textpage"):
        from . import textpage
        text = textpage.rebuild(sess)
        res = output.write(sess, text, out=out, copy=copy)
        after = text
        if len(text) <= 6000:
            res["text"] = text
    else:
        html = final(sess)
        res = output.write_page(sess, html, out=out, copy=copy)
        after = text_of(html)
    sess["state"] = "done"
    from . import sync
    if sync.load(sess["id"]).get("final") and sync.want(sess["id"], "final"):
        res["sync"] = "final"  # the final version goes to the synced copy too
    res.update(changes=str(d / "changes.md"), tally=tally(sess),
               words_before=len(re.findall(r"\w+", store.load_source(sess["id"]))),
               words_after=len(re.findall(r"\w+", after)))
    return res
