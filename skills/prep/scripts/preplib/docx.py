"""Write prep's Markdown as a real Word document (stdlib only).

Headings use Word's Heading styles, lists real numbering, tables real Word
tables with a header row, links real hyperlinks and figures embedded images,
so the document opens in Word, Pages or Google Docs with its structure intact.
"""

from __future__ import annotations

import struct
import zipfile
from pathlib import Path
from typing import Callable, List, Optional
from xml.sax.saxutils import escape

from . import markdown

NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
      'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
      'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
      'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"')
EMU_PER_PT = 12700
MAX_WIDTH = int(6.1 * 914400)  # A4 with ~2 cm margins

CONTENT_TYPES = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Default Extension="png" ContentType="image/png"/>
<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>
</Types>"""

ROOT_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""


def _style(sid, name, ppr="", rpr="", kind="paragraph", based="Normal"):
    base = f'<w:basedOn w:val="{based}"/>' if based else ""
    return (f'<w:style w:type="{kind}" w:styleId="{sid}"><w:name w:val="{name}"/>{base}<w:qFormat/>'
            f"<w:pPr>{ppr}</w:pPr><w:rPr>{rpr}</w:rPr></w:style>") if kind == "paragraph" else (
            f'<w:style w:type="{kind}" w:styleId="{sid}"><w:name w:val="{name}"/><w:rPr>{rpr}</w:rPr></w:style>')


STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
          f'<w:styles {NS}>'
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Helvetica Neue" w:hAnsi="Helvetica Neue" w:cs="Arial"/>'
          '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="en-GB"/></w:rPr></w:rPrDefault>'
          '<w:pPrDefault><w:pPr><w:spacing w:after="140" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
          + _style("Heading1", "heading 1", '<w:keepNext/><w:spacing w:before="120" w:after="160"/><w:outlineLvl w:val="0"/>', '<w:b/><w:sz w:val="44"/>')
          + _style("Heading2", "heading 2", '<w:keepNext/><w:spacing w:before="320" w:after="100"/><w:outlineLvl w:val="1"/>', '<w:b/><w:sz w:val="30"/>')
          + _style("Heading3", "heading 3", '<w:keepNext/><w:spacing w:before="260" w:after="80"/><w:outlineLvl w:val="2"/>', '<w:b/><w:sz w:val="24"/>')
          + _style("Heading4", "heading 4", '<w:keepNext/><w:spacing w:before="200" w:after="60"/><w:outlineLvl w:val="3"/>', '<w:b/><w:sz w:val="22"/>')
          + _style("ListParagraph", "List Paragraph", '<w:spacing w:after="60"/><w:ind w:left="720"/>')
          + _style("Quote", "Quote", '<w:ind w:left="567"/>', '<w:i/><w:color w:val="555555"/>')
          + _style("Code", "Code", '<w:spacing w:after="0" w:line="240" w:lineRule="auto"/>',
                   '<w:rFonts w:ascii="Menlo" w:hAnsi="Menlo"/><w:sz w:val="18"/>')
          + _style("Hyperlink", "Hyperlink", rpr='<w:color w:val="2B59D9"/><w:u w:val="single"/>', kind="character")
          + '<w:style w:type="table" w:styleId="PrepTable"><w:name w:val="Prep Table"/><w:tblPr>'
            '<w:tblBorders><w:top w:val="single" w:sz="4" w:color="BBBBBB"/><w:bottom w:val="single" w:sz="4" w:color="BBBBBB"/>'
            '<w:insideH w:val="single" w:sz="4" w:color="DDDDDD"/></w:tblBorders>'
            '<w:tblCellMar><w:top w:w="60" w:type="dxa"/><w:left w:w="100" w:type="dxa"/><w:bottom w:w="60" w:type="dxa"/>'
            '<w:right w:w="100" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
          + "</w:styles>")


def _level(fmt, text):
    return (f'<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="{fmt}"/><w:lvlText w:val="{text}"/>'
            '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>')


TEXT_WIDTH = 11906 - 2 * 1134  # twips between the margins of an A4 page


def _widths(rows: List[list], cols: int) -> List[int]:
    """Column widths in twips, by how much text each column holds."""
    need = [1] * cols
    for r in rows:
        for k, cell in enumerate(r[:cols]):
            n = sum(len(t.get("text", "")) for t in cell)
            need[k] = max(need[k], min(n, 60) + 4)
    total = sum(need)
    widths = [max(1100, TEXT_WIDTH * n // total) for n in need]
    widths[-1] += TEXT_WIDTH - sum(widths)
    return widths


def _png_size(data: bytes):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    return 800, 600


class _Doc:
    def __init__(self, image_path: Callable[[str], Optional[Path]]):
        self.image_path = image_path
        self.rels: List[str] = []
        self.media: List[tuple] = []
        self.nums: List[str] = []  # extra <w:num> for each numbered list, so each restarts at 1

    def rel(self, kind: str, target: str, external: bool = False) -> str:
        rid = f"rId{len(self.rels) + 10}"
        mode = ' TargetMode="External"' if external else ""
        self.rels.append(f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                         f'relationships/{kind}" Target="{escape(target, {chr(34): "&quot;"})}"{mode}/>')
        return rid

    def runs(self, tokens: List[dict], bold: bool = False) -> str:
        out = []
        for t in tokens:
            if t.get("br"):
                out.append("<w:r><w:br/></w:r>")
                continue
            rpr = ("<w:b/>" if t["b"] or bold else "") + ("<w:i/>" if t["i"] else "")
            if t["code"]:
                rpr += '<w:rFonts w:ascii="Menlo" w:hAnsi="Menlo"/><w:sz w:val="19"/>'
            if t["href"]:
                rpr = '<w:rStyle w:val="Hyperlink"/>' + rpr
            run = f'<w:r><w:rPr>{rpr}</w:rPr><w:t xml:space="preserve">{escape(t["text"])}</w:t></w:r>'
            if t["href"]:
                run = f'<w:hyperlink r:id="{self.rel("hyperlink", t["href"], True)}">{run}</w:hyperlink>'
            out.append(run)
        return "".join(out)

    def para(self, tokens, style=None, extra="") -> str:
        ppr = (f'<w:pStyle w:val="{style}"/>' if style else "") + extra
        return f"<w:p><w:pPr>{ppr}</w:pPr>{self.runs(tokens)}</w:p>"

    def image(self, src: str, alt: str) -> str:
        path = self.image_path(src)
        if path is None or not path.exists():
            return self.para([{"text": f"[{alt}]", "b": False, "i": True, "code": False, "href": None}])
        data = path.read_bytes()
        w, h = _png_size(data)
        cx, cy = int(w / 2 * EMU_PER_PT), int(h / 2 * EMU_PER_PT)  # figures are cut at 2x
        if cx > MAX_WIDTH:
            cx, cy = MAX_WIDTH, int(cy * MAX_WIDTH / cx)
        n = len(self.media) + 1
        self.media.append((f"word/media/image{n}.png", data))
        rid = self.rel("image", f"media/image{n}.png")
        return ('<w:p><w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
                f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{n}" name="{escape(alt)}" descr="{escape(alt)}"/>'
                '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
                f'<pic:pic><pic:nvPicPr><pic:cNvPr id="{n}" name="image{n}.png"/><pic:cNvPicPr/></pic:nvPicPr>'
                f'<pic:blipFill><a:blip r:embed="{rid}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
                f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
                '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
                "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r></w:p>")

    def blocks(self, blocks: List[dict], quote: bool = False) -> str:
        out = []
        for b in blocks:
            t = b["t"]
            if t == "h":
                out.append(self.para(b["inl"], f"Heading{min(b['level'], 4)}"))
            elif t == "p":
                tokens: List[dict] = []
                for n, line in enumerate(b["lines"]):
                    tokens += ([{"br": True}] if n else []) + line
                out.append(self.para(tokens, "Quote" if quote else None))
            elif t == "list":
                num = 1
                if b["ordered"]:
                    num = 3 + len(self.nums)
                    self.nums.append(f'<w:num w:numId="{num}"><w:abstractNumId w:val="1"/>'
                                     '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride></w:num>')
                for item in b["items"]:
                    out.append(self.para(item, "ListParagraph",
                                         f'<w:numPr><w:ilvl w:val="0"/><w:numId w:val="{num}"/></w:numPr>'))
            elif t == "table":
                cols = max([len(b["head"])] + [len(r) for r in b["rows"]])
                widths = _widths([b["head"]] + b["rows"], cols)
                grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)

                def row(cells, head=False):
                    cells = cells + [[]] * (cols - len(cells))
                    trpr = "<w:trPr><w:tblHeader/></w:trPr>" if head else ""
                    return (f"<w:tr>{trpr}" + "".join(
                        f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr>'
                        f'<w:p><w:pPr><w:spacing w:after="0"/></w:pPr>{self.runs(c, bold=head)}</w:p></w:tc>'
                        for c, w in zip(cells, widths)) + "</w:tr>")
                out.append('<w:tbl><w:tblPr><w:tblStyle w:val="PrepTable"/>'
                           f'<w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblLayout w:type="fixed"/>'
                           f'<w:tblLook w:firstRow="1"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>'
                           + row(b["head"], True) + "".join(row(r) for r in b["rows"]) + "</w:tbl>"
                           + '<w:p><w:pPr><w:spacing w:after="0"/></w:pPr></w:p>')
            elif t == "quote":
                out.append(self.blocks(b["blocks"], quote=True))
            elif t == "code":
                for line in b["text"].split("\n"):
                    out.append(self.para([{"text": line, "b": False, "i": False, "code": False, "href": None}], "Code"))
            elif t == "img":
                out.append(self.image(b["src"], b["alt"]))
            elif t == "hr":
                out.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="BBBBBB"/>'
                           "</w:pBdr></w:pPr></w:p>")
        return "".join(out)


def write(md: str, out: Path, image_path: Callable[[str], Optional[Path]] = lambda src: None) -> None:
    doc = _Doc(image_path)
    body = doc.blocks(markdown.parse(md))
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {NS}><w:body>{body}'
                '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" w:header="708" w:footer="708" w:gutter="0"/>'
                "</w:sectPr></w:body></w:document>")
    numbering = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:numbering {NS}>'
                 f'<w:abstractNum w:abstractNumId="0">{_level("bullet", "•")}</w:abstractNum>'
                 f'<w:abstractNum w:abstractNumId="1">{_level("decimal", "%1.")}</w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>'
                 '<w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
                 + "".join(doc.nums) + "</w:numbering>")
    rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
            + "".join(doc.rels) + "</Relationships>")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CONTENT_TYPES)
        zf.writestr("_rels/.rels", ROOT_RELS)
        zf.writestr("word/document.xml", document)
        zf.writestr("word/styles.xml", STYLES)
        zf.writestr("word/numbering.xml", numbering)
        zf.writestr("word/_rels/document.xml.rels", rels)
        for name, data in doc.media:
            zf.writestr(name, data)
    tmp.replace(out)
