"""The comments inside an Office file: Word (.docx), Excel (.xlsx) and PowerPoint (.pptx).

Google Docs, Sheets and Slides export to these formats with their comments in them, each with the words, the cell or the
slide it is on; so do Word, Excel and PowerPoint files themselves. prep reads them into the shape `prep.py synced` takes,
with ids that stay the same from one export to the next, so a comment read twice is one comment.
"""

from __future__ import annotations

import hashlib
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List

from .store import PrepError

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
W15 = "{http://schemas.microsoft.com/office/word/2012/wordml}"


def read(path: Path) -> List[dict]:
    """The file's comments: [{id, author, at, text, quote, replies, resolved, where}]."""
    ext = path.suffix.lower()
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise PrepError(f"not a Word, Excel or PowerPoint file: {e}") from None
    with z:
        if ext == ".docx":
            return _docx(z)
        if ext == ".xlsx":
            return _xlsx(z)
        if ext == ".pptx":
            return _pptx(z)
    raise PrepError("comments are read from .docx, .xlsx and .pptx files")


def _sid(kind: str, *parts) -> str:
    return f"{kind}:" + hashlib.sha1("␟".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:14]


def _text(el) -> str:
    return " ".join("".join(t.text or "" for t in el.iter() if t.tag.endswith(("}t", "}text"))).split())  # <t> runs, or a plain <text>


def _xml(z: zipfile.ZipFile, name: str):
    try:
        return ET.fromstring(z.read(name))
    except KeyError:
        return None


# ---------------------------------------------------------------- Word
def _docx(z: zipfile.ZipFile) -> List[dict]:
    root = _xml(z, "word/comments.xml")
    if root is None:
        return []
    quotes = _docx_quotes(z.read("word/document.xml").decode("utf-8", "replace"))
    ext = _xml(z, "word/commentsExtended.xml")
    parent_of, done = {}, set()
    if ext is not None:
        for e in ext.iter(W15 + "commentEx"):
            pid = e.get(W15 + "paraId")
            if e.get(W15 + "paraIdParent"):
                parent_of[pid] = e.get(W15 + "paraIdParent")
            if e.get(W15 + "done") == "1":
                done.add(pid)
    items, by_para = [], {}
    for c in root.iter(W + "comment"):
        paras = list(c.iter(W + "p"))
        para = paras[-1].get(W14 + "paraId") if paras else None
        item = {"wid": c.get(W + "id"), "author": c.get(W + "author") or "Someone", "at": c.get(W + "date") or "",
                "text": " ".join(_text(p) for p in paras).strip(), "para": para}
        item["quote"] = quotes.get(item["wid"], "")
        items.append(item)
        if para:
            by_para[para] = item
    out, kept = [], {}
    for it in items:  # a reply names its thread's first comment in commentsExtended.xml
        parent = by_para.get(parent_of.get(it["para"])) if it["para"] in parent_of else None
        if parent is not None and id(parent) in kept:
            kept[id(parent)]["replies"].append({"author": it["author"], "text": it["text"]})
            continue
        rec = {"id": _sid("docx", it["author"], it["at"], it["text"][:80]), "author": it["author"], "at": it["at"], "text": it["text"],
               "quote": it["quote"], "replies": [], "resolved": it["para"] in done, "where": {}}
        kept[id(it)] = rec
        out.append(rec)
    return out


def _docx_quotes(xml: str) -> Dict[str, str]:
    """The words each comment covers: the text between its commentRangeStart and commentRangeEnd."""
    tok = re.compile(r'<w:commentRangeStart\b[^>]*w:id="(\d+)"[^>]*/>|<w:commentRangeEnd\b[^>]*w:id="(\d+)"[^>]*/>'
                     r'|<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:tab\s*/>|</w:p>')
    open_, out = [], {}
    for m in tok.finditer(xml):
        start, end, text = m.group(1), m.group(2), m.group(3)
        if start is not None:
            open_.append(start)
            out.setdefault(start, "")
        elif end is not None:
            if end in open_:
                open_.remove(end)
        else:
            piece = text if text is not None else " "
            piece = re.sub(r"&lt;", "<", re.sub(r"&gt;", ">", re.sub(r"&quot;", '"', re.sub(r"&apos;", "'", piece)))).replace("&amp;", "&")
            for i in open_:
                out[i] += piece
    return {k: " ".join(v.split()) for k, v in out.items()}


# ---------------------------------------------------------------- Excel
def _xlsx(z: zipfile.ZipFile) -> List[dict]:
    out: List[dict] = []
    people = {}
    for name in z.namelist():
        if re.match(r"xl/persons/person\d*\.xml$", name):
            root = _xml(z, name)
            for p in (root.iter() if root is not None else []):
                if p.tag.endswith("}person"):
                    people[p.get("id")] = p.get("displayName") or "Someone"
    threads: Dict[str, dict] = {}
    for name in sorted(n for n in z.namelist() if re.match(r"xl/threadedComments/threadedComment\d*\.xml$", n)):
        sheet = int(re.search(r"(\d*)\.xml$", name).group(1) or 1)
        for c in _xml(z, name).iter():
            if not c.tag.endswith("}threadedComment"):
                continue
            text = _text(c)
            author, at, ref = people.get(c.get("personId"), "Someone"), c.get("dT") or "", c.get("ref") or ""
            if c.get("parentId") and c.get("parentId") in threads:
                threads[c.get("parentId")]["replies"].append({"author": author, "text": text})
                continue
            rec = {"id": _sid("xlsx", sheet, ref, author, at, text[:80]), "author": author, "at": at, "text": text, "quote": "",
                   "replies": [], "resolved": c.get("done") == "1", "where": {"cell": ref, "sheet": sheet}}
            threads[c.get("id")] = rec
            out.append(rec)
    if out:
        return out
    for name in sorted(n for n in z.namelist() if re.match(r"xl/comments\d*\.xml$", n)):  # notes, the older kind
        root = _xml(z, name)
        sheet = int(re.search(r"(\d*)\.xml$", name).group(1) or 1)
        authors = [_text(a) or (a.text or "") for a in root.iter() if a.tag.endswith("}author")]
        for c in root.iter():
            if not c.tag.endswith("}comment"):
                continue
            ref = c.get("ref") or ""
            author = authors[int(c.get("authorId") or 0)] if authors else "Someone"
            text = _text(c)
            out.append({"id": _sid("xlsx", sheet, ref, author, text[:80]), "author": author, "at": "", "text": text, "quote": "",
                        "replies": [], "resolved": False, "where": {"cell": ref, "sheet": sheet}})
    return out


# ---------------------------------------------------------------- PowerPoint
def _pptx(z: zipfile.ZipFile) -> List[dict]:
    names = z.namelist()
    slide_of: Dict[str, int] = {}  # comments file -> its slide's number
    for rel in names:
        m = re.match(r"ppt/slides/_rels/slide(\d+)\.xml\.rels$", rel)
        if not m:
            continue
        for t in re.findall(r'Target="([^"]*comment[^"]*)"', z.read(rel).decode("utf-8", "replace")):
            slide_of["ppt/" + t.replace("../", "")] = int(m.group(1))
    authors = {}
    for name in ("ppt/commentAuthors.xml", "ppt/authors.xml"):
        root = _xml(z, name)
        for a in (root.iter() if root is not None else []):
            if a.tag.endswith("}cmAuthor"):
                authors[a.get("id")] = a.get("name") or "Someone"
            elif a.tag.endswith("}author"):
                authors[a.get("id")] = a.get("name") or "Someone"
    out = []
    for name in sorted(n for n in names if n.startswith("ppt/comments/") and n.endswith(".xml")):
        slide = slide_of.get(name)
        root = _xml(z, name)
        for c in root:
            if not c.tag.endswith("}cm"):
                continue
            author = authors.get(c.get("authorId"), "Someone")
            at = c.get("dt") or c.get("created") or ""
            body = next((x for x in c if x.tag.endswith("}text") or x.tag.endswith("}txBody")), c)
            text = _text(body)
            replies = [{"author": authors.get(r.get("authorId"), "Someone"), "text": _text(r)}
                       for r in c.iter() if r.tag.endswith("}reply")]
            out.append({"id": _sid("pptx", slide, author, at, text[:80]), "author": author, "at": at, "text": text, "quote": "",
                        "replies": replies, "resolved": c.get("status") == "resolved", "where": {"slide": slide} if slide else {}})
    return out
