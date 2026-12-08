"""Google copies that look like the page: measuring the page's look in Chrome, the HTML a Doc is made from, the
requests that set what a Doc got wrong (checked against a stand-in Doc that applies them), and the requests that
build a Sheet and a deck."""

import json
import unittest
from pathlib import Path

from helpers import PrepTestCase  # first: it puts preplib on the path

from preplib import google, look, output, page, store, sync

DESIGN = """<!doctype html><html><head><style>
body { margin: 0; background: #eceae6; }
main { width: 640px; margin: 30px auto; background: #fffdf8; padding: 40px 48px; font: 16px/1.5 Georgia, serif; color: #222; }
h1 { font: 700 30px/1.2 "Helvetica Neue", Arial, sans-serif; color: #7a1f1f; margin: 0 0 12px; }
p { margin: 0 0 12px; }
.lead { font-size: 18px; color: #555; }
mark { background: #fff3a0; color: inherit; }
ul { margin: 0 0 12px; padding-left: 22px; }
table { border-collapse: collapse; width: 100%; margin: 0 0 16px; }
th { background: #7a1f1f; color: #fff; text-align: left; padding: 6px 8px; }
td { border-bottom: 1px solid #ddd; padding: 6px 8px; }
.note { background: #f3efe6; border: 1px solid #e0d8c8; padding: 12px 14px; margin: 0 0 16px; }
.cols { display: flex; gap: 24px; } .cols > div { flex: 1; }
hr { border: 0; border-top: 2px solid #7a1f1f; margin: 16px 0; }
</style></head><body><main>
<h1>Field report</h1>
<p class="lead">Spring <b>2026</b>, <i>north</i> region<sup>1</sup>.</p>
<p>See <a href="https://example.com/r">the full report</a> and <mark>the marked line</mark>.</p>
<ul><li>First point</li><li>Second point</li></ul>
<table><thead><tr><th>Site</th><th>Visits</th></tr></thead><tbody><tr><td>Alpha</td><td>1,204</td></tr><tr><td colspan="2">Total pending</td></tr></tbody></table>
<div class="note"><p>A note in a box.</p></div>
<div class="cols"><div><p>Left column.</p></div><div><p>Right column.</p></div></div>
<hr>
<p style="text-align:center">The end.</p>
</main></body></html>"""

SHEET = """<!doctype html><html><head><style>
table { border-collapse: collapse; font: 13px Arial, sans-serif; }
th { background: #1f4e79; color: #fff; padding: 4px 10px; text-align: left; }
td { padding: 4px 10px; border-bottom: 1px solid #ccc; } td.n { text-align: right; }
</style></head><body><table><thead><tr><th>Region</th><th>Orders</th><th>Share</th><th>Fee</th><th>Code</th></tr></thead><tbody>
""" + "".join(f'<tr><td>R{i}</td><td class="n">1,{i}04</td><td class="n">4{i}%</td><td class="n">€1{i}</td><td>00{i}</td></tr>' for i in range(1, 7)) + """
<tr><td colspan="2"><b>Total</b> pending</td><td class="n">100%</td><td></td><td></td></tr></tbody></table></body></html>"""

DECK = """<!doctype html><html><head><style>
body { margin: 0; font-family: Arial, sans-serif; }
.slide { width: 1280px; height: 720px; position: relative; background: #0f2537; color: #fff; padding: 80px; box-sizing: border-box; }
.slide h1 { font-size: 64px; margin: 0 0 24px; } .slide p { font-size: 32px; margin: 0 0 12px; color: #9fc3e6; }
.card { background: #16324a; border-left: 6px solid #f2a541; padding: 16px 20px; width: 400px; }
</style></head><body>""" + "".join(
    f'<section class="slide"><h1>Slide {i}</h1><p>Point {i}a</p><div class="card"><p>Point {i}b</p></div></section>' for i in range(1, 5)) + "</body></html>"


@unittest.skipUnless(output.chrome(), "needs Chrome, Chromium, Brave or Edge")
class GoogleTestCase(PrepTestCase):
    def captured(self, name, html):
        f = self.tmp / name
        f.write_text(html, encoding="utf-8")
        code, res = self.cli("new", "--file", str(f))
        self.assertEqual(code, 0, res)
        sess = store.load_session(res["session"])
        lk = look.capture(sess, sync._current(sess))
        self.assertIsNotNone(lk)
        return sess, lk


class FakeDoc:
    """Enough of a Google Doc to apply prep's requests to, read back the way read_doc returns one: paragraphs of
    characters with their own styles, tables of cells, the page. Made as a careless import would make it: every text
    in Arial 11, every paragraph plain, nothing in the cells."""

    def __init__(self, lk):
        fonts, images = google.Fonts(lk), google.Images()

        def build(blocks):
            out = []
            for b in blocks:
                if b["t"] == "p":
                    text, _ = google._chars(b, fonts, images)
                    out.append({"chars": [[ch, {}] for ch in text], "ps": {"namedStyleType": "NORMAL_TEXT"}, "bullet": None})
                elif b["t"] in ("table", "box", "cols"):
                    g = google.grid(b)
                    rows = [[{"style": {"rowSpan": c.get("rs", 1), "columnSpan": c.get("cs", 1)},
                              "content": build(c.get("flow") or []) or [{"chars": [], "ps": {}, "bullet": None}]} for _, c in placed]
                            for placed in g["placed"]]
                    out.append({"rows": rows, "cols": g["ncols"], "props": [{} for _ in range(g["ncols"])]})
            return out

        self.body = build(lk["flow"])
        self.style = {"pageSize": {"width": {"magnitude": 612, "unit": "PT"}, "height": {"magnitude": 792, "unit": "PT"}},
                      **{m: {"magnitude": 72, "unit": "PT"} for m in ("marginTop", "marginBottom", "marginLeft", "marginRight")}}
        self.named = {"styles": [
            {"namedStyleType": "NORMAL_TEXT", "paragraphStyle": {"lineSpacing": 115, "namedStyleType": "NORMAL_TEXT"},
             "textStyle": {"weightedFontFamily": {"fontFamily": "Arial", "weight": 400}, "fontSize": {"magnitude": 11, "unit": "PT"},
                           "foregroundColor": {"color": {"rgbColor": {}}}}},
            {"namedStyleType": "HEADING_1", "paragraphStyle": {"spaceAbove": {"magnitude": 20, "unit": "PT"}, "namedStyleType": "HEADING_1"},
             "textStyle": {"fontSize": {"magnitude": 20, "unit": "PT"}}}]}

    def read(self):
        self.paras, self.tables, i = [], [], [1]

        def paragraph(p):
            start = i[0]
            chars = p["chars"] + [["\n", p["chars"][-1][1] if p["chars"] else {}]]
            p["at"], els = start, []
            for ch, st in chars:
                if els and els[-1]["textRun"]["textStyle"] == st:
                    els[-1]["textRun"]["content"] += ch
                    els[-1]["endIndex"] += 1
                else:
                    els.append({"startIndex": i[0], "endIndex": i[0] + 1, "textRun": {"content": ch, "textStyle": json.loads(json.dumps(st))}})
                i[0] += 1
            p["end"] = i[0]
            self.paras.append(p)
            para = {"elements": els, "paragraphStyle": dict(p["ps"])}
            if p["bullet"]:
                para["bullet"] = p["bullet"]
            return {"startIndex": start, "endIndex": i[0], "paragraph": para}

        def content(items):
            out = []
            for it in items:
                if "chars" in it:
                    out.append(paragraph(it))
                    continue
                start = i[0]
                it["at"] = start
                self.tables.append(it)
                i[0] += 1
                rows = []
                for r in it["rows"]:
                    i[0] += 1
                    cells = []
                    for c in r:
                        i[0] += 1
                        cells.append({"content": content(c["content"]), "tableCellStyle": dict(c["style"])})
                    rows.append({"tableCells": cells})
                out.append({"startIndex": start, "endIndex": i[0], "table": {"rows": len(rows), "columns": it["cols"], "tableRows": rows,
                                                                              "tableStyle": {"tableColumnProperties": [dict(p) for p in it["props"]]}}})
            return out

        body = content(self.body)
        return {"documentId": "d1", "revisionId": "r1", "body": {"content": body}, "documentStyle": json.loads(json.dumps(self.style)),
                "namedStyles": self.named}

    @staticmethod
    def put(target, values, fields):
        for f in fields.split(","):
            if f in values:
                target[f] = json.loads(json.dumps(values[f]))
            else:
                target.pop(f, None)

    def apply(self, requests):
        for r in requests:
            (kind, q), = r.items()
            if kind == "updateDocumentStyle":
                self.put(self.style, q["documentStyle"], q["fields"])
            elif kind in ("updateParagraphStyle", "createParagraphBullets", "deleteParagraphBullets"):
                s, e = q["range"]["startIndex"], q["range"]["endIndex"]
                for p in self.paras:
                    if p["at"] < e and p["end"] > s:
                        if kind == "updateParagraphStyle":
                            self.put(p["ps"], q["paragraphStyle"], q["fields"])
                        else:
                            p["bullet"] = {"listId": "l1", "nestingLevel": 0} if kind == "createParagraphBullets" else None
            elif kind == "updateTextStyle":
                s, e = q["range"]["startIndex"], q["range"]["endIndex"]
                for p in self.paras:
                    for k, ch in enumerate(p["chars"]):
                        if s <= p["at"] + k < e:
                            self.put(ch[1], q["textStyle"], q["fields"])
            elif kind == "updateTableCellStyle":
                loc = q["tableRange"]["tableCellLocation"]
                t = next(t for t in self.tables if t["at"] == loc["tableStartLocation"]["index"])
                for ri, row in enumerate(t["rows"]):
                    col = 0
                    for c in row:
                        while any(col == x for x in t.setdefault("_taken", {}).get(ri, [])):
                            col += 1
                        if loc["rowIndex"] <= ri < loc["rowIndex"] + q["tableRange"]["rowSpan"] and loc["columnIndex"] <= col < loc["columnIndex"] + q["tableRange"]["columnSpan"]:
                            self.put(c["style"], q["tableCellStyle"], q["fields"])
                        for dr in range(1, c["style"].get("rowSpan", 1)):
                            t["_taken"].setdefault(ri + dr, []).extend(range(col, col + c["style"].get("columnSpan", 1)))
                        col += c["style"].get("columnSpan", 1)
                t.pop("_taken", None)
            elif kind == "updateTableColumnProperties":
                t = next(t for t in self.tables if t["at"] == q["tableStartLocation"]["index"])
                for i in q["columnIndices"]:
                    self.put(t["props"][i], q["tableColumnProperties"], q["fields"])
            else:
                raise AssertionError(f"a request the stand-in doesn't know: {kind}")


class LookTests(GoogleTestCase):
    def test_the_page_is_measured_as_it_renders(self):
        _, lk = self.captured("report.html", DESIGN)
        self.assertEqual((lk["page"]["bg"], lk["page"]["sheet"], lk["page"]["w"]), ("#fffdf8", True, 640))
        f = lk["flow"]
        kinds = [b["t"] if b["t"] != "p" else b["tag"] + ("•" if b.get("li") else "") for b in f]
        self.assertEqual(kinds, ["h1", "p", "p", "p•", "p•", "table", "box", "cols", "hr", "p"])
        h1 = f[0]["runs"][0]["st"]
        self.assertEqual((h1["c"], h1["w"], h1["s"]), ("#7a1f1f", 700, 30))
        lead = {r["x"]: r["st"] for r in f[1]["runs"]}
        self.assertEqual(lead["2026"]["w"], 700)
        self.assertEqual(lead["north"].get("i"), 1)
        self.assertEqual((lead["1"]["v"], lead["1"]["s"]), ("super", 18))  # a superscript keeps the size of what it sits in
        runs = {r["x"]: r["st"] for r in f[2]["runs"]}
        self.assertEqual(runs["the full report"]["a"], "https://example.com/r")
        self.assertEqual(runs["the marked line"]["h"], "#fff3a0")
        self.assertEqual((f[1]["gap"], f[2]["gap"]), (12, 12))  # the space between, as laid out
        t = f[5]
        self.assertEqual([len(r["cells"]) for r in t["rows"]], [2, 2, 1])
        self.assertEqual((t["rows"][0]["cells"][0]["bg"], t["rows"][0]["head"]), ("#7a1f1f", 1))
        self.assertEqual(t["rows"][0]["cells"][0]["flow"][0]["runs"][0]["st"]["c"], "#ffffff")
        self.assertEqual(t["rows"][1]["cells"][0]["b"]["b"], {"w": 1, "c": "#dddddd", "s": "solid"})
        self.assertEqual(t["rows"][2]["cells"][0]["cs"], 2)
        self.assertEqual((f[6]["bg"], sorted(f[6]["b"])), ("#f3efe6", ["b", "l", "r", "t"]))
        self.assertEqual([c["flow"][0]["runs"][0]["x"] for c in f[7]["cells"]], ["Left column.", "Right column."])
        self.assertEqual((f[8]["e"]["c"], f[8]["e"]["w"]), ("#7a1f1f", 2))
        self.assertEqual(f[9]["ps"]["al"], "center")

    def test_fonts_google_has_and_ones_it_stands_in_for(self):
        self.assertEqual(look.font("Georgia, serif", ["Georgia"]), ("Georgia", None))
        self.assertEqual(look.font('-apple-system, "Segoe UI", sans-serif'), ("Inter", "the Mac system font (SF Pro)"))
        self.assertEqual(look.font('"Helvetica Neue", Arial', ["Helvetica Neue", "Arial"]), ("Arial", "Helvetica Neue"))
        self.assertEqual(look.font("Acme Sans, Roboto, sans-serif", ["Acme Sans"]), ("Roboto", "Acme Sans"))  # a brand font: the next Google has
        self.assertEqual(look.font("Inter, sans-serif", [], ["inter"]), ("Inter", None))  # loaded from Google Fonts
        self.assertEqual(look.font("Lato, Arial", ["Arial"]), ("Arial", None))  # not on this machine: the page shows Arial


BAND = """<!doctype html><html><head><style>
body { margin: 0; font: 15px Arial, sans-serif; }
header { display: flex; justify-content: space-between; align-items: center; padding: 14px 40px; background: #18181b; color: #fafafa; }
nav a { color: #a1a1aa; margin-left: 24px; text-decoration: none; }
section { padding: 30px 40px; } h1 { font-size: 40px; margin: 0 0 10px; }
.meta span { display: inline-block; min-width: 80px; color: #888; }
</style></head><body>
<header><strong>Acme</strong><nav><a href="https://acme.test/a">Product</a><a href="https://acme.test/b">Pricing</a></nav></header>
<section><h1>Across the window</h1><p>A web page with no width of its own.</p><p class="meta"><span>From</span>Anna</p></section>
</body></html>"""


class PageShapeTests(GoogleTestCase):
    def test_a_band_keeps_its_color_and_room_between_words_stays(self):
        _, lk = self.captured("band.html", BAND)
        band = lk["flow"][0]
        self.assertEqual((band["t"], band["frame"]["bg"]), ("cols", "#18181b"))
        nav = "".join(r.get("x", "") for r in band["cells"][1]["flow"][0]["runs"])
        self.assertRegex(nav, r"^Product {3,}Pricing$")  # the links' margin, as spaces
        meta = "".join(r.get("x", "") for r in lk["flow"][-1]["runs"])
        self.assertRegex(meta, r"^From {4,}Anna$")  # the label's width, as spaces
        g = google.grid(band)
        cells = g["rows"][0]["cells"]
        self.assertEqual({c["bg"] for c in cells}, {"#18181b"})  # every cell of the band, gaps too, in its color
        self.assertAlmostEqual(sum(g["widths"]), band["frame"]["box"]["w"], delta=1)
        self.assertEqual(cells[0]["pad"][3], 40)  # the band's own padding, before Acme
        html, _ = google.docs_html(lk, "Band")
        self.assertIn("background-color:#18181b", html)

    def test_a_page_across_the_window_is_measured_at_a_documents_width(self):
        _, lk = self.captured("band.html", BAND)
        self.assertEqual((lk["width"], lk["page"]["w"]), (google.lookmod.COLUMN, google.lookmod.COLUMN))
        self.assertEqual(google.docs_page(lk)["w"], 612.0)  # a Letter-wide page, with half-inch margins


class DocsTests(GoogleTestCase):
    def test_the_html_carries_the_look(self):
        _, lk = self.captured("report.html", DESIGN)
        html, note = google.docs_html(lk, "Field report")
        self.assertIn("body{background-color:#fffdf8;max-width:480.0pt;padding:30.0pt 36.0pt 30.0pt 36.0pt}", html)
        self.assertRegex(html, r'<h1 class="c\d+"><span class="c\d+">Field report</span></h1>')
        self.assertIn('font-family:"Arial";font-size:22.5pt;font-weight:700;color:#7a1f1f', html)
        self.assertIn('href="https://example.com/r"', html)
        for bit in ("vertical-align:super", "background-color:#fff3a0", "list-style-type:disc", 'colspan="2"',
                    "background-color:#7a1f1f", "background-color:#f3efe6", "border-bottom:1.5pt solid #7a1f1f", "text-align:center"):
            self.assertIn(bit, html)
        self.assertEqual(html.count("<table"), 3)  # the table, the box, the columns
        self.assertLess(len(html), 9000)  # Claude types all of it: one class per style keeps it small

    def test_match_sets_what_the_import_got_wrong_until_nothing_is_left(self):
        _, lk = self.captured("report.html", DESIGN)
        doc = FakeDoc(lk)
        first = google.docs_match(lk, doc.read())
        self.assertGreater(first["fixes"], 0)
        self.assertEqual(first["paragraphs"]["matched"], first["paragraphs"]["here"])
        kinds = [next(iter(r)) for r in first["requests"]]
        self.assertEqual(kinds[0], "updateDocumentStyle")
        for k in ("updateParagraphStyle", "createParagraphBullets", "updateTextStyle", "updateTableCellStyle", "updateTableColumnProperties"):
            self.assertIn(k, kinds)
        # the body font goes on in few requests, not one per paragraph
        self.assertLess(kinds.count("updateTextStyle"), 25)
        bold = [r["updateTextStyle"] for r in first["requests"] if "updateTextStyle" in r and r["updateTextStyle"]["textStyle"].get("bold")]
        self.assertTrue(bold)
        doc.apply(first["requests"])
        again = google.docs_match(lk, doc.read())
        self.assertEqual(again["requests"], [])
        self.assertEqual(again["left"], [])

    def test_text_changed_there_is_left_alone(self):
        _, lk = self.captured("report.html", DESIGN)
        doc = FakeDoc(lk)
        doc.body[1]["chars"] = [[ch, {}] for ch in "Somebody rewrote this paragraph in Google Docs entirely."]
        res = google.docs_match(lk, doc.read())
        self.assertEqual(res["paragraphs"]["matched"], res["paragraphs"]["here"] - 1)
        self.assertIn("1 paragraph(s) read differently there, so their look wasn't checked", res["left"])
        doc.apply(res["requests"])
        self.assertEqual(google.docs_match(lk, doc.read())["fixes"], 0)


class SheetTests(GoogleTestCase):
    def test_the_table_goes_cell_by_cell(self):
        _, lk = self.captured("orders.html", SHEET)
        res = google.sheet_match(lk, {"spreadsheetId": "s", "sheets": [{"properties": {"sheetId": 7, "gridProperties": {"rowCount": 1000, "columnCount": 4}}}]})
        reqs = res["requests"]
        self.assertEqual(reqs[0], {"appendDimension": {"sheetId": 7, "dimension": "COLUMNS", "length": 1}})
        rows = next(r["updateCells"]["rows"] for r in reqs if "updateCells" in r and "rows" in r["updateCells"])
        head = rows[0]["values"][0]
        self.assertEqual(head["userEnteredValue"], {"stringValue": "Region"})
        self.assertEqual((head["userEnteredFormat"]["backgroundColor"], head["userEnteredFormat"]["textFormat"]["bold"]), (google.rgb("#1f4e79"), True))
        r1 = rows[1]["values"]
        self.assertEqual((r1[1]["userEnteredValue"], r1[1]["userEnteredFormat"]["numberFormat"]), ({"numberValue": 1104}, {"type": "NUMBER", "pattern": "#,##0"}))
        self.assertEqual(r1[1]["userEnteredFormat"]["horizontalAlignment"], "RIGHT")
        self.assertEqual(r1[2]["userEnteredValue"], {"numberValue": 0.41})
        self.assertEqual(r1[3]["userEnteredFormat"]["numberFormat"], {"type": "CURRENCY", "pattern": '"€"0'})
        self.assertEqual(r1[4]["userEnteredValue"], {"stringValue": "001"})  # leading zeros stay text
        self.assertEqual(r1[0]["userEnteredFormat"]["borders"]["bottom"], {"style": "SOLID", "color": google.rgb("#cccccc")})
        total = rows[7]["values"][0]
        self.assertEqual([t["format"]["bold"] for t in total["textFormatRuns"]], [True, False])
        self.assertIn({"mergeCells": {"range": {"sheetId": 7, "startRowIndex": 7, "endRowIndex": 8, "startColumnIndex": 0, "endColumnIndex": 2},
                                      "mergeType": "MERGE_ALL"}}, reqs)
        frozen = next(r for r in reqs if "updateSheetProperties" in r)["updateSheetProperties"]["properties"]["gridProperties"]
        self.assertEqual(frozen, {"frozenRowCount": 1, "hideGridlines": True})
        self.assertTrue(any(r.get("updateDimensionProperties", {}).get("range", {}).get("dimension") == "COLUMNS" for r in reqs))

    def test_numbers_shown_as_on_the_page(self):
        self.assertEqual(google.number("1,234.50"), (1234.5, {"type": "NUMBER", "pattern": "#,##0.00"}))
        self.assertEqual(google.number("-7"), (-7.0, {"type": "NUMBER", "pattern": "0"}))
        self.assertEqual(google.number("12.5%"), (0.125, {"type": "PERCENT", "pattern": "0.0%"}))
        for text in ("007", "12 apples", "2026-12-06", "1234567890123456", "+36 30 123 4567"):
            self.assertIsNone(google.number(text), text)


class DeckTests(GoogleTestCase):
    def test_each_slide_is_built_where_everything_sits(self):
        _, lk = self.captured("deck.html", DECK)
        self.assertEqual(len(lk["slides"]), 4)
        read = {"presentationId": "p", "revisionId": "v1", "pageSize": {"width": {"magnitude": 9144000, "unit": "EMU"}, "height": {"magnitude": 5143500, "unit": "EMU"}},
                "slides": [{"objectId": "p0"}]}
        res = google.deck_match(lk, read, prefix="t")
        reqs = res["requests"]
        self.assertEqual([r["createSlide"]["insertionIndex"] for r in reqs if "createSlide" in r], [0, 1, 2, 3])
        self.assertEqual(reqs[-1], {"deleteObject": {"objectId": "p0"}})  # the new deck's own first slide makes way
        self.assertEqual(res["scale"], 0.5625)  # 1280 px across 10 inches: 0.5625 pt a pixel
        bg = next(r for r in reqs if "updatePageProperties" in r)["updatePageProperties"]["pageProperties"]["pageBackgroundFill"]
        self.assertEqual(bg, {"solidFill": {"color": {"rgbColor": google.rgb("#0f2537")}}})
        title = next(r for r in reqs if r.get("insertText", {}).get("text") == "Slide 1")["insertText"]["objectId"]
        style = next(r for r in reqs if r.get("updateTextStyle", {}).get("objectId") == title)["updateTextStyle"]["style"]
        self.assertEqual((style["fontSize"], style["bold"], style["foregroundColor"]), ({"magnitude": 36.0, "unit": "PT"}, True, {"opaqueColor": {"rgbColor": google.rgb("#ffffff")}}))
        box = next(r for r in reqs if r.get("createShape", {}).get("objectId") == title)["createShape"]["elementProperties"]
        self.assertEqual(box["transform"]["translateX"], round(80 * 9144000 / 1280) - google.INSET_X)  # where the text starts, less Slides' inset
        card = [r for r in reqs if r.get("updateShapeProperties", {}).get("shapeProperties", {}).get("shapeBackgroundFill", {}).get("solidFill")]
        fills = [r["updateShapeProperties"]["shapeProperties"]["shapeBackgroundFill"]["solidFill"]["color"]["rgbColor"] for r in card]
        self.assertIn(google.rgb("#16324a"), fills)  # the card
        self.assertIn(google.rgb("#f2a541"), fills)  # its bar down the left

        # later: only the slide that changed is rebuilt, in its place
        read["slides"] = [{"objectId": x} for x in ("a", "b", "c", "d")]
        res = google.deck_match(lk, read, changed=[2], prefix="u")
        kinds = [(next(iter(r)), r.get("createSlide", {}).get("insertionIndex"), r.get("deleteObject", {}).get("objectId")) for r in res["requests"]
                 if "createSlide" in r or "deleteObject" in r]
        self.assertEqual(kinds, [("createSlide", 1, None), ("deleteObject", None, "b")])

    def test_a_sync_rebuilds_only_the_slides_that_changed(self):
        sess, _ = self.captured("deck.html", DECK)
        sid = sess["id"]
        sync.connect(sid, "gslides", auto=False)
        plan = self.cli("sync", "--session", sid)[1]
        self.assertEqual(plan["look"]["slides"], {"all": 4, "changed": None})
        self.cli("synced", "--session", sid, stdin=json.dumps({"pushed": {"url": "https://docs.google.com/presentation/d/x/edit", "id": "x"}}))
        sess = store.load_session(sid)
        eid = next(e["id"] for e in page.elements(page.load(sid)) if e["text"].strip() == "Point 3a")
        page.rework(sess, eid, "<p>Point 3a, shorter</p>", None)
        store.save_session(sess)
        sync.want(sid, "now")
        plan = self.cli("sync", "--session", sid)[1]
        self.assertEqual(plan["look"]["slides"], {"all": 4, "changed": [3]})
        read = self.tmp / "deck-read.json"
        read.write_text(json.dumps([{"type": "text", "text": json.dumps({"presentationId": "x", "revisionId": "v9", "slides": [{"objectId": o} for o in "abcd"]})}]))
        code, res = self.cli("match", "--session", sid, "--read", str(read))
        self.assertEqual(code, 0, res)
        self.assertEqual((res["file"], res["slides"], res["revisionId"]), ("deck", [3], "v9"))
        self.assertIn({"deleteObject": {"objectId": "c"}}, res["requests"])
        self.assertTrue(Path(res["requests_file"]).is_file())
        self.assertIn("update_presentation", res["next"])


class MatchCommandTests(GoogleTestCase):
    def test_match_reads_a_saved_read_of_the_doc(self):
        sess, lk = self.captured("report.html", DESIGN)
        sync.connect(sess["id"], "gdocs", auto=False)
        plan = self.cli("sync", "--session", sess["id"])[1]
        self.assertIn("Georgia" if "Georgia" in (lk.get("have") or []) else "Times New Roman", Path(plan["files"]["gdoc"]).read_text())
        read = self.tmp / "doc-read.json"
        read.write_text(json.dumps({"content": json.dumps(FakeDoc(lk).read())}))
        code, res = self.cli("match", "--session", sess["id"], "--read", str(read))
        self.assertEqual(code, 0, res)
        self.assertEqual(res["file"], "doc")
        self.assertGreater(res["fixes"], 0)
        self.assertIn('writeControl {"requiredRevisionId": revisionId}', res["next"])
        code, res = self.cli("match", "--session", sess["id"], "--read", str(self.tmp / "nope.json"))
        self.assertEqual(code, 2)
