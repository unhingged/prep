import json
import re
from pathlib import Path
from unittest import mock

from helpers import PrepTestCase
from test_page import DOC
from test_textpage import MAIL
from test_window import User, request

from preplib import bundle, output, page, store, window


class BundleTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        self.html = self.tmp / "offer.html"
        self.html.write_text(DOC.replace("@page { size: A4; margin: 20mm 18mm; }", ""), encoding="utf-8")
        self.mail = self.tmp / "pricing.txt"
        self.mail.write_text(MAIL, encoding="utf-8")
        code, res = self.cli("new", "--file", str(self.html), "--file", str(self.mail))
        self.assertEqual(code, 0, res)
        self.res, self.sid = res, res["session"]
        self.kids = [d["session"] for d in res["docs"]]

    def test_one_prep_two_documents(self):
        self.assertEqual((self.res["mode"], [d["title"] for d in self.res["docs"]]), ("bundle", ["offer", "pricing"]))
        code, rows = self.cli("list")
        self.assertEqual([(r["session"], r["what"]) for r in rows], [(self.sid, "2 documents")])  # its documents stay inside
        self.assertEqual(store.resolve_session("last"), self.sid)

    def test_each_document_is_sent_on_its_own(self):
        seen = {}

        def act(u):
            seen["shell"] = u.page()[1]
            seen["doc"] = request(f"{u.base}/p/{u.token}/{self.kids[1]}/")
            seen["thumb"] = request(f"{u.base}/p/{u.token}/{self.kids[0]}/?thumb=1")
            seen["draft"] = request(f"{u.base}/draft?doc={self.kids[1]}", json.dumps({"off": [], "comments": [{"id": "e05", "text": "Warmer"}]}).encode(),
                                    {"Content-Type": "application/json", "X-Prep-Token": u.token})[0]
            u.answer({"action": "bundle", "docs": {"2": {"action": "page", "off": [], "comments": [
                {"id": "e05", "text": "Warmer", "quote": "Hi", "start": 0, "end": 2}]}}})  # only the email is sent
        res = window.ask(self.sid, opener=User(act), timeout=10)
        self.assertIn('id="prep-data"', seen["shell"])
        self.assertIn('"embedded": true', seen["doc"][1])
        self.assertNotIn("<script nonce", seen["thumb"][1])
        self.assertEqual(seen["draft"], 204)
        self.assertEqual((res["status"], res["action"]), ("answered", "rework"))
        self.assertEqual([(d["doc"], d["session"], d["action"]) for d in res["docs"]], [(2, self.kids[1], "rework")])
        self.assertEqual(res["docs"][0]["comments"][0]["asks"], [{"comment": "Warmer", "quote": "Hi"}])
        self.assertEqual(res["open"], ["offer"])  # the other document is still in review
        self.assertIn("that document's own session", res["next"])

        nr = window.ask(self.sid, opener=User(lambda u: None))
        self.assertEqual((nr["status"], nr["docs"][0]["session"]), ("needs-rework", self.kids[1]))
        code, rw = self.cli("rework", "--session", self.kids[1], "--el", "e05", stdin="<p>Hello Anna,</p>")
        self.assertEqual(code, 0, rw)

        finish = lambda n: User(lambda u: u.answer({"action": "bundle", "docs": {n: {"action": "page", "off": [], "comments": []}}}))  # noqa: E731
        res = window.ask(self.sid, opener=finish("1"), timeout=10)
        self.assertEqual(([(d["doc"], d["action"]) for d in res["docs"]], res["open"]), ([(1, "finish")], ["pricing"]))
        code, out = self.cli("assemble", "--session", self.kids[0])  # a finished document is written right away
        self.assertEqual([Path(f).name for f in out["files"]], ["offer.prepped.html"])

        res = window.ask(self.sid, opener=finish("2"), timeout=10)
        self.assertEqual(([(d["doc"], d["action"]) for d in res["docs"]], res["open"]), ([(2, "finish")], []))
        self.cli("assemble", "--session", self.kids[1])
        self.assertIn("Hello Anna,", (self.tmp / "pricing.prepped.txt").read_text(encoding="utf-8"))

        res = window.ask(self.sid, opener=User(lambda u: None))
        self.assertEqual((res["status"], res["to_write"]), ("done", []))
        self.assertEqual(store.load_session(self.sid)["state"], "done")

    def test_leaving_stops_every_document(self):
        res = window.ask(self.sid, opener=User(lambda u: u.answer({"action": "abandon"})), timeout=10)
        self.assertEqual(res["action"], "abandon")
        self.assertEqual([store.load_session(k)["state"] for k in self.kids], ["abandoned", "abandoned"])
        code, res = self.cli("reopen", "--session", self.sid)
        self.assertEqual((code, res["reopened"]), (0, True))
        self.assertEqual(store.resolve_session(None), self.sid)

    def test_adding_a_document(self):
        other = self.tmp / "notes.md"
        other.write_text("# Notes\n\nShip on Friday.\n", encoding="utf-8")
        code, res = self.cli("add", "--session", self.sid, "--file", str(other))
        self.assertEqual((code, len(res["docs"])), (0, 3))
        code, single = self.cli("new", "--file", str(other), "--title", "Solo")
        code, res = self.cli("add", "--session", single["session"], "--file", str(self.mail))
        self.assertEqual((res["mode"], [d["title"] for d in res["docs"]]), ("bundle", ["Solo", "pricing"]))

    def test_forgetting_a_prep_takes_its_documents(self):
        self.cli("forget", "--session", self.sid, "--yes")
        self.assertFalse(any(store.session_dir(k).exists() for k in self.kids))
