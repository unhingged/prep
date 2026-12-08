"""Page mode for documents that are not HTML: emails, Markdown, Word files, PDFs without their HTML.

The text becomes a simple page: an email looks like an email (subject, the From and To lines, then the
body), anything else like a clean document. Each block carries the lines it came from (data-k), and the
sections Claude cut, if any, wrap their blocks, so a whole section can be turned off (no label is shown). After the review the text is
rebuilt from the original: blocks left alone come back character for character, reworked ones are
converted from their new HTML, and blocks that are off are left out.
"""

from __future__ import annotations

import base64
import html as htmllib
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import extract, markdown, page, store
from .markdown import HEADING, IMAGE, ITEM, RULE, TABLE_SEP, _cells, _html_inl, _starts_block, inline
from .store import PrepError

HEADER = re.compile(r"^(Subject|From|To|Cc|Bcc|Date|Reply-To|Tárgy|Feladó|Címzett|Másolat|Dátum):[ \t]*(.*)$", re.I)
KEY = re.compile(r'\sdata-k="([^"]+)"')

CSS = """
html { background: #f3f2ef; }
body { margin: 0; color: #1d1d1f; font: 15.5px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; -webkit-font-smoothing: antialiased; }
.sheet { max-width: 720px; margin: 40px auto 140px; background: #fff; border-radius: 14px; padding: 34px 46px 40px;
  box-shadow: 0 1px 2px rgba(0,0,0,.06), 0 10px 34px rgba(0,0,0,.08); }
.sheet.doc { max-width: 780px; padding: 46px 60px 56px; }
.hdr { border-bottom: 1px solid #ececec; padding-bottom: 14px; margin-bottom: 24px; }
.subj { font-size: 23px; line-height: 1.25; margin: 0 0 12px; letter-spacing: -.01em; }
.meta { color: #3a3a3c; font-size: 13.5px; line-height: 1.55; }
.meta span { display: inline-block; min-width: 64px; color: #8e8e93; }
p { margin: 0 0 14px; }
ul, ol { margin: 0 0 14px; padding-left: 24px; }
li { margin: 4px 0; }
h1, h2, h3, h4, h5, h6 { line-height: 1.25; margin: 26px 0 10px; letter-spacing: -.01em; }
h1 { font-size: 28px; } h2 { font-size: 22px; } h3 { font-size: 18px; } h4, h5, h6 { font-size: 16px; }
table { border-collapse: collapse; width: 100%; margin: 0 0 16px; font-size: 14.5px; }
th, td { text-align: left; vertical-align: top; padding: 7px 10px; border-bottom: 1px solid #e5e5ea; }
th { border-bottom: 2px solid #c7c7cc; }
blockquote { margin: 0 0 14px; padding: 2px 0 2px 14px; border-left: 3px solid #d1d1d6; color: #4a4a4f; }
pre { background: #f5f5f7; border-radius: 8px; padding: 10px 12px; overflow-x: auto; font-size: 13.5px; }
code { font-family: ui-monospace, Menlo, monospace; font-size: .92em; }
figure { margin: 0 0 16px; } figure img { display: block; max-width: 100%; border: 1px solid #e5e5ea; border-radius: 8px; }
hr { border: 0; border-top: 1px solid #e5e5ea; margin: 22px 0; }
a { color: #0a66c2; }
"""


# ---------------------------------------------------------------- reading the text into units

def _lines(text: str) -> Tuple[List[str], List[int]]:
    lines = text.split("\n")
    starts, pos = [], 0
    for ln in lines:
        starts.append(pos)
        pos += len(ln) + 1
    return lines, starts


def scan(text: str) -> List[dict]:
    """Units in order, each {k, t, a, b} with a..b offsets into text; lists, tables and quotes have parts."""
    lines, starts = _lines(text)
    end_of = lambda j: starts[j] + len(lines[j])  # noqa: E731
    units: List[dict] = []
    i = 0

    def unit(t, i0, j, **kw):
        u = {"k": str(len(units) + 1), "t": t, "a": starts[i0], "b": end_of(j - 1)}
        u.update(kw)
        units.append(u)
        return u

    # an email's header lines
    while i < len(lines) and HEADER.match(lines[i]):
        m = HEADER.match(lines[i])
        unit("subject" if m.group(1).lower() in ("subject", "tárgy") else "meta", i, i + 1, label=m.group(1), value=m.group(2))
        i += 1
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            unit("code", i, min(j + 1, len(lines)))
            i = j + 1
            continue
        if HEADING.match(line):
            unit("h", i, i + 1)
            i += 1
            continue
        if IMAGE.match(line):
            unit("img", i, i + 1)
            i += 1
            continue
        if RULE.match(line):
            unit("hr", i, i + 1)
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and TABLE_SEP.match(lines[i + 1]):
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                j += 1
            u = unit("table", i, j)
            u["parts"] = [{"a": starts[r], "b": end_of(r), "head": r == i} for r in [i] + list(range(i + 2, j))]
            u["sep"] = [starts[i + 1], end_of(i + 1)]
            i = j
            continue
        if ITEM.match(line):
            j, parts = i, []
            while j < len(lines) and lines[j].strip():
                if ITEM.match(lines[j]):
                    parts.append([j, j + 1])
                elif parts and not _starts_block(lines, j):
                    parts[-1][1] = j + 1
                else:
                    break
                j += 1
            u = unit("list", i, j, ordered=ITEM.match(line).group(2)[0].isdigit())
            u["parts"] = [{"a": starts[x], "b": end_of(y - 1)} for x, y in parts]
            i = j
            continue
        if line.startswith(">"):
            j = i
            while j < len(lines) and lines[j].startswith(">"):
                j += 1
            u = unit("quote", i, j)
            u["parts"] = _quote_parts(lines, starts, i, j)
            i = j
            continue
        j = i
        while j < len(lines) and lines[j].strip() and (j == i or not _starts_block(lines, j)):
            j += 1
        unit("p", i, j)
        i = j
    for u in units:
        for n, p in enumerate(u.get("parts", []), 1):
            p["k"] = f"{u['k']}.{n}"
    return units


def _quote_parts(lines, starts, i, j) -> List[dict]:
    """The paragraphs of a quoted message, split at its own blank lines (">" alone)."""
    parts, cur = [], None
    for r in range(i, j):
        if lines[r][1:].strip():
            if cur is None:
                cur = [r, r + 1]
            else:
                cur[1] = r + 1
        elif cur is not None:
            parts.append(cur)
            cur = None
    if cur is not None:
        parts.append(cur)
    return [{"a": starts[x], "b": starts[y - 1] + len(lines[y - 1])} for x, y in parts]


# ---------------------------------------------------------------- the page

def _inl(s: str) -> str:
    return _html_inl(inline(s))


def _para(raw: str) -> str:
    return "<br>".join(_inl(ln.strip()) for ln in raw.split("\n"))


def _unit_html(u: dict, text: str, image_src) -> str:
    raw = text[u["a"]:u["b"]]
    k = u["k"]
    t = u["t"]
    if t == "subject":
        return f'<h1 class="subj" data-k="{k}">{_inl(u["value"])}</h1>'
    if t == "meta":
        return f'<div class="meta" data-k="{k}"><span>{htmllib.escape(u["label"])}</span>{_inl(u["value"])}</div>'
    if t == "h":
        m = HEADING.match(raw)
        n = len(m.group(1))
        return f'<h{n} data-k="{k}">{_inl(m.group(2).strip())}</h{n}>'
    if t == "img":
        m = IMAGE.match(raw)
        return f'<figure data-k="{k}"><img src="{htmllib.escape(image_src(m.group(2)))}" alt="{htmllib.escape(m.group(1))}"></figure>'
    if t == "hr":
        return f'<hr data-k="{k}">'
    if t == "code":
        body = "\n".join(raw.split("\n")[1:-1] if raw.rstrip().endswith("```") else raw.split("\n")[1:])
        return f'<pre data-k="{k}"><code>{htmllib.escape(body)}</code></pre>'
    if t == "table":
        rows = []
        for p in u["parts"]:
            tag = "th" if p.get("head") else "td"
            cells = "".join(f"<{tag}>{_inl(c)}</{tag}>" for c in _cells(text[p["a"]:p["b"]]))
            rows.append(f'<tr data-k="{p["k"]}">{cells}</tr>')
        return f'<table data-k="{k}"><thead>{rows[0]}</thead><tbody>{"".join(rows[1:])}</tbody></table>'
    if t == "list":
        tag = "ol" if u["ordered"] else "ul"
        items = []
        for p in u["parts"]:
            first, *rest = text[p["a"]:p["b"]].split("\n")
            body = "<br>".join([_inl(ITEM.match(first).group(3))] + [_inl(r.strip()) for r in rest])
            items.append(f'<li data-k="{p["k"]}">{body}</li>')
        start = ITEM.match(raw.split("\n")[0]).group(2)
        attr = f' start="{int(start[:-1])}"' if u["ordered"] and start[:-1].isdigit() and int(start[:-1]) != 1 else ""
        return f'<{tag} data-k="{k}"{attr}>{"".join(items)}</{tag}>'
    if t == "quote":
        inner = "".join(f'<p data-k="{p["k"]}">{_para(chr(10).join(ln[1:].lstrip() for ln in text[p["a"]:p["b"]].split(chr(10))))}</p>'
                        for p in u["parts"])
        return f'<blockquote data-k="{k}">{inner}</blockquote>'
    return f'<p data-k="{k}">{_para(raw)}</p>'


def build(text: str, title: str, segs: Optional[List[dict]] = None, figures: Optional[Path] = None) -> Tuple[str, List[dict]]:
    """The page for a text, and its units. segs: top-level segments with absolute start/end, title, brief."""
    units = scan(text)

    def image_src(src: str) -> str:
        if figures is not None and src.startswith("figures/"):
            f = figures / src[len("figures/"):]
            if f.exists():
                return "data:image/png;base64," + base64.b64encode(f.read_bytes()).decode("ascii")
        return src

    email = any(u["t"] in ("subject", "meta") for u in units)
    head = [u for u in units if u["t"] in ("subject", "meta")]
    body = [u for u in units if u["t"] not in ("subject", "meta")]
    out = []
    if head:
        out.append('<div class="hdr">' + "".join(_unit_html(u, text, image_src) for u in head) + "</div>")
    if segs:
        groups: List[Tuple[Optional[dict], List[dict]]] = []
        for u in body:
            seg = next((s for s in segs if s["start"] <= u["a"] < s["end"]), None)
            if groups and groups[-1][0] is seg:
                groups[-1][1].append(u)
            else:
                groups.append((seg, [u]))
        for seg, us in groups:
            inner = "".join(_unit_html(u, text, image_src) for u in us)
            if seg is None:
                out.append(inner)
            else:
                out.append(f'<section class="seg" data-title="{htmllib.escape(seg["title"])}">{inner}</section>')
    else:
        out.extend(_unit_html(u, text, image_src) for u in body)
    page_html = (f'<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<title>{htmllib.escape(title)}</title>\n'
                 f"<style>{CSS}</style>\n</head>\n<body>\n<article class=\"sheet{'' if email else ' doc'}\">\n"
                 + "\n".join(out) + "\n</article>\n</body>\n</html>\n")
    return page_html, units


# ---------------------------------------------------------------- sessions

def create_session(text: str, fmt: str, kind: str, title: str, source_file: Optional[str], method: str,
                   prepare=None) -> dict:
    """A page session for a text. prepare(session_dir) runs before the page is built (figures of a PDF)."""
    sid = store.new_session_id(title)
    d = store.session_dir(sid)
    store.write_text(store.source_path(sid), text)
    if prepare is not None:
        prepare(d)
    sess = {"id": sid, "title": title, "source_file": source_file, "html_file": None, "method": method, "mode": "page",
            "format": fmt, "kind": kind, "created": store.now_ts(), "state": "new", "segments": [], "output_base": None,
            "textpage": True}
    _render(sess, text)
    store.save_session(sess)
    return sess


def _render(sess: dict, text: str) -> None:
    """(Re)builds the page from the text and the session's segments; only before any marks."""
    sid = sess["id"]
    segs = [{"start": s["start"], "end": s["end"], "title": s["title"], "brief": s.get("brief")} for s in sess.get("segments", [])]
    figures = store.session_dir(sid) / "figures"
    page_html, units = build(text, sess["title"], segs, figures if figures.exists() else None)
    tagged, next_id = page.tag(page_html)
    page.save(sid, tagged)
    store.write_text(store.session_dir(sid) / "original.html", tagged)
    store.write_json(store.session_dir(sid) / "units.json", units)
    sess["page"] = page.new_state(next_id)


def cut(text: str, plan: list, markdown: bool) -> List[dict]:
    """Sections for the page. An email's header lines sit above the sections, so a plan may start after them."""
    from . import segments
    head = [u for u in scan(text) if u["t"] in ("subject", "meta")]
    try:
        return segments.cut(text, plan, markdown=markdown)
    except PrepError:
        if not head:
            raise
    body = head[-1]["b"]
    while body < len(text) and text[body] in "\n \t":
        body += 1
    segs = segments.cut(text[body:], plan, markdown=markdown)
    for sg in segs:
        sg["start"] += body
        sg["end"] += body
    return segs


def set_segments(sess: dict, text: str, segs: List[dict]) -> None:
    p = sess.get("page") or {}
    if p.get("off") or p.get("requests") or p.get("changed") or p.get("round", 1) > 1:
        raise PrepError("this page already has marks; cutting it again would lose them")
    sess["segments"] = segs
    _render(sess, text)


def from_segments(sess: dict, force: bool = False) -> None:
    """Turns a section-by-section session into a page session, keeping its sections."""
    if any(s["status"] != "pending" for s in sess["segments"]) and not force:
        raise PrepError("this session already has decisions; pass --force to switch it to the page and lose them")
    text = store.load_source(sess["id"])
    for s in sess["segments"]:
        s["status"] = "pending"
    sess.update(mode="page", textpage=True, html_file=None, state="new")
    _render(sess, text)


# ---------------------------------------------------------------- the text back

def _keys(fragment: str) -> List[str]:
    return KEY.findall(fragment)


def _convert(fragment: str, fmt: str) -> str:
    md = extract.html_markdown(fragment).strip()
    if fmt != "markdown":
        md = re.sub(r"\[([^\]]+)\]\((\S+?)\)", lambda m: m.group(1) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})", md)
        md = re.sub(r"\*\*(.+?)\*\*", r"\1", md)
        md = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"\1", md)
        md = re.sub(r"\\([\\`*_\[\]#|>~-])", r"\1", md)
    return md


def _inline_text(fragment: str, fmt: str) -> str:
    inner = re.sub(r"^\s*<(li|p|td|th)\b[^>]*>|</(li|p|td|th)>\s*$", "", fragment.strip())
    return _convert(f"<p>{inner}</p>", fmt).replace("\n\n", " ")


def rebuild(sess: dict) -> str:
    """The reviewed text: the original lines for every block left alone."""
    sid, p, fmt = sess["id"], sess["page"], sess.get("format", "text")
    text = store.load_source(sid)
    units = store.read_json(store.session_dir(sid) / "units.json") or []
    current = page.load(sid)
    final = page.without(current, p["off"])
    present = set(_keys(final))

    # Claude's reworks: each covers the keys its original held and puts its new text in their place
    _, marks = page.scan(final)
    byid = {n.attrs.get(page.ATTR): n for n in marks if n.attrs.get(page.ATTR)}
    replace: Dict[str, str] = {}  # first covered key -> the new markup
    covered = set()
    for eid, ch in p["changed"].items():
        node = byid.get(eid)
        keys = _keys(ch["original"])
        if node is None or not keys:
            continue
        covered.update(keys)
        replace[keys[0]] = final[node.start:node.end]

    # a part that is off but holds no lines of its own: its nearest block comes from the page instead
    ids = {e["id"] for e in page.elements(current)}
    dirty = set()
    for eid in p["off"]:
        if eid in ids and not _keys(page.outer(current, eid)):
            k = _nearest_key(current, eid)
            if k:
                dirty.add(k.split(".")[0])

    out: List[str] = []
    gaps: List[str] = []
    prev_b: Optional[int] = None
    for u in units:
        if prev_b is not None:
            gaps.append(text[prev_b:u["a"]])
        prev_b = u["b"]
        piece = _unit_text(u, text, present, replace, covered, dirty, final, fmt)
        if piece is None:
            continue
        if out:
            sep = max(gaps, key=lambda g: g.count("\n")) if gaps else "\n\n"
            out.append(sep if sep and not sep.strip() else "\n\n")
        out.append(piece)
        gaps = []
    return "".join(out).rstrip() + "\n"


def _nearest_key(src: str, eid: str) -> Optional[str]:
    node, _ = page._find(src, eid)
    up = node.parent
    while up is not None:
        if "data-k" in up.attrs:
            return up.attrs["data-k"]
        up = up.parent
    return None


def _unit_text(u, text, present, replace, covered, dirty, final, fmt) -> Optional[str]:
    k = u["k"]
    if k in replace and u["t"] in ("subject", "meta"):  # a header line stays a header line
        value = re.sub(r"<span\b[^>]*>.*?</span>", "", replace[k], count=1, flags=re.S)
        return f"{u['label']}: {_inline_text(re.sub(r'^<(h1|div)\b[^>]*>|</(h1|div)>$', '', value.strip()), fmt)}"
    if k in replace:
        return _convert(replace[k], fmt)
    if k in covered or k not in present:
        return None
    if k in dirty:
        frag = _fragment_by_key(final, k)
        return _convert(frag, fmt) if frag else None
    parts = u.get("parts")
    if not parts:
        return text[u["a"]:u["b"]]

    def part(p):
        if p["k"] in replace:
            return _part_from_html(u, p, text, replace[p["k"]], fmt)
        if p["k"] in covered or p["k"] not in present:
            return None
        return text[p["a"]:p["b"]]

    if u["t"] == "table":
        head = part(parts[0]) or text[parts[0]["a"]:parts[0]["b"]]  # a table keeps its header row
        rows = [x for x in map(part, parts[1:]) if x is not None]
        return "\n".join([head, text[u["sep"][0]:u["sep"][1]]] + rows) if rows else None
    kept = [x for x in map(part, parts) if x is not None]
    if not kept:
        return None
    if u["t"] == "quote":
        return "\n>\n".join(kept)
    if u["t"] == "list" and u.get("ordered") and len(kept) != len(parts):
        first = _first_number(text[parts[0]["a"]:parts[0]["b"]])
        kept = [_renumber(x, n) for n, x in enumerate(kept, first)]
    return "\n".join(kept)


def _fragment_by_key(final: str, k: str) -> Optional[str]:
    root = page.parse(final)
    stack = [root]
    while stack:
        n = stack.pop()
        if n.attrs.get("data-k") == k:
            return final[n.start:n.end]
        stack.extend(reversed(n.children))
    return None


def _part_from_html(u, p, text, markup, fmt) -> str:
    raw = text[p["a"]:p["b"]]
    if u["t"] == "list":
        m = ITEM.match(raw.split("\n")[0])
        return f"{m.group(1)}{m.group(2)} {_inline_text(markup, fmt)}"
    if u["t"] == "table":
        cells = re.findall(r"<t[dh]\b[^>]*>(.*?)</t[dh]>", markup, re.S)
        return "| " + " | ".join(_inline_text(f"<p>{c}</p>", fmt).replace("|", "\\|") for c in cells) + " |"
    if u["t"] == "quote":
        return "\n".join("> " + ln for ln in _convert(markup, fmt).split("\n"))
    return _convert(markup, fmt)


def _first_number(line: str) -> int:
    m = ITEM.match(line)
    return int(m.group(2)[:-1]) if m and m.group(2)[:-1].isdigit() else 1


def _renumber(item: str, n: int) -> str:
    return re.sub(r"^(\s*)\d{1,3}([.)])", lambda m: f"{m.group(1)}{n}{m.group(2)}", item, count=1)
