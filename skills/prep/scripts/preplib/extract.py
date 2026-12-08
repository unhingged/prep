"""Turn an input file into text, keeping its formatting as Markdown.

Formatted inputs (.docx, .html, .doc/.rtf/.odt through macOS textutil, PDFs
through PDFKit) become Markdown: headings, emphasis, lists, tables, links and
figures survive. Plain inputs (.txt, plain-text email) stay plain text.
A PDF no extractor can read returns needs='read-tool'.
"""

from __future__ import annotations

import email
import email.policy
import html
import re
import shutil
import subprocess
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Optional
from xml.etree import ElementTree as ET

from . import pdf_layout
from .store import PrepError

PLAIN = {".txt", ".text", ".rst", ".csv", ".log", ".org", ""}
MARKDOWN = {".md", ".markdown"}
TEXTUTIL = {".doc", ".docx", ".rtf", ".rtfd", ".odt", ".wordml", ".webarchive"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\f", "\n\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip("\n") + "\n"


def extract(path: Path) -> dict:
    """{text, method, format: markdown|text, kind[, layout, figures]}, or
    {needs: 'read-tool', reason} for a PDF nothing could read."""
    path = Path(path).expanduser()
    if not path.exists():
        raise PrepError(f"no such file: {path}")
    suffix = path.suffix.lower()
    res = _extract(path, suffix)
    if res.get("text") is not None:
        res["text"] = normalize(res["text"])
    return res


def _extract(path: Path, suffix: str) -> dict:
    if suffix in MARKDOWN:
        return {"text": path.read_text(encoding="utf-8", errors="replace"), "method": "markdown",
                "format": "markdown", "kind": "md"}
    if suffix in PLAIN:
        return {"text": path.read_text(encoding="utf-8", errors="replace"), "method": "plain",
                "format": "text", "kind": "txt"}
    if suffix == ".pdf":
        return pdf_text(path)
    if suffix == ".eml":
        text, fmt = eml_text(path.read_bytes())
        return {"text": text, "method": "eml", "format": fmt, "kind": "txt"}
    if suffix in (".html", ".htm"):
        return {"text": html_markdown(path.read_text(encoding="utf-8", errors="replace")), "method": "html",
                "format": "markdown", "kind": "html"}
    if suffix == ".docx":
        try:
            return {"text": docx_markdown(path), "method": "docx", "format": "markdown", "kind": "docx"}
        except (zipfile.BadZipFile, KeyError, ET.ParseError):
            pass  # fall through to textutil
    if suffix in TEXTUTIL and shutil.which("textutil"):
        res = subprocess.run(["textutil", "-convert", "html", "-stdout", str(path)], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip():
            return {"text": html_markdown(res.stdout), "method": "textutil", "format": "markdown", "kind": "docx"}
    raise PrepError(f"can't read {suffix or 'this'} files; paste the text instead or convert it to .txt")


def _md_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("*", "\\*")


def _wrap(text: str, mark: str) -> str:
    """**text** with the surrounding spaces kept outside the markers."""
    core = text.strip()
    if not core:
        return text
    lead, trail = text[: len(text) - len(text.lstrip())], text[len(text.rstrip()):]
    return f"{lead}{mark}{core}{mark}{trail}"


# ---------------------------------------------------------------- docx

def _on(rpr, tag: str) -> bool:
    if rpr is None:
        return False
    el = rpr.find(W + tag)
    return el is not None and el.get(W + "val", "true").lower() not in ("0", "false", "none")


class _Docx:
    def __init__(self, zf: zipfile.ZipFile):
        self.links = {}
        try:
            rels = ET.fromstring(zf.read("word/_rels/document.xml.rels"))
            for rel in rels:
                if rel.get("TargetMode") == "External":
                    self.links[rel.get("Id")] = rel.get("Target")
        except KeyError:
            pass
        self.formats = {}  # (numId, ilvl) -> numFmt
        try:
            num = ET.fromstring(zf.read("word/numbering.xml"))
            abstract = {}
            for a in num.findall(W + "abstractNum"):
                abstract[a.get(W + "abstractNumId")] = {
                    lvl.get(W + "ilvl"): (lvl.find(W + "numFmt").get(W + "val") if lvl.find(W + "numFmt") is not None else "bullet")
                    for lvl in a.findall(W + "lvl")}
            for n in num.findall(W + "num"):
                ref = n.find(W + "abstractNumId")
                if ref is not None:
                    for ilvl, fmt in abstract.get(ref.get(W + "val"), {}).items():
                        self.formats[(n.get(W + "numId"), ilvl)] = fmt
        except KeyError:
            pass

    def runs(self, node) -> str:
        """Inline Markdown for a paragraph or cell: emphasis and links kept."""
        pieces: List[tuple] = []  # (text, bold, italic, link)

        def walk(el, link=None):
            for child in el:
                if child.tag == W + "hyperlink":
                    walk(child, self.links.get(child.get(R + "id")))
                elif child.tag == W + "r":
                    rpr = child.find(W + "rPr")
                    text = []
                    for t in child:
                        if t.tag == W + "t":
                            text.append(t.text or "")
                        elif t.tag == W + "tab":
                            text.append(" ")
                        elif t.tag in (W + "br", W + "cr"):
                            text.append("\n")
                    if text:
                        pieces.append(("".join(text), _on(rpr, "b"), _on(rpr, "i"), link))
                elif child.tag not in (W + "pPr", W + "rPr"):
                    walk(child, link)

        walk(node)
        merged: List[list] = []
        for p in pieces:
            if merged and merged[-1][1:] == list(p[1:]):
                merged[-1][0] += p[0]
            else:
                merged.append(list(p))
        out = []
        for text, bold, italic, link in merged:
            t = _md_escape(text)
            if bold:
                t = _wrap(t, "**")
            if italic:
                t = _wrap(t, "*")
            if link and re.match(r"^(https?:|mailto:)", link) and t.strip():
                t = f"[{t.strip()}]({link})"
            out.append(t)
        return "".join(out).strip()

    def paragraph(self, p) -> tuple:
        """(kind, markdown): kind is heading, list or para."""
        text = self.runs(p)
        ppr = p.find(W + "pPr")
        style = ""
        if ppr is not None:
            ps = ppr.find(W + "pStyle")
            if ps is not None:
                style = ps.get(W + "val", "")
            numpr = ppr.find(W + "numPr")
            if numpr is not None and text:
                ilvl = numpr.find(W + "ilvl").get(W + "val", "0") if numpr.find(W + "ilvl") is not None else "0"
                num_id = numpr.find(W + "numId").get(W + "val") if numpr.find(W + "numId") is not None else None
                fmt = self.formats.get((num_id, ilvl), "bullet")
                marker = "1." if fmt not in ("bullet", "none") else "-"
                return "list", "  " * int(ilvl or 0) + f"{marker} {text}"
        m = re.match(r"(?i)^(heading|title|subtitle)\s*(\d?)", style)
        if m and text:
            level = 1 if m.group(1).lower() == "title" else int(m.group(2) or 2)
            return "heading", f"{'#' * min(level, 6)} {text.replace('**', '')}"
        if style.lower().startswith("list") and text:
            return "list", f"- {text}"
        bullet = re.match(r"^[•◦▪‣∙·–]\s+", text)  # bullets typed as text, not Word lists
        if bullet:
            return "list", f"- {text[bullet.end():]}"
        return "para", text

    def table(self, tbl) -> str:
        rows = []
        for tr in tbl.iter(W + "tr"):
            cells = []
            for tc in tr.findall(W + "tc"):
                parts = [self.runs(p) for p in tc.iter(W + "p")]
                cells.append("<br>".join(x for x in parts if x).replace("\n", "<br>").replace("|", "\\|"))
            rows.append(cells)
        if not rows:
            return ""
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
        lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
        return "\n".join(lines)


def docx_markdown(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        doc = _Docx(zf)
        root = ET.fromstring(zf.read("word/document.xml"))
    body = root.find(W + "body")
    if body is None:
        return ""
    blocks: List[tuple] = []
    for child in body:
        if child.tag == W + "p":
            kind, text = doc.paragraph(child)
            if text:
                blocks.append((kind, text))
        elif child.tag == W + "tbl":
            t = doc.table(child)
            if t:
                blocks.append(("table", t))
    out = []
    for i, (kind, text) in enumerate(blocks):
        if i:
            tight = kind == "list" and blocks[i - 1][0] == "list"
            out.append("\n" if tight else "\n\n")
        out.append(text)
    return "".join(out)


# ---------------------------------------------------------------- html

class _Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag: str, attrs: dict):
        self.tag, self.attrs, self.children = tag, attrs, []


class _Tree(HTMLParser):
    VOID = {"br", "img", "hr", "meta", "link", "input", "col", "source", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", {})
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = _Node(tag, dict(attrs))
        self.stack[-1].children.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].children.append(data)


SKIP = {"script", "style", "head", "title", "noscript", "template", "svg"}
BLOCK = {"p", "div", "section", "article", "header", "footer", "main", "aside", "nav", "body", "html", "root",
         "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "table", "blockquote", "pre", "hr", "figure",
         "figcaption", "dl", "dt", "dd", "form", "fieldset", "address", "center"}


def _inline_html(node) -> str:
    if isinstance(node, str):
        return _md_escape(re.sub(r"\s+", " ", node))
    if node.tag in SKIP:
        return ""
    if node.tag == "br":
        return "\n"
    inner = "".join(_inline_html(c) for c in node.children)
    if node.tag in ("strong", "b"):
        return _wrap(inner, "**")
    if node.tag in ("em", "i"):
        return _wrap(inner, "*")
    if node.tag == "code":
        return f"`{inner.strip()}`" if inner.strip() else inner
    if node.tag == "a":
        href = node.attrs.get("href") or ""
        if re.match(r"^(https?:|mailto:)", href) and inner.strip():
            return f"[{inner.strip()}]({href})"
    if node.tag == "img":
        return ""
    return inner


def _clean_inline(text: str) -> str:
    lines = [re.sub(r" {2,}", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def _blocks_html(node, out: List[str], ol: Optional[List[int]] = None) -> None:
    run: List[str] = []

    def flush():
        text = _clean_inline("".join(run))
        if text:
            out.append(text)
        run.clear()

    for c in node.children:
        if isinstance(c, str) or c.tag not in BLOCK:
            if not isinstance(c, str) and c.tag in SKIP:
                continue
            run.append(_inline_html(c))
            continue
        flush()
        tag = c.tag
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            text = _clean_inline(_inline_html(c)).replace("\n", " ").replace("**", "")
            if text:
                out.append("#" * int(tag[1]) + " " + text)
        elif tag in ("ul", "ol"):
            items = []
            n = 0
            for li in c.children:
                if isinstance(li, str) or li.tag != "li":
                    continue
                n += 1
                inner: List[str] = []
                _blocks_html(li, inner)
                text = " ".join(x.replace("\n", " ") for x in inner).strip()
                if text:
                    items.append((f"{n}." if tag == "ol" else "-") + " " + text)
            if items:
                out.append("\n".join(items))
        elif tag == "table":
            rows = []
            for tr in _find(c, "tr"):
                cells = [_clean_inline(_inline_html(td)).replace("\n", "<br>").replace("|", "\\|")
                         for td in tr.children if not isinstance(td, str) and td.tag in ("td", "th")]
                if cells:
                    rows.append(cells)
            if rows:
                width = max(len(r) for r in rows)
                rows = [r + [""] * (width - len(r)) for r in rows]
                out.append("\n".join(["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
                                     + ["| " + " | ".join(r) + " |" for r in rows[1:]]))
        elif tag == "blockquote":
            inner = []
            _blocks_html(c, inner)
            if inner:
                out.append("\n".join("> " + line for b in inner for line in b.split("\n")))
        elif tag == "pre":
            text = "".join(x if isinstance(x, str) else _text(x) for x in c.children).strip("\n")
            out.append("```\n" + text + "\n```")
        elif tag == "hr":
            out.append("---")
        else:
            _blocks_html(c, out)
    flush()


def _find(node, tag):
    for c in node.children:
        if isinstance(c, str):
            continue
        if c.tag == tag:
            yield c
        elif c.tag not in ("table",):
            yield from _find(c, tag)


def _text(node) -> str:
    return "".join(c if isinstance(c, str) else _text(c) for c in node.children)


def html_markdown(markup: str) -> str:
    tree = _Tree()
    tree.feed(markup)
    out: List[str] = []
    _blocks_html(tree.root, out)
    return "\n\n".join(out)


def eml_text(raw: bytes) -> tuple:
    """(text, format): a plain body stays text, an HTML-only body becomes Markdown."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    head = [f"{h}: {msg[h]}" for h in ("From", "To", "Cc", "Date", "Subject") if msg[h]]
    body = msg.get_body(preferencelist=("plain", "html"))
    text, fmt = "", "text"
    if body is not None:
        if body.get_content_charset() is None:  # no charset said: UTF-8 (what mail clients write today), else Latin-1
            data = body.get_payload(decode=True) or b""
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = data.decode("latin-1")
        else:
            text = body.get_content()
        if body.get_content_type() == "text/html":
            text, fmt = html_markdown(text), "markdown"
    return "\n".join(head) + "\n\n" + text, fmt


# ---------------------------------------------------------------- pdf

LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl", "￼": ""}
# PDFKit through JavaScript for Automation: on every Mac, nothing to install
PDFKIT_JXA = """ObjC.import("PDFKit");
function run(argv) {
  const d = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  if (!d || d.isNil()) return "";
  const pages = [];
  for (let i = 0; i < d.pageCount; i++) {
    const s = d.pageAtIndex(i).string;
    pages.push(s && !s.isNil() ? ObjC.unwrap(s) : "");
  }
  return pages.join("\\f");
}"""


def pdf_text(path: Path) -> dict:
    """The layout path first (Markdown with headings, lists, tables, figures
    and a map back to the page); then plain text extractors, with running
    headers and footers removed and wrapped lines rejoined."""
    pages = pdf_layout.read_pages(path)
    if pages and any(p["lines"] for p in pages):
        md, layout, figures = pdf_layout.to_markdown(pages)
        if md.strip():
            return {"text": md, "method": "pdfkit-layout", "format": "markdown", "kind": "pdf",
                    "layout": layout, "figures": figures}
    tries = [("pdftotext", _pdftotext), ("pypdf", _pypdf), ("pdfkit", _pdfkit)]
    for method, fn in tries:
        raw = fn(path)
        if raw and raw.strip():
            return {"text": reflow(strip_running(raw)), "method": method, "format": "text", "kind": "pdf"}
    return {"needs": "read-tool",
            "reason": "no PDF text extractor worked here (pdftotext, pypdf, PDFKit); read the PDF with the Read tool"}


def _pdftotext(path: Path) -> Optional[str]:
    if not shutil.which("pdftotext"):
        return None
    res = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, text=True)
    return res.stdout if res.returncode == 0 else None


def _pypdf(path: Path) -> Optional[str]:
    try:
        import pypdf  # type: ignore
    except ImportError:
        return None
    try:
        reader = pypdf.PdfReader(str(path))
        return "\f".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        return None


def _pdfkit(path: Path) -> Optional[str]:
    if not shutil.which("osascript"):
        return None
    try:
        res = subprocess.run(["osascript", "-l", "JavaScript", "-e", PDFKIT_JXA, str(path)],
                             capture_output=True, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return None
    return res.stdout if res.returncode == 0 else None


EDGE = 8  # header and footer lines sit within this many lines of a page's top or bottom


def strip_running(raw: str) -> str:
    """Drop page headers and footers: lines near a page's top or bottom that
    repeat on most pages (digits ignored, so "page 2 / 4" matches "page 3 / 4")."""
    for a, b in LIGATURES.items():
        raw = raw.replace(a, b)
    pages = [[line for line in p.split("\n") if line.strip()] for p in raw.split("\f")]
    if len(pages) < 3:
        return "\n\n".join("\n".join(p) for p in pages)
    key = lambda line: re.sub(r"\d+", "#", line.strip().lower())  # noqa: E731
    edge = lambda p, i: i < EDGE or i >= len(p) - EDGE  # noqa: E731
    seen: dict = {}
    for p in pages:
        for k in {key(line) for i, line in enumerate(p) if edge(p, i)}:
            seen[k] = seen.get(k, 0) + 1
    running = {k for k, n in seen.items() if n >= max(2, (len(pages) + 1) // 2)}
    return "\n\n".join("\n".join(line for i, line in enumerate(p) if not (edge(p, i) and key(line) in running))
                       for p in pages)


def reflow(text: str) -> str:
    """Rejoin lines a PDF wrapped at its column width. A line is joined to
    the next when it is nearly full width and stops mid-sentence; short
    lines, sentence ends, headings and bullets keep their breaks."""
    lines = text.split("\n")
    lengths = sorted(len(line.strip()) for line in lines if line.strip())
    if not lengths:
        return text
    width = lengths[int(len(lengths) * 0.9)]
    out: List[str] = []
    prev = ""
    for line in lines:
        s = line.strip()
        if (out and prev and s and len(prev) >= 0.7 * width and not re.search(r"[.!?:;]$", prev)
                and not re.match(r"([-•*–]|\d+[.)])\s", s)):
            out[-1] = out[-1].rstrip() + " " + s
        else:
            out.append(line)
        prev = s
    return "\n".join(out)
