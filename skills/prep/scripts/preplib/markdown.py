"""The Markdown subset prep writes, parsed once and rendered to HTML (and,
in docx.py, to Word).

Headings, paragraphs (a single line break inside one is kept), bullet and
numbered lists, pipe tables, quotes, rules, code fences, images, and inline
bold, italic, code, links and escapes. The question page renders the same
subset in JavaScript (ui/question.html).
"""

from __future__ import annotations

import html
import re
from typing import List

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
ITEM = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
IMAGE = re.compile(r"^!\[([^\]]*)\]\(([^)\s]+)\)\s*$")
RULE = re.compile(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$")
INLINE = re.compile(r"\\([\\`*_\[\]#|>~-])|\*\*(.+?)\*\*|(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"
                    r"|(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)|`([^`]+)`|\[([^\]]+)\]\(([^)\s]+)\)|<br\s*/?>")


# ---------------------------------------------------------------- parsing

def inline(text: str, b: bool = False, i: bool = False, href: str = None) -> List[dict]:
    """Tokens {text, b, i, code, href}; a line break is {"br": True}."""
    out: List[dict] = []
    pos = 0

    def plain(s: str) -> None:
        if s:
            out.append({"text": s, "b": b, "i": i, "code": False, "href": href})

    for m in INLINE.finditer(text):
        plain(text[pos:m.start()])
        if m.group(1) is not None:
            plain(m.group(1))
        elif m.group(2) is not None:
            out += inline(m.group(2), True, i, href)
        elif m.group(3) is not None or m.group(4) is not None:
            out += inline(m.group(3) or m.group(4), b, True, href)
        elif m.group(5) is not None:
            out.append({"text": m.group(5), "b": b, "i": i, "code": True, "href": href})
        elif m.group(6) is not None:
            link = m.group(7) if re.match(r"^(https?:|mailto:)", m.group(7)) else None
            out += inline(m.group(6), b, i, link)
        else:
            out.append({"br": True})
        pos = m.end()
    plain(text[pos:])
    return out


def _cells(line: str) -> List[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    return [c.strip() for c in re.split(r"(?<!\\)\|", line)]


def _starts_block(lines: List[str], j: int) -> bool:
    line = lines[j]
    return bool(HEADING.match(line) or IMAGE.match(line) or ITEM.match(line) or line.startswith((">", "```"))
                or RULE.match(line)
                or (line.lstrip().startswith("|") and j + 1 < len(lines) and TABLE_SEP.match(lines[j + 1])))


def parse(md: str) -> List[dict]:
    """Blocks: h(level, inl), p(lines: [inl]), list(ordered, items: [inl]),
    table(head: [inl], rows: [[inl]]), quote(blocks), code(text), img(alt, src), hr."""
    lines = md.split("\n")
    out: List[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if line.startswith("```"):
            j = i + 1
            while j < len(lines) and not lines[j].startswith("```"):
                j += 1
            out.append({"t": "code", "text": "\n".join(lines[i + 1:j])})
            i = j + 1
            continue
        m = HEADING.match(line)
        if m:
            out.append({"t": "h", "level": len(m.group(1)), "inl": inline(m.group(2).strip())})
            i += 1
            continue
        m = IMAGE.match(line)
        if m:
            out.append({"t": "img", "alt": m.group(1), "src": m.group(2)})
            i += 1
            continue
        if RULE.match(line):
            out.append({"t": "hr"})
            i += 1
            continue
        if line.lstrip().startswith("|") and i + 1 < len(lines) and TABLE_SEP.match(lines[i + 1]):
            head = [inline(c) for c in _cells(line)]
            rows = []
            j = i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append([inline(c) for c in _cells(lines[j])])
                j += 1
            out.append({"t": "table", "head": head, "rows": rows})
            i = j
            continue
        m = ITEM.match(line)
        if m:
            items: List[list] = []
            j = i
            while j < len(lines) and lines[j].strip():
                im = ITEM.match(lines[j])
                if im:
                    items.append(inline(im.group(3)))
                elif items and not _starts_block(lines, j):
                    items[-1] += [{"br": True}] + inline(lines[j].strip())
                else:
                    break
                j += 1
            out.append({"t": "list", "ordered": m.group(2)[0].isdigit(), "items": items})
            i = j
            continue
        if line.startswith(">"):
            j = i
            quote = []
            while j < len(lines) and lines[j].startswith(">"):
                quote.append(lines[j][1:].lstrip())
                j += 1
            out.append({"t": "quote", "blocks": parse("\n".join(quote))})
            i = j
            continue
        j = i
        para = []
        while j < len(lines) and lines[j].strip() and (j == i or not _starts_block(lines, j)):
            para.append(inline(lines[j].strip()))
            j += 1
        out.append({"t": "p", "lines": para})
        i = j
    return out


# ---------------------------------------------------------------- html

def _html_inl(tokens: List[dict]) -> str:
    out = []
    for t in tokens:
        if t.get("br"):
            out.append("<br>")
            continue
        s = html.escape(t["text"])
        if t["code"]:
            s = f"<code>{s}</code>"
        if t["i"]:
            s = f"<em>{s}</em>"
        if t["b"]:
            s = f"<strong>{s}</strong>"
        if t["href"]:
            s = f'<a href="{html.escape(t["href"])}">{s}</a>'
        out.append(s)
    return "".join(out)


def to_html(md: str, image_src=None) -> str:
    """Body HTML. image_src maps an image path to the src to use."""
    return _html_blocks(parse(md), image_src)


def _html_blocks(blocks: List[dict], image_src) -> str:
    out = []
    for b in blocks:
        t = b["t"]
        if t == "h":
            out.append(f"<h{b['level']}>{_html_inl(b['inl'])}</h{b['level']}>")
        elif t == "p":
            out.append("<p>" + "<br>\n".join(_html_inl(x) for x in b["lines"]) + "</p>")
        elif t == "list":
            tag = "ol" if b["ordered"] else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_html_inl(x)}</li>" for x in b["items"]) + f"</{tag}>")
        elif t == "table":
            out.append("<table><thead><tr>" + "".join(f"<th>{_html_inl(c)}</th>" for c in b["head"])
                       + "</tr></thead><tbody>"
                       + "".join("<tr>" + "".join(f"<td>{_html_inl(c)}</td>" for c in r) + "</tr>" for r in b["rows"])
                       + "</tbody></table>")
        elif t == "quote":
            out.append("<blockquote>" + _html_blocks(b["blocks"], image_src) + "</blockquote>")
        elif t == "code":
            out.append("<pre><code>" + html.escape(b["text"]) + "</code></pre>")
        elif t == "img":
            src = image_src(b["src"]) if image_src else b["src"]
            out.append(f'<figure><img src="{html.escape(src)}" alt="{html.escape(b["alt"])}"></figure>')
        elif t == "hr":
            out.append("<hr>")
    return "\n".join(out)


CSS = """
@page { size: A4; margin: 18mm 18mm 20mm; }
body { font: 10.5pt/1.55 -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif; color: #1c1c1e; max-width: 760px; margin: 2rem auto; padding: 0 1rem; }
h1 { font-size: 24pt; line-height: 1.15; margin: 0 0 .4em; letter-spacing: -.01em; }
h2 { font-size: 15pt; margin: 1.6em 0 .4em; }
h3 { font-size: 12pt; margin: 1.3em 0 .3em; }
p, ul, ol, table, figure, blockquote, pre { margin: 0 0 .8em; }
ul, ol { padding-left: 1.3em; }
li { margin: .2em 0; }
table { border-collapse: collapse; width: 100%; font-size: .95em; }
th, td { text-align: left; vertical-align: top; padding: .45em .6em; border-bottom: 1px solid #ddd; }
th { border-bottom: 1.5px solid #999; }
figure { margin: 1em 0; } figure img { max-width: 100%; }
blockquote { border-left: 3px solid #ccc; padding-left: .8em; color: #555; }
code { font: .92em ui-monospace, Menlo, monospace; background: #f3f3f3; padding: 0 .2em; border-radius: 3px; }
pre code { display: block; padding: .6em .8em; white-space: pre-wrap; }
@media print { body { margin: 0; max-width: none; padding: 0; } h1, h2, h3 { break-after: avoid; } tr, figure { break-inside: avoid; } }
"""


def document(md: str, title: str, image_src=None) -> str:
    return ("<!doctype html>\n<html><head><meta charset=\"utf-8\">"
            f"<title>{html.escape(title)}</title><style>{CSS}</style></head><body>\n"
            + to_html(md, image_src) + "\n</body></html>\n")
