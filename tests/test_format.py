import json
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from helpers import PrepTestCase
from test_window import User

from preplib import docx, extract, markdown, output, pdf_layout, segments, store, window

PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x08\x08\x02\x00\x00\x00"
       b"\x00\x00\x00\x00IEND\xaeB`\x82")


def line(text, y, size=10.0, x=57.0, w=None, cells=None, thin=False, bold=False, h=None):
    w = w if w is not None else len(text) * size * 0.5
    return {"text": text, "size": size, "bold": bold, "italic": False, "thin": thin, "x": x, "y": y, "w": w,
            "h": h if h is not None else size * 1.2,
            "cells": cells or [{"text": text, "x": x, "maxX": x + w}], "runs": []}


def page(lines, n):
    header = [line("acme · quarterly report", 20, 8), line(f"page {n} / 3", 805, 8)]
    return {"w": 595, "h": 842, "lines": header + lines}


class PdfLayoutTests(unittest.TestCase):
    def pages(self):
        return [
            page([line("Quarterly report", 100, 24),
                  line("A subtitle in a thin face", 135, 14, thin=True),
                  line("This paragraph was wrapped by the PDF at its column width and it", 170),
                  line("continues on the next line.", 182.5),
                  line("Next steps", 230, 15),
                  line("When What", 260, 9.5, cells=[{"text": "When", "x": 64, "maxX": 90}, {"text": "What", "x": 160, "maxX": 184}]),
                  line("Now", 285, 9.5, x=64),
                  line("Prepare the access and the documents,", 285, 9.5, x=160),
                  line("and map the data.", 297, 9.5, x=160),
                  line("Later", 325, 9.5, x=64),
                  line("Go live.", 325, 9.5, x=160)], 1),
            page([line("￼", 80, 9, x=63, w=3),
                  line("Where the systems meet.", 400),
                  line("Risks", 440, 15),
                  line("We know nothing yet.", 470, x=70),
                  line("The team is thin.", 495, x=70)], 2),
            page([line("Closing words.", 100)], 3),
        ]

    def test_structure_comes_through_as_markdown(self):
        md, layout, figures = pdf_layout.to_markdown(self.pages())
        self.assertNotIn("quarterly report\n", md.lower().split("# quarterly report")[0])  # running header gone
        self.assertNotIn("page 2 / 3", md)
        self.assertIn("# Quarterly report", md)
        self.assertIn("*A subtitle in a thin face*", md)
        self.assertIn("column width and it continues on the next line.", md)
        self.assertIn("## Next steps", md)
        self.assertIn("| When | What |\n|---|---|\n| Now | Prepare the access and the documents, and map the data. |\n"
                      "| Later | Go live. |", md)
        self.assertIn("![Figure 1](figures/p2-1.png)\n\nWhere the systems meet.", md)
        self.assertIn("## Risks\n\n- We know nothing yet.\n- The team is thin.", md)
        self.assertEqual(figures[0]["page"], 1)

    def test_layout_maps_markdown_back_to_the_page(self):
        md, layout, _ = pdf_layout.to_markdown(self.pages())
        s = md.index("## Next steps")
        e = md.index("![Figure")
        regions = pdf_layout.regions(layout, s, e)
        self.assertEqual([r["page"] for r in regions], [0])
        r = regions[0]
        self.assertLessEqual(r["y"], 230)
        self.assertGreaterEqual(r["y"] + r["h"], 325)
        later = [x for x in layout if md[x["start"]:x["end"]] == "Go live."]
        self.assertEqual((later[0]["x"], later[0]["y"]), (160, 325))


class MarkdownTests(unittest.TestCase):
    def test_html(self):
        md = ("# Title\n\nSome **bold**, *italic*, `code` and a [link](https://example.com) \\* star.\nNext line\n\n"
              "1. one\n2. two\n\n| A | B |\n|---|---|\n| x \\| y | z |\n\n![Fig](figures/a.png)\n\n> quoted")
        html = markdown.to_html(md, image_src=lambda s: "/img/" + s)
        self.assertIn("<h1>Title</h1>", html)
        self.assertIn("Some <strong>bold</strong>, <em>italic</em>, <code>code</code> and a "
                      '<a href="https://example.com">link</a> * star.<br>\nNext line', html)
        self.assertIn("<ol><li>one</li><li>two</li></ol>", html)
        self.assertIn("<td>x | y</td>", html)
        self.assertIn('<img src="/img/figures/a.png" alt="Fig">', html)
        self.assertIn("<blockquote><p>quoted</p></blockquote>", html)

    def test_unsafe_links_are_dropped(self):
        self.assertNotIn("javascript", markdown.to_html("[x](javascript:alert(1))"))


class DocxWriterTests(PrepTestCase):
    def test_round_trip_keeps_structure(self):
        figs = self.tmp / "figures"
        figs.mkdir()
        (figs / "a.png").write_bytes(PNG)
        md = ("# Offer\n\nOur **Basic** plan is *cheap*. See [pricing](https://example.com/p).\n\n## Steps\n\n"
              "1. Pick a plan\n2. Sign\n\n- loose bullet\n\n| Plan | Price |\n|---|---|\n| Basic | €12 |\n\n"
              "![Figure 1](figures/a.png)")
        out = self.tmp / "out.docx"
        docx.write(md, out, lambda src: figs / src.split("/")[-1])
        with zipfile.ZipFile(out) as zf:
            self.assertIn("word/media/image1.png", zf.namelist())
            self.assertIn("Heading1", zf.read("word/document.xml").decode())
        back = extract.docx_markdown(out)
        self.assertIn("# Offer", back)
        self.assertIn("Our **Basic** plan is *cheap*. See [pricing](https://example.com/p).", back)
        self.assertIn("## Steps", back)
        self.assertIn("1. Pick a plan\n1. Sign", back)
        self.assertIn("- loose bullet", back)
        self.assertIn("| **Plan** | **Price** |\n|---|---|\n| Basic | €12 |", back)


class HtmlMarkdownTests(unittest.TestCase):
    def test_structure(self):
        md = extract.html_markdown(
            "<h2>Plan</h2><p>Hi <strong>Anna</strong>, see <a href='https://x.io'>this</a>.<br>Thanks</p>"
            "<ul><li>One</li><li><em>Two</em></li></ul><table><tr><th>A</th><th>B</th></tr><tr><td>1</td><td>2</td></tr></table>"
            "<blockquote><p>Earlier message</p></blockquote><script>evil()</script>")
        self.assertEqual(md, "## Plan\n\nHi **Anna**, see [this](https://x.io).\nThanks\n\n- One\n- *Two*\n\n"
                             "| A | B |\n|---|---|\n| 1 | 2 |\n\n> Earlier message")


class OutputTests(PrepTestCase):
    def session(self, kind, fmt="markdown"):
        src = self.tmp / f"brief.{ 'pdf' if kind == 'pdf' else kind}"
        src.write_text("x", encoding="utf-8")
        sid = store.new_session_id("brief")
        sess = {"id": sid, "title": "Brief", "format": fmt, "kind": kind, "source_file": str(src), "output_base": None}
        figs = store.session_dir(sid) / "figures"
        figs.mkdir(parents=True)
        (figs / "p1-1.png").write_bytes(PNG)
        return sess

    def test_markdown_copy_takes_its_figures_along(self):
        sess = self.session("md")
        res = output.write(sess, "# Brief\n\n![Figure 1](figures/p1-1.png)\n")
        self.assertEqual(res["files"], [str(self.tmp / "brief.prepped.md")])
        self.assertIn("](brief.prepped-figures/p1-1.png)", (self.tmp / "brief.prepped.md").read_text())
        self.assertTrue((self.tmp / "brief.prepped-figures" / "p1-1.png").exists())

    def test_pdf_input_gets_a_pdf_too(self):
        sess = self.session("pdf")
        with mock.patch.object(output, "print_pdf", lambda html, out, profile: out.write_bytes(b"%PDF") and None):
            res = output.write(sess, "# Brief\n")
        self.assertEqual(sorted(Path(f).name for f in res["files"]), ["brief.prepped.md", "brief.prepped.pdf"])

    def test_docx_input_gets_a_real_docx(self):
        sess = self.session("docx")
        res = output.write(sess, "# Brief\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        self.assertIn(str(self.tmp / "brief.prepped.docx"), res["files"])
        self.assertIn("| A | B |", extract.docx_markdown(self.tmp / "brief.prepped.docx").replace("**", ""))

    def test_text_session_stays_text_and_never_overwrites_the_original(self):
        sess = self.session("txt", fmt="text")
        res = output.write(sess, "plain text\n")
        self.assertEqual(res["files"], [str(self.tmp / "brief.prepped.txt")])
        with self.assertRaises(store.PrepError):
            output.write(sess, "x", out=str(self.tmp / "brief.txt"))


def fetch(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, b""


class WindowImageTests(PrepTestCase):
    def test_figures_are_served_behind_the_token(self):
        code, res = self.cli("new", "--segments", "--title", "Doc", "--markdown", stdin="# Doc\n\n![Figure 1](figures/p1-1.png)\n\nEnd.\n")
        sid = res["session"]
        figs = store.session_dir(sid) / "figures"
        figs.mkdir()
        (figs / "p1-1.png").write_bytes(PNG)
        self.cli("segment", "--session", sid, stdin=json.dumps([{"title": "All", "starts_with": "# Doc"}]))

        def act(u):
            html = u.page()[1]
            data = json.loads(html.split('type="application/json">')[1].split("</script>")[0])
            u.log.append(data["format"])
            u.log.append(fetch(u.base + data["figures"]["p1-1.png"]))
            u.log.append(fetch(u.base + "/fig/p1-1.png?t=wrong")[0])
            u.answer({"action": "keep"})
        user = User(act)
        res = window.ask(sid, opener=user, timeout=10)
        self.assertEqual(res["status"], "answered")
        self.assertEqual(user.log[0], "markdown")
        self.assertEqual(user.log[1], (200, PNG))
        self.assertEqual(user.log[2], 403)


if __name__ == "__main__":
    unittest.main()
