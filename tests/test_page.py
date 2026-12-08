import json
import re
import unittest
from pathlib import Path
from unittest import mock

from helpers import PrepTestCase
from test_window import User, request

from preplib import output, page, store, window
from preplib.store import PrepError

DOC = """<!doctype html>
<html><head><style>@page { size: A4; margin: 20mm 18mm; } body { font: 14px sans-serif; }</style>
<script>alert(1)</script></head>
<body>
<div class="cover"><h1>Offer</h1><p class="sub">for Anna</p></div>
<section>
  <h2>Plans</h2>
  <p>Our Basic plan is &euro;12. <a href="#x">See more</a></p>
  <ul>
    <li>Basic</li>
    <li>Pro</li>
  </ul>
  <table><thead><tr><th>Plan</th><th>Price</th></tr></thead>
  <tr><td>Basic</td><td>€12</td></tr>
  <tr><td>Pro</td><td>€29</td></tr></table>
  <div class="band"><div><b>when</b>Now</div><div><b>who</b>Us</div></div>
  <img src="logo.png">
</section>
</body></html>
"""


def ids(src):
    return {e["id"]: (e["kind"], e["text"]) for e in page.elements(src)}


class TagTests(unittest.TestCase):
    def setUp(self):
        self.src, self.next = page.tag(DOC)

    def test_blocks_get_ids_in_document_order(self):
        got = [(e["id"], e["tag"], e["kind"]) for e in page.elements(self.src)]
        self.assertEqual(got, [
            ("e01", "div", "block"), ("e02", "h1", "heading"), ("e03", "p", "paragraph"),
            ("e04", "section", "section"), ("e05", "h2", "heading"), ("e06", "p", "paragraph"),
            ("e07", "ul", "list"), ("e08", "li", "item"), ("e09", "li", "item"),
            ("e10", "table", "table"), ("e11", "tr", "row"), ("e12", "tr", "row"), ("e13", "tr", "row"),
            ("e14", "div", "block"), ("e15", "div", "block"), ("e16", "div", "block"), ("e17", "img", "image")])
        self.assertEqual(self.next, 18)
        self.assertEqual(ids(self.src)["e06"][1], "Our Basic plan is €12. See more")
        self.assertEqual(page.elements(self.src)[8]["parent"], "e07")

    def test_only_attributes_are_added(self):
        self.assertEqual(page.strip_ids(self.src), DOC)
        self.assertEqual(page.tag(self.src, self.next), (self.src, self.next))
        self.assertNotIn("data-prep", self.src.split("<body>")[0])

    def test_duplicate_ids_are_renumbered(self):
        dup = self.src.replace('<li data-prep="e09">', '<li data-prep="e08">')
        out, nxt = page.tag(dup, self.next)
        self.assertEqual([e["id"] for e in page.elements(out)][7:9], ["e08", "e18"])

    def test_paper(self):
        self.assertEqual(page.paper(DOC), {"width": "210mm", "height": "297mm", "top": "20mm", "right": "18mm", "bottom": "20mm", "left": "18mm"})
        self.assertEqual(page.paper("<style>@page { size: A4 landscape; margin: 1in 2in 3in 4in }</style>"),
                         {"width": "297mm", "height": "210mm", "top": "1in", "right": "2in", "bottom": "3in", "left": "4in"})
        self.assertIsNone(page.paper("<p>x</p>"))


class EditTests(unittest.TestCase):
    def setUp(self):
        self.src, self.next = page.tag(DOC)

    def test_off_parts_go_with_their_line(self):
        out = page.strip_ids(page.without(self.src, ["e09", "e03"]))
        self.assertIn("<li>Basic</li>\n  </ul>", out)
        self.assertNotIn("Pro</li>", out)
        self.assertIn("<h1>Offer</h1></div>", out)

    def test_a_group_whose_parts_are_all_off_goes_too(self):
        out = page.without(self.src, ["e08", "e09", "e12", "e13"])
        self.assertNotIn("<ul", out)
        self.assertNotIn("<table", out)  # the header row alone doesn't keep a table
        self.assertIn("<h2", out)

    def test_replace_keeps_the_id_and_inner_ids_it_owned(self):
        new = '<ul class="x" data-prep="e01"><li data-prep="e08">Basic, €12</li><li data-prep="e02">Team</li></ul>'
        out = page.replace(self.src, "e07", new)
        out, _ = page.tag(out, self.next)
        got = ids(out)
        self.assertEqual(got["e07"][0], "list")
        self.assertEqual(got["e08"][1], "Basic, €12")
        self.assertEqual(got["e18"][1], "Team")  # e02 belongs to the cover, so it got a new id
        self.assertEqual(got["e02"][1], "Offer")

    def test_replace_takes_one_element(self):
        with self.assertRaisesRegex(PrepError, "rework its parent e07"):
            page.replace(self.src, "e08", "<li>a</li><li>b</li>")
        with self.assertRaises(PrepError):
            page.replace(self.src, "e99", "<p>x</p>")


class PageFlowTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        build = self.tmp / "out" / "build"
        build.mkdir(parents=True)
        (build / "offer.html").write_text(DOC, encoding="utf-8")
        self.pdf = self.tmp / "out" / "offer.pdf"
        self.pdf.write_bytes(b"%PDF-1.4")
        code, res = self.cli("new", "--file", str(self.pdf))
        self.assertEqual(code, 0, res)
        self.res = res
        self.sid = res["session"]

    def ask(self, answer, log=None):
        def act(u):
            body = request(f"{u.base}/p/{u.token}/{self.sid}/")[1]  # the page itself, inside the shared window
            if log is not None:
                log.append(body)
            u.answer(answer)
        return window.ask(self.sid, opener=User(act), timeout=10)

    def test_a_pdf_built_from_html_is_reviewed_as_that_page(self):
        self.assertEqual(self.res["mode"], "page")
        self.assertTrue(self.res["html"].endswith("build/offer.html"))
        self.assertEqual(self.res["elements"], 17)
        self.assertEqual(self.res["outline"][1], {"id": "e02", "kind": "heading", "depth": 1, "text": "Offer"})

    def test_the_page_keeps_its_own_html_and_scripts_stay_off(self):
        seen = []
        captured = {}

        def act(u):
            import urllib.request
            with urllib.request.urlopen(f"{u.base}/p/{u.token}/{self.sid}/", timeout=5) as r:
                captured["csp"] = r.headers["Content-Security-Policy"]
                seen.append(r.read().decode("utf-8"))
            u.answer({"action": "page", "off": [], "comments": [], "finish": True})
        window.ask(self.sid, opener=User(act), timeout=10)
        body = seen[0]
        nonce = re.search(r'<script nonce="([^"]+)">', body).group(1)
        self.assertIn(f"script-src 'nonce-{nonce}'", captured["csp"])
        self.assertIn("<script>alert(1)</script>", body)  # still there, but the CSP doesn't let it run
        self.assertIn('<h1 data-prep="e02">Offer</h1>', body)
        data = json.loads(body.split('id="prep-data">')[1].split("</script>")[0])
        self.assertEqual((data["round"], data["paper"]["width"], len(data["elements"])), (1, "210mm", 17))

    def test_rounds_then_assemble(self):
        res = self.ask({"action": "page", "off": ["e09", "e14", "nope"],
                        "comments": [{"id": "e06", "text": "Make it shorter", "quote": "See more"}], "note": ""})
        self.assertEqual((res["status"], res["action"], res["off"]), ("answered", "rework", ["e09", "e14"]))
        self.assertEqual((res["comments"][0]["id"], res["comments"][0]["asks"][0]["quote"]), ("e06", "See more"))
        self.assertIn('data-prep="e06"', res["comments"][0]["html"])
        self.assertEqual(window.ask(self.sid, opener=User(lambda u: None))["status"], "needs-rework")

        code, err = self.cli("rework", "--session", self.sid, "--el", "e06", stdin="<p>Basic: €12.</p>\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(err["left"], [])

        log = []
        res = self.ask({"action": "page", "off": ["e09", "e14"], "comments": [], "finish": True}, log)
        self.assertEqual(res["action"], "finish")
        data = json.loads(log[0].split('id="prep-data">')[1].split("</script>")[0])
        self.assertEqual(data["round"], 2)
        self.assertIn("our basic plan", data["changed"]["e06"]["original"].lower())
        self.assertEqual(data["changed"]["e06"]["asked"], ["Make it shorter"])

        with mock.patch.object(output, "print_pdf", lambda html, out, profile: out.write_bytes(b"%PDF") and None):
            code, res = self.cli("assemble", "--session", self.sid)
        self.assertEqual(code, 0, res)
        names = sorted(Path(f).relative_to(self.tmp.resolve()).as_posix() for f in res["files"])
        self.assertEqual(names, ["out/build/offer.prepped.html", "out/offer.prepped.pdf"])
        final = (self.tmp / "out/build/offer.prepped.html").read_text(encoding="utf-8")
        self.assertIn("<p>Basic: €12.</p>", final)
        self.assertNotIn("Pro</li>", final)
        self.assertNotIn('class="band"', final)
        self.assertNotIn("data-prep", final)
        changes = Path(res["changes"]).read_text(encoding="utf-8")
        self.assertIn("e14 (block)", changes)
        self.assertIn("asked: Make it shorter", changes)

    def test_several_comments_on_one_part(self):
        res = self.ask({"action": "page", "off": [], "comments": [
            {"id": "e06", "text": "Name the plan", "quote": "Basic", "start": 4, "end": 9},
            {"id": "e06", "text": "Monthly?", "quote": "€12", "start": 18, "end": 21},
            {"id": "e06", "text": "Shorter overall"},
            {"id": "e09", "text": "Drop the tier"}]})
        self.assertEqual([c["id"] for c in res["comments"]], ["e06", "e09"])
        self.assertEqual(res["comments"][0]["asks"], [{"comment": "Name the plan", "quote": "Basic"},
                                                      {"comment": "Monthly?", "quote": "€12"},
                                                      {"comment": "Shorter overall", "quote": ""}])
        sess = store.load_session(self.sid)
        self.assertEqual(sess["page"]["requests"][0]["start"], 4)
        page.rework(sess, "e06", "<p>Our Basic plan is €12 a month.</p>", None)  # one rework answers all three
        self.assertEqual([r["id"] for r in sess["page"]["requests"]], ["e09"])
        self.assertEqual(sess["page"]["changed"]["e06"]["asked"], ["Name the plan", "Monthly?", "Shorter overall"])

    def test_a_comment_on_an_area_of_an_image(self):
        bad = [{"x": 0.2}, {"x": 0.2, "y": 0.1, "w": 0, "h": 0.5}, {"x": -1, "y": 0, "w": 0.5, "h": 0.5}, "0,0,1,1"]
        res = self.ask({"action": "page", "off": [], "comments": [
            {"id": "e17", "text": "Use the dark logo", "area": {"x": 0.1, "y": 0.25, "w": 0.95, "h": 0.5}},
            *({"id": "e17", "text": f"Bad {i}", "area": a} for i, a in enumerate(bad))]})
        asks = res["comments"][0]["asks"]
        self.assertEqual(asks[0], {"comment": "Use the dark logo", "quote": "", "area": {"x": 0.1, "y": 0.25, "w": 0.9, "h": 0.5}})  # kept inside it
        self.assertEqual([("area" in a) for a in asks[1:]], [False] * len(bad))  # not an area: a comment on all of it
        page.save_draft(self.sid, 2, {"comments": [{"id": "e17", "text": "x", "area": {"x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2}}, {"id": "e17", "text": "y", "area": "no"}]})
        kept = store.read_json(page._draft_path(self.sid, 2))["comments"]
        self.assertEqual([c.get("area") for c in kept], [{"x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2}, None])

    def test_one_comment_on_several_parts(self):
        res = self.ask({"action": "page", "off": [], "comments": [
            {"id": "e13", "text": "Merge them", "group": 4}, {"id": "e12", "text": "Merge them", "group": 4},
            {"id": "e06", "text": "Shorter", "group": 9}, {"id": "e05", "text": "Capitalise", "group": True}]})
        asks = {c["id"]: c["asks"] for c in res["comments"]}
        self.assertEqual(asks["e12"], [{"comment": "Merge them", "quote": "", "with": ["e13"]}])  # each part, with the others named
        self.assertEqual(asks["e13"], [{"comment": "Merge them", "quote": "", "with": ["e12"]}])
        self.assertEqual((asks["e06"], asks["e05"]), ([{"comment": "Shorter", "quote": ""}], [{"comment": "Capitalise", "quote": ""}]))
        page.save_draft(self.sid, 2, {"comments": [{"id": "e08", "text": "x", "group": 3}, {"id": "e09", "text": "x", "group": "3"}]})
        self.assertEqual([c.get("group") for c in store.read_json(page._draft_path(self.sid, 2))["comments"]], [3, None])

        sess = store.load_session(self.sid)
        for el, html in (("e05", "<h2>PLANS</h2>"), ("e06", "<p>Basic: €12.</p>")):
            page.rework(sess, el, html, None)
        got = page.rework(sess, "e10", "<table><thead><tr><th>Plan</th><th>Price</th></tr></thead><tr><td>Basic or Pro</td><td>€12 or €29</td></tr></table>",
                          "Merged.")  # merged in the table around them
        self.assertEqual((got["answered"], got["left"]), (["e12", "e13"], []))
        self.assertEqual(sess["page"]["changed"]["e10"]["asked"], ["Merge them"])
        self.assertEqual(sess["page"]["round"], 2)  # every comment answered: the next round

    def test_restore_and_a_note(self):
        self.ask({"action": "page", "off": [], "comments": [{"id": "e05", "text": "Capitalise"}]})
        self.cli("rework", "--session", self.sid, "--el", "e05", "--reply", "Done", stdin="<h2>PLANS</h2>")
        res = self.ask({"action": "page", "off": [], "comments": [], "restore": ["e05"], "note": "Less formal"})
        self.assertEqual((res["action"], res["restored"]), ("rework", ["e05"]))
        self.assertIn("outline", res)
        self.assertIn('<h2 data-prep="e05">Plans</h2>', page.load(self.sid))
        code, _ = self.cli("rework", "--session", self.sid, "--el", "note", stdin="<p>x</p>")
        self.assertEqual(code, 2)
        code, res = self.cli("rework", "--session", self.sid, "--el", "note", "--none", "--reply", "Nothing formal to change")
        self.assertEqual((code, res["left"]), (0, []))
        self.assertEqual(store.load_session(self.sid)["page"]["replies"]["note"], "Nothing formal to change")

    def test_unsent_marks_survive_a_closed_window(self):
        def act(u):
            from test_window import request
            u.page()
            u.log.append(request(f"{u.base}/draft?doc={self.sid}", json.dumps({"off": ["e09"], "comments": [["e06", {"text": "Shorter", "quote": ""}]],
                                                                 "note": "", "drawer": True}).encode(),
                                 {"Content-Type": "application/json", "X-Prep-Token": u.token})[0])
            u.log.append(request(u.base + "/draft", b"{}", {"X-Prep-Token": "wrong"})[0])
            u.close()
        user = User(act)
        self.assertEqual(window.ask(self.sid, opener=user, timeout=10)["status"], "dismissed")
        self.assertEqual(user.log, [204, 403])
        log = []
        self.ask({"action": "page", "off": [], "comments": [], "finish": True}, log)
        data = json.loads(log[0].split('id="prep-data">')[1].split("</script>")[0])
        self.assertEqual(data["draft"]["off"], ["e09"])
        self.assertEqual(data["draft"]["comments"], [{"id": "e06", "text": "Shorter", "quote": ""}])  # older drafts convert
        self.assertIsNone(page.load_draft(self.sid, 1))  # an answer clears it

    def test_segments_flag_and_plain_html(self):
        code, res = self.cli("new", "--file", str(self.pdf), "--segments")
        self.assertNotEqual(res.get("mode"), "page")
        plain = self.tmp / "mail.html"
        plain.write_text("<p>Hello</p><ul><li>One</li></ul>", encoding="utf-8")
        code, res = self.cli("new", "--file", str(plain))  # plain HTML: a text page, built from its Markdown
        self.assertEqual((code, res.get("mode"), res["format"]), (0, "page", "markdown"))


if __name__ == "__main__":
    unittest.main()
