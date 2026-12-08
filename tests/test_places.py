"""Where a finished document can go: the connections Claude reports, the kind of document, and what the answer carries."""

import json

from helpers import PrepTestCase  # first: it puts preplib on the path
from test_page import DOC
from test_textpage import MAIL

from preplib import page, places, store


class PlacesTests(PrepTestCase):
    def test_claude_reports_its_connections(self):
        code, res = self.cli("places", stdin=json.dumps({"gmail": "on", "drive": "signin", "m365": "none"}))
        self.assertEqual((code, res["places"]["drive"]), (0, "signin"))
        self.assertEqual(self.cli("places", "--show")[1]["places"], {"gmail": "on", "drive": "signin", "m365": "none"})
        code, res = self.cli("places", stdin=json.dumps({"gmail": "maybe"}))
        self.assertEqual(code, 2)  # a state it doesn't know

    def test_the_kind_of_a_document(self):
        def kind(src, source, textpage=False):
            return page.kind_of({"id": "x", "source_file": source, "textpage": textpage}, page.tag(src)[0])
        self.assertEqual(kind(DOC, "/a/offer.html"), "page")
        deck = "<html><head><style>@page { size: 1280px 720px; }</style></head><body>" + "".join(
            f'<section class="slide"><h1>S{i}</h1><p>t</p></section>' for i in range(4)) + "</body></html>"
        self.assertEqual(kind(deck, "/a/deck.html"), "presentation")
        table = "<html><body><h1>Budget</h1><table>" + "".join(f"<tr><td>L{i}</td><td>{i}</td></tr>" for i in range(8)) + "</table></body></html>"
        self.assertEqual(kind(table, "/a/budget.html"), "spreadsheet")
        self.assertEqual(kind("<p>a</p>", "/a/b.csv", True), "spreadsheet")
        self.assertEqual(kind('<div class="subj">Hi</div><p>x</p>', "/a/m.eml", True), "email")
        self.assertEqual(kind("<p>Notes</p><p>more</p>", "/a/notes.md", True), "document")

    def test_a_finish_carries_where_it_goes(self):
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        sid = self.cli("new", "--file", str(mail))[1]["session"]
        sess = store.load_session(sid)
        res = page.apply_answer(sess, {"action": "page", "off": [], "comments": [], "finish": True, "next": "  copy Bence  ", "then": [
            {"place": "gmail-reply", "send": "yes", "reply_all": True, "to": "x@y.z"},  # send only when it's true; no field it doesn't have
            {"place": "gmail-reply"},  # once
            {"place": "nowhere"}, "gdoc",
            {"place": "gdoc", "folder": "  Reports  "}]})
        self.assertEqual(res["action"], "finish")
        self.assertEqual(res["deliver"], {"then": [{"place": "gmail-reply", "send": False, "reply_all": True}, {"place": "gdoc", "folder": "Reports"}],
                                          "next": "copy Bence"})
        self.assertIsNone(places.deliver({"then": [], "next": " "}))  # nothing more than the file beside the original
        sess = store.load_session(sid)
        res = page.apply_answer(sess, {"action": "page", "off": [], "comments": [{"id": "e03", "text": "Shorter"}], "then": [{"place": "gdoc"}]})
        self.assertNotIn("deliver", res)  # a round to rework goes nowhere yet
