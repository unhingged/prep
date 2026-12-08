import unittest
import zipfile
from unittest import mock

from helpers import PrepTestCase

from preplib import extract

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def para(text, style=None, numbered=False):
    ppr = ""
    if style or numbered:
        ppr = "<w:pPr>" + (f'<w:pStyle w:val="{style}"/>' if style else "") + \
              ("<w:numPr><w:ilvl w:val=\"0\"/><w:numId w:val=\"1\"/></w:numPr>" if numbered else "") + "</w:pPr>"
    return f"<w:p>{ppr}<w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"


class ExtractTests(PrepTestCase):
    def test_docx_headings_lists_and_tables(self):
        body = (para("Quarterly offer", "Title") + para("Prices", "Heading2") + para("Two plans are available.")
                + para("Basic", numbered=True) + para("Pro", numbered=True)
                + "<w:tbl><w:tr><w:tc>" + para("Plan") + "</w:tc><w:tc>" + para("€/month") + "</w:tc></w:tr>"
                + "<w:tr><w:tc>" + para("Basic") + "</w:tc><w:tc>" + para("12") + "</w:tc></w:tr></w:tbl>")
        xml = f'<?xml version="1.0"?><w:document xmlns:w="{W_NS}"><w:body>{body}</w:body></w:document>'
        path = self.tmp / "offer.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("word/document.xml", xml)
        res = extract.extract(path)
        self.assertEqual(res["method"], "docx")
        self.assertEqual(res["text"], "# Quarterly offer\n\n## Prices\n\nTwo plans are available.\n\n"
                                      "- Basic\n- Pro\n\n| Plan | €/month |\n|---|---|\n| Basic | 12 |\n")

    def test_docx_bullets_typed_as_text_become_a_list(self):
        xml = (f'<?xml version="1.0"?><w:document xmlns:w="{W_NS}"><w:body>'
               + para("Intro") + para("•\tOne") + para("•\tTwo") + "</w:body></w:document>")
        path = self.tmp / "typed.docx"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("word/document.xml", xml)
        self.assertEqual(extract.extract(path)["text"], "Intro\n\n- One\n- Two\n")

    def test_plain_text_is_normalized(self):
        path = self.tmp / "notes.md"
        path.write_bytes("Line one   \r\n\r\n\r\n\r\nLine two\f".encode("utf-8"))
        self.assertEqual(extract.extract(path)["text"], "Line one\n\nLine two\n")

    def test_html_without_textutil(self):
        path = self.tmp / "page.html"
        path.write_text("<html><head><style>p{}</style></head><body><h1>Title</h1>"
                        "<p>Hello &amp; welcome</p><ul><li>One</li><li>Two</li></ul></body></html>", encoding="utf-8")
        with mock.patch("shutil.which", return_value=None):
            text = extract.extract(path)["text"]
        self.assertEqual(text, "# Title\n\nHello & welcome\n\n- One\n- Two\n")

    def test_eml_keeps_headers_and_body(self):
        raw = ("From: Anna <anna@example.com>\r\nTo: Zoli <z@example.com>\r\nSubject: Offer\r\n"
               "Content-Type: text/plain; charset=utf-8\r\n\r\nHi Zoli,\r\nsounds good.\r\n").encode("utf-8")
        path = self.tmp / "mail.eml"
        path.write_bytes(raw)
        text = extract.extract(path)["text"]
        self.assertTrue(text.startswith("From: Anna <anna@example.com>\nTo: Zoli <z@example.com>\nSubject: Offer"))
        self.assertIn("Hi Zoli,\nsounds good.", text)

    def test_eml_without_a_charset_is_read_as_utf8(self):
        path = self.tmp / "mail.eml"
        path.write_bytes("From: Zoltán <z@example.com>\nSubject: Hi\n\nBest,\nZoltán Kovács\n".encode("utf-8"))
        self.assertIn("Best,\nZoltán Kovács", extract.extract(path)["text"])
        path.write_bytes("Subject: Hi\n\nÜdv, Zoltán\n".encode("latin-1"))  # not UTF-8: Latin-1
        self.assertIn("Üdv, Zoltán", extract.extract(path)["text"])

    def test_pdf_without_tools_asks_for_the_read_tool(self):
        path = self.tmp / "doc.pdf"
        path.write_bytes(b"%PDF-1.4\n")
        with mock.patch("shutil.which", return_value=None), mock.patch.object(extract, "_pypdf", return_value=None):
            # no swiftc, no pdftotext, no osascript
            res = extract.extract(path)
            self.assertEqual(res["needs"], "read-tool")
            code, out = self.cli("new", "--segments", "--file", str(path))
        self.assertEqual(out["needs"], "read-tool")

    def test_text_read_with_the_read_tool_keeps_the_source_file(self):
        pdf = self.tmp / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        code, out = self.cli("new", "--segments", "--source-file", str(pdf), stdin="Page one text.\n")
        self.assertEqual((out["method"], out["title"]), ("read-tool", "doc"))

    def test_pdf_running_headers_are_removed_and_wrapped_lines_rejoined(self):
        page = ("acme · offer\npage {n} / 3\n"
                "This {w} paragraph was wrapped by the PDF at its column width and it\n"
                "continues on the {w} line until it ends here.\n"
                "Short {w} line stays.\n- a {w} bullet stays")
        raw = "\f".join(page.format(n=n, w=w) for n, w in ((1, "first"), (2, "second"), (3, "third")))
        text = extract.reflow(extract.strip_running(raw))
        self.assertNotIn("acme · offer", text)
        self.assertNotIn("page 2 / 3", text)
        self.assertIn("column width and it continues on the second line until it ends here.\nShort second line stays.\n- a second bullet", text)

    def test_pdf_falls_back_to_pdfkit(self):
        path = self.tmp / "doc.pdf"
        path.write_bytes(b"%PDF-1.4\n")
        with mock.patch.object(extract.pdf_layout, "read_pages", return_value=None), \
                mock.patch.object(extract, "_pdftotext", return_value=None), \
                mock.patch.object(extract, "_pypdf", return_value=None), \
                mock.patch.object(extract, "_pdfkit", return_value="Hello from PDFKit, ﬁne.\n"):
            res = extract.extract(path)
        self.assertEqual((res["method"], res["format"], res["text"]), ("pdfkit", "text", "Hello from PDFKit, fine.\n"))

    def test_unknown_suffix_is_an_error(self):
        path = self.tmp / "image.png"
        path.write_bytes(b"\x89PNG")
        with self.assertRaises(extract.PrepError):
            extract.extract(path)


if __name__ == "__main__":
    unittest.main()
