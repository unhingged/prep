"""Keeping a document in sync with a copy elsewhere (Google Docs, Sheets, Slides): what to send, what came back, where each
comment lands, the comments in Office files, and how the window and `ask` ask for a sync."""

import csv
import io
import json
import threading
import time
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from helpers import PrepTestCase  # first: it puts preplib on the path
from test_page import DOC
from test_window import request

from preplib import host, officecomments, page, store, sync, window
from preplib.store import PrepError

SHEET = "<html><body><h1>Budget</h1><table>" + "".join(f"<tr><td>Line {i}</td><td>{i * 100}</td></tr>" for i in range(1, 9)) + "</table></body></html>"
DECK = "<html><head><style>@page { size: 1280px 720px; }</style></head><body>" + "".join(
    f'<section class="slide"><h1>Slide {i}</h1><p>Point {i}a</p><p>Point {i}b</p></section>' for i in range(1, 5)) + "</body></html>"


class SyncTestCase(PrepTestCase):
    def new(self, name, html):
        f = self.tmp / name
        f.write_text(html, encoding="utf-8")
        code, res = self.cli("new", "--file", str(f))
        self.assertEqual(code, 0, res)
        return res["session"]

    def pushed(self, sid, comments=None, **kw):
        """Claude's trip: a copy made from this version, and maybe comments read."""
        got = {"pushed": {"url": "https://docs.google.com/document/d/abc/edit", "id": "abc", "name": "Offer"}, **kw}
        if comments is not None:
            got["comments"] = comments
        code, res = self.cli("synced", "--session", sid, stdin=json.dumps(got))
        self.assertEqual(code, 0, res)
        return res


class PlacingTests(SyncTestCase):
    def setUp(self):
        super().setUp()
        self.sid = self.new("offer.html", DOC)
        sync.connect(self.sid, "gdocs")
        self.cli("sync", "--session", self.sid)
        self.pushed(self.sid)

    def at(self, c):
        return {k: v for k, v in sync.load(self.sid)["comments"][c["id"]].items() if k in ("part", "start", "end", "placed")}

    def test_on_its_words(self):
        self.pushed(self.sid, [{"id": "c1", "author": "Anna", "text": "Monthly?", "quote": "plan is €12"}])
        self.assertEqual(self.at({"id": "c1"}), {"part": "e06", "start": 10, "end": 21, "placed": "exact"})
        # typographic quotes and dashes there, plain ones here (or the other way round): still the same words
        self.pushed(self.sid, [{"id": "c2", "author": "Anna", "text": "?", "quote": "Our  Basic\nplan"}])
        self.assertEqual(self.at({"id": "c2"})["placed"], "exact")

    def test_words_that_appear_twice(self):
        self.pushed(self.sid, [{"id": "c1", "author": "Anna", "text": "Which?", "quote": "Basic"},
                               {"id": "c2", "author": "Anna", "text": "This one", "quote": "Basic", "where": {"nth": 2}}])
        self.assertEqual((self.at({"id": "c1"})["part"], self.at({"id": "c1"})["placed"]), ("e06", "guess"))
        self.assertEqual((self.at({"id": "c2"})["part"], self.at({"id": "c2"})["placed"]), ("e08", "exact"))

    def test_words_changed_since_they_commented(self):
        sess = store.load_session(self.sid)
        sess["page"]["requests"] = [{"id": "e06", "text": "Shorter", "quote": "", "round": 1}]
        page.rework(sess, "e06", "<p>Basic: €12 a month.</p>", None)
        store.save_session(sess)
        # their comment is on the version that was sent; the part is still there, its words aren't
        self.cli("synced", "--session", self.sid, stdin=json.dumps({"comments": [{"id": "c1", "author": "Anna", "text": "Typo", "quote": "See more"}]}))
        self.assertEqual(self.at({"id": "c1"}), {"part": "e06", "start": None, "end": None, "placed": "changed"})

    def test_similar_words_or_nowhere(self):
        self.pushed(self.sid, [{"id": "c1", "author": "Anna", "text": "?", "quote": "Our Basic plan costs €12"},
                               {"id": "c2", "author": "Anna", "text": "?", "quote": "Completely unrelated sentence here"}])
        self.assertEqual((self.at({"id": "c1"})["part"], self.at({"id": "c1"})["placed"]), ("e06", "similar"))
        self.assertEqual(self.at({"id": "c2"}), {"part": None, "start": None, "end": None, "placed": "none"})

    def test_a_cell_a_slide_or_the_whole_document(self):
        self.pushed(self.sid, [{"id": "c1", "author": "Bence", "text": "Check", "where": {"cell": "B3"}},
                               {"id": "c2", "author": "Bence", "text": "Too long", "where": {"slide": 2}},
                               {"id": "c3", "author": "Bence", "text": "Looks good overall"}])
        self.assertEqual(self.at({"id": "c1"}), {"part": "e13", "start": None, "end": None, "placed": "row"})
        self.assertEqual(self.at({"id": "c2"})["part"], "e04")  # no slides: the top-level parts stand in
        self.assertEqual(self.at({"id": "c3"})["placed"], "document")


class RecordTests(SyncTestCase):
    def setUp(self):
        super().setUp()
        self.sid = self.new("offer.html", DOC)

    def test_nothing_to_sync_until_connected(self):
        code, _ = self.cli("sync", "--session", self.sid)
        self.assertEqual(code, 2)
        self.assertFalse(sync.want(self.sid, "now"))
        self.assertIsNone(sync.summary(self.sid))
        with self.assertRaises(PrepError):
            sync.connect(self.sid, "gdocs", "link", "not a link")
        with self.assertRaises(PrepError):
            sync.connect(self.sid, "dropbox")

    def test_connect_push_and_comments(self):
        sync.connect(self.sid, "gdocs", auto=False)
        self.assertEqual(sync.summary(self.sid)["state"], "connecting")
        self.assertTrue(sync.pending(self.sid))
        code, plan = self.cli("sync", "--session", self.sid)
        self.assertEqual((code, plan["push"], plan["connect"]["mode"], plan["why"]), (0, True, "new", "connect"))
        self.assertNotIn("changes", plan)  # nothing was sent yet
        self.assertFalse(sync.pending(self.sid))  # started: it doesn't come back by itself

        res = self.pushed(self.sid, [{"id": "c1", "author": "Anna Kovács", "at": "2026-12-04T09:10:00Z", "text": "Monthly?", "quote": "€12",
                                      "replies": [{"author": "Bence", "text": "Yes"}]}], cursor="2026-12-04T09:10:00Z")
        self.assertEqual((res["pushed"], res["new"], res["unplaced"]), (1, 1, 0))
        s = sync.summary(self.sid)
        self.assertEqual((s["state"], s["url"], s["pushed_round"], s["new"], s["auto"]), ("ok", "https://docs.google.com/document/d/abc/edit", 1, 1, False))
        self.assertEqual(sync.remote(self.sid)[0]["replies"], [{"author": "Bence", "text": "Yes"}])

        sync.act(self.sid, "c1", "seen")
        self.pushed(self.sid, [{"id": "c1", "author": "Anna Kovács", "text": "Monthly?", "quote": "€12"},
                               {"id": "c2", "author": "Bence", "text": "Add the VAT", "quote": "€29"}])
        data = sync.load(self.sid)
        self.assertEqual((data["comments"]["c1"]["state"], data["comments"]["c2"]["state"]), ("seen", "new"))  # what they did here stays
        self.assertEqual(data["cursor"], "2026-12-04T09:10:00Z")

        sync.act(self.sid, "c2", "dismissed")
        self.assertEqual([c["id"] for c in sync.remote(self.sid)], ["c1"])
        self.cli("synced", "--session", self.sid, stdin=json.dumps({"comments": [{"id": "c2", "author": "Bence", "text": "Add the VAT", "quote": "€29"}], "full": True}))
        self.assertEqual(sorted(sync.load(self.sid)["comments"]), ["c2"])  # every open one was listed: c1 was deleted there
        self.cli("synced", "--session", self.sid, stdin=json.dumps({"comments": [{"id": "c2", "author": "Bence", "text": "x", "resolved": True}]}))
        self.assertEqual(sync.remote(self.sid), [])

    def test_replies_go_out_once(self):
        sync.connect(self.sid, "gdocs")
        self.pushed(self.sid, [{"id": "c1", "author": "Anna", "text": "Monthly?", "quote": "€12"}])
        sync.act(self.sid, "c1", "reply", "Yes, per month")
        with self.assertRaises(PrepError):
            sync.act(self.sid, "c1", "reply", "   ")
        plan = self.cli("sync", "--session", self.sid)[1]
        self.assertEqual(plan["outbox"], [{"n": 0, "comment": "c1", "text": "Yes, per month", "by": "you", "at": plan["outbox"][0]["at"]}])
        self.assertEqual(sync.remote(self.sid)[0]["replies"][-1], {"author": "You (from prep)", "text": "Yes, per month", "pending": True})
        res = self.cli("synced", "--session", self.sid, stdin=json.dumps({"replied": [0], "comments": [
            {"id": "c1", "author": "Anna", "text": "Monthly?", "quote": "€12", "replies": [{"author": "Zoli", "text": "Yes, per month"}]}]}))[1]
        self.assertEqual((res["replied"], sync.summary(self.sid)["outbox"]), (1, 0))
        self.assertEqual(sync.remote(self.sid)[0]["replies"], [{"author": "Zoli", "text": "Yes, per month"}])  # not twice

    def test_a_failed_trip_is_recorded_and_doesnt_loop(self):
        sync.connect(self.sid, "gdocs")
        self.cli("sync", "--session", self.sid)
        self.assertFalse(sync.pending(self.sid))
        self.cli("synced", "--session", self.sid, stdin=json.dumps({"error": "Google Drive needs a sign-in"}))
        s = sync.summary(self.sid)
        self.assertEqual((s["state"], s["error"]), ("error", "Google Drive needs a sign-in"))
        self.assertTrue(sync.want(self.sid, "now"))  # Sync now tries again
        self.assertTrue(sync.pending(self.sid))

    def test_autosync_waits_its_turn(self):
        sync.connect(self.sid, "gdocs")
        self.assertFalse(sync.auto_due(self.sid))  # not linked yet
        self.pushed(self.sid)
        self.assertFalse(sync.auto_due(self.sid))
        self.assertTrue(sync.auto_due(self.sid, time.time() + sync.INTERVAL + 1))
        sync.settings(self.sid, auto=False, replies="yes")
        self.assertEqual((sync.load(self.sid)["auto"], sync.load(self.sid)["replies"]), (False, True))
        self.assertFalse(sync.auto_due(self.sid, time.time() + sync.INTERVAL + 1))
        sync.disconnect(self.sid)
        self.assertIsNone(sync.summary(self.sid))


class PlanTests(SyncTestCase):
    def test_a_document_goes_as_html_that_looks_like_it_and_text_then_as_changes(self):
        sid = self.new("offer.html", DOC)
        sync.connect(sid, "gdocs", auto=False)
        sess = store.load_session(sid)
        sess["page"]["off"] = ["e09"]
        store.save_session(sess)
        plan = self.cli("sync", "--session", sid)[1]
        html = Path(plan["files"]["gdoc"]).read_text(encoding="utf-8")
        self.assertNotIn("data-prep", html)
        self.assertNotIn("alert(1)", html)
        self.assertIn("Our Basic plan", html)
        self.assertEqual(html.count("<li"), 1)  # Pro is off: it doesn't go
        self.assertRegex(html, r'\.c\d+\{font-family:"[^"]+";font-size:[\d.]+pt')  # its look, one class per style
        self.assertTrue(plan["look"]["measured"])
        self.assertTrue(Path(plan["files"]["look"]).is_file())
        self.assertIn("Our Basic plan is €12.", Path(plan["files"]["text"]).read_text(encoding="utf-8"))
        self.pushed(sid)

        sess = store.load_session(sid)
        sess["page"]["requests"] = [{"id": "e06", "text": "Shorter", "quote": "", "round": 1}]
        page.rework(sess, "e06", "<p>Basic: €12 a month.</p>", None)
        store.save_session(sess)
        self.assertEqual(sync.summary(sid)["state"], "behind")
        plan = self.cli("sync", "--session", sid)[1]
        self.assertTrue(plan["push"])
        self.assertEqual(plan["changes"], [{"part": "e06", "before": "Our Basic plan is €12. See more", "now": "Basic: €12 a month."}])

    def test_a_table_goes_as_csv_and_a_deck_as_slides(self):
        sid = self.new("budget.html", SHEET)
        sync.connect(sid, "gsheets")
        plan = self.cli("sync", "--session", sid)[1]
        rows = list(csv.reader(io.StringIO(Path(plan["files"]["csv"]).read_text(encoding="utf-8"))))
        self.assertEqual((rows[0], len(rows)), (["Line 1", "100"], 8))

        sid = self.new("deck.html", DECK)
        sync.connect(sid, "gslides")
        plan = self.cli("sync", "--session", sid)[1]
        slides = json.loads(Path(plan["files"]["slides"]).read_text(encoding="utf-8"))
        self.assertEqual(len(slides), 4)
        self.assertEqual((slides[1]["slide"], slides[1]["title"], slides[1]["body"]), (2, "Slide 2", ["Point 2a", "Point 2b"]))


class ReworkTests(SyncTestCase):
    def test_a_comment_from_there_is_answered_there_and_the_round_syncs(self):
        sid = self.new("offer.html", DOC)
        sync.connect(sid, "gdocs")
        self.pushed(sid, [{"id": "c1", "author": "Anna", "text": "Monthly?", "quote": "€12"}])
        sess = store.load_session(sid)
        page.apply_answer(sess, {"action": "page", "off": [], "comments": [
            {"id": "e06", "text": "Anna in Google Docs: Monthly?", "quote": "€12", "remote": "c1"}]})
        store.save_session(sess)
        self.assertEqual(store.load_session(sid)["page"]["requests"][0]["remote"], "c1")
        code, res = self.cli("rework", "--session", sid, "--el", "e06", "--reply", "Says per month now.", stdin="<p>Our Basic plan is €12 per month.</p>")
        self.assertEqual((code, res["sync"]), (0, "due"), res)
        self.assertIn("prep.py sync", res["next"])
        self.assertEqual(sync.load(sid)["outbox"][0]["text"], "Changed in prep: Says per month now.")
        self.assertEqual(sync.load(sid)["due"], "round")

    def test_drafts_keep_where_a_comment_came_from(self):
        sid = self.new("offer.html", DOC)
        page.save_draft(sid, 1, {"comments": [{"id": "e06", "text": "Anna in Google Docs: ?", "remote": "c1"}]})
        self.assertEqual(page.draft_answer(store.load_session(sid))["comments"][0]["remote"], "c1")


class OfficeTests(SyncTestCase):
    def zipped(self, name, files):
        f = self.tmp / name
        with zipfile.ZipFile(f, "w") as z:
            for k, v in files.items():
                z.writestr(k, v)
        return f

    def test_word(self):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml"'
        f = self.zipped("q4.docx", {
            "word/document.xml": f'<w:document {W}><w:body><w:p><w:r><w:t>Pre-orders </w:t></w:r><w:commentRangeStart w:id="0"/>'
                                 '<w:r><w:t>took 312 orders</w:t></w:r><w:commentRangeEnd w:id="0"/><w:r><w:t> in four weeks.</w:t></w:r></w:p></w:body></w:document>',
            "word/comments.xml": f'<w:comments {W}><w:comment w:id="0" w:author="Anna Kovács" w:date="2026-12-04T09:10:00Z"><w:p w14:paraId="A1"><w:r><w:t>Still true?</w:t></w:r></w:p></w:comment>'
                                 f'<w:comment w:id="1" w:author="Bence" w:date="2026-12-04T09:12:00Z"><w:p w14:paraId="B2"><w:r><w:t>Yes, checked.</w:t></w:r></w:p></w:comment></w:comments>',
            "word/commentsExtended.xml": '<w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
                                         '<w15:commentEx w15:paraId="A1" w15:done="1"/><w15:commentEx w15:paraId="B2" w15:paraIdParent="A1"/></w15:commentsEx>'})
        got = officecomments.read(f)
        self.assertEqual(len(got), 1)
        c = got[0]
        self.assertEqual((c["author"], c["text"], c["quote"], c["resolved"]), ("Anna Kovács", "Still true?", "took 312 orders", True))
        self.assertEqual(c["replies"], [{"author": "Bence", "text": "Yes, checked."}])
        self.assertEqual(officecomments.read(f)[0]["id"], c["id"])  # the same comment, read again, has the same id
        code, res = self.cli("comments", "--file", str(f))
        self.assertEqual((code, res["comments"][0]["quote"]), (0, "took 312 orders"))

    def test_excel_and_powerpoint(self):
        f = self.zipped("budget.xlsx", {
            "xl/persons/person.xml": '<personList xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments"><person displayName="Anna" id="{P1}"/></personList>',
            "xl/threadedComments/threadedComment1.xml": '<ThreadedComments xmlns="http://schemas.microsoft.com/office/spreadsheetml/2018/threadedcomments">'
                '<threadedComment ref="B3" dT="2026-12-04T09:10:00" personId="{P1}" id="{T1}"><text>Too high</text></threadedComment>'
                '<threadedComment ref="B3" dT="2026-12-04T09:11:00" personId="{P1}" id="{T2}" parentId="{T1}"><text>Or not</text></threadedComment></ThreadedComments>'})
        c = officecomments.read(f)
        self.assertEqual([(x["text"], x["where"], x["replies"]) for x in c], [("Too high", {"cell": "B3", "sheet": 1}, [{"author": "Anna", "text": "Or not"}])])

        P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        f = self.zipped("deck.pptx", {
            "ppt/slides/_rels/slide2.xml.rels": '<Relationships><Relationship Id="r1" Target="../comments/comment1.xml"/></Relationships>',
            "ppt/commentAuthors.xml": f'<p:cmAuthorLst {P}><p:cmAuthor id="0" name="Bence"/></p:cmAuthorLst>',
            "ppt/comments/comment1.xml": f'<p:cmLst {P}><p:cm authorId="0" dt="2026-12-04T09:10:00"><p:text>Split this slide</p:text></p:cm></p:cmLst>'})
        c = officecomments.read(f)
        self.assertEqual([(x["author"], x["text"], x["where"]) for x in c], [("Bence", "Split this slide", {"slide": 2})])
        bad = self.tmp / "x.docx"
        bad.write_text("not a zip", encoding="utf-8")
        with self.assertRaises(PrepError):
            officecomments.read(bad)


class WindowSyncTests(SyncTestCase):
    """The window asks for a sync; the waiting `ask` returns it; Claude records it; the next `ask` waits again."""

    def setUp(self):
        super().setUp()
        self.sid = self.new("offer.html", DOC)
        self.urls = []

        def opener(url, choice, **kw):
            self.urls.append(url)
            return {"ok": True, "method": "test"}
        self.opener = opener

    def tearDown(self):
        for h in list(host._inproc.values()):
            h.stop()
        host._inproc.clear()
        super().tearDown()

    def until(self, cond, timeout=5):
        end = time.monotonic() + timeout
        while not cond():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)

    def asking(self):
        got = {}
        threading.Thread(target=lambda: got.__setitem__("r", window.ask(self.sid, opener=self.opener)), daemon=True).start()
        return got

    def window(self):
        parts = urlsplit(self.urls[-1])
        return f"{parts.scheme}://{parts.netloc}", parse_qs(parts.query)["t"][0]

    def post(self, path, body, ok=200):
        base, token = self.window()
        code, res = request(f"{base}{path}", json.dumps(body).encode(), {"Content-Type": "application/json", "X-Prep-Token": token})
        self.assertEqual(code, ok, res)
        return json.loads(res) if res else None

    def state(self):
        base, token = self.window()
        return json.loads(request(f"{base}/state?t={token}")[1])

    def test_connect_in_the_window_wakes_the_session(self):
        got = self.asking()
        self.until(lambda: self.urls)
        self.until(lambda: self.state()["docs"])
        self.assertIn("sync", self.state()["features"])
        self.assertIn("gdocs", self.state()["sync_places"])
        base, token = self.window()
        self.assertEqual(request(f"{base}/sync?doc={self.sid}", b"{}", {"X-Prep-Token": "wrong"})[0], 403)
        self.post(f"/sync?doc={self.sid}", {"action": "teleport"}, ok=400)
        res = self.post(f"/sync?doc={self.sid}", {"action": "connect", "place": "gdocs", "mode": "new", "auto": True})
        self.assertEqual((res["sync"]["state"], res["away"]), ("connecting", False))
        self.until(lambda: "r" in got)
        r = got.pop("r")
        self.assertEqual((r["status"], r["docs"][0]["session"], r["docs"][0]["why"], r["docs"][0]["place"]), ("sync", self.sid, "connect", "gdocs"))
        self.assertIn("prep.py sync", r["next"])
        d = self.state()["docs"][0]
        self.assertEqual((d["sync"]["state"], d["syncing"]), ("connecting", True))  # the window says Claude is on it

        self.cli("sync", "--session", self.sid)
        self.pushed(self.sid, [{"id": "c1", "author": "Anna", "text": "Monthly?", "quote": "€12"}])
        d = self.state()["docs"][0]
        self.assertEqual((d["sync"]["state"], d["remote"][0]["part"]), ("ok", "e06"))

        got = self.asking()  # the next ask waits again: nothing is due
        self.until(lambda: self.state()["docs"][0]["away"] is False)
        self.assertNotIn("r", got)
        self.post(f"/sync?doc={self.sid}", {"action": "comment", "id": "c1", "what": "seen"})
        self.post(f"/sync?doc={self.sid}", {"action": "settings", "replies": False})
        self.assertEqual(sync.load(self.sid)["replies"], False)
        self.post(f"/sync?doc={self.sid}", {"action": "now"})  # Sync now
        self.until(lambda: "r" in got)
        self.assertEqual((got["r"]["status"], got["r"]["docs"][0]["why"]), ("sync", "now"))

    def test_a_sync_asked_for_while_away_comes_first(self):
        sync.connect(self.sid, "gdocs")
        res = window.ask(self.sid, opener=lambda *a, **k: self.fail("no window before the sync"))
        self.assertEqual(res["status"], "sync")
        self.cli("sync", "--session", self.sid)  # started, never recorded: the next ask doesn't loop on it
        got = self.asking()
        self.until(lambda: self.urls)
        time.sleep(0.3)
        self.assertNotIn("r", got)

    def test_an_answer_sent_meanwhile_goes_first(self):
        got = self.asking()
        self.until(lambda: self.urls)
        self.until(lambda: self.state()["docs"])
        sync.connect(self.sid, "gdocs")
        h = next(iter(host._inproc.values()))
        with h.lock:  # the window asks for a sync and the person sends, in the same moment
            w = h.waiters[self.sid]
            w.reason = "sync"
        self.post("/answer", {"action": "send", "doc": self.sid, "answer": {"comments": [{"id": "e06", "text": "Shorter"}]}})
        self.until(lambda: "r" in got)
        self.assertEqual((got["r"]["status"], got["r"]["action"]), ("answered", "rework"))

    def test_autosync_while_the_window_is_open(self):
        sync.connect(self.sid, "gdocs")
        self.cli("sync", "--session", self.sid)
        self.pushed(self.sid)
        data = sync.load(self.sid)
        data["checked_at"] = data["planned_at"] = int(time.time()) - sync.INTERVAL - 5  # five minutes went by
        sync.save(self.sid, data)
        with mock.patch.object(host, "AUTO_LOOK", 0.1):
            got = self.asking()
            self.until(lambda: self.urls)
            self.until(lambda: self.state()["docs"])
            self.until(lambda: "r" in got)
        self.assertEqual((got["r"]["status"], got["r"]["docs"][0]["why"]), ("sync", "auto"))
