import http.client
import json
import socket
import threading
import time
from urllib.parse import parse_qs, urlsplit

from helpers import PrepTestCase
from test_page import DOC
from test_textpage import MAIL
from test_window import request

from preplib import host, store, window
from preplib.store import PrepError


class SharedWindowTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        (self.tmp / "doc").mkdir()
        html = self.tmp / "doc" / "offer.html"
        (self.tmp / "doc" / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.tmp / "doc" / "notes.txt").write_text("private", encoding="utf-8")
        (self.tmp / "secret.png").write_bytes(b"\x89PNG above")
        html.write_text(DOC.replace("@page { size: A4; margin: 20mm 18mm; }", ""), encoding="utf-8")
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        self.a = self.cli("new", "--file", str(html))[1]["session"]
        self.b = self.cli("new", "--file", str(mail))[1]["session"]

    def test_two_sessions_share_one_window(self):
        opened, results = [], {}

        def opener(url, choice, **kw):
            opened.append(url)
            return {"ok": True, "method": "test"}

        def ask(name, sid):
            results[name] = window.ask(sid, opener=opener, timeout=20)

        threading.Thread(target=ask, args=("a", self.a), daemon=True).start()
        for _ in range(50):
            if opened:
                break
            time.sleep(0.05)
        parts = urlsplit(opened[0])
        base, token = f"{parts.scheme}://{parts.netloc}", parse_qs(parts.query)["t"][0]
        state = lambda: json.loads(request(f"{base}/state?t={token}")[1])  # noqa: E731  the open window asks for this
        self.assertEqual([d["key"] for d in state()["docs"]], [self.a])

        threading.Thread(target=ask, args=("b", self.b), daemon=True).start()  # another session
        for _ in range(50):
            docs = state()["docs"]
            if len(docs) == 2:
                break
            time.sleep(0.05)
        self.assertEqual([(d["key"], d["status"]) for d in docs], [(self.a, "ready"), (self.b, "ready")])
        self.assertEqual(len(opened), 1)  # it joined the open window
        self.assertIn('"embedded": true', request(f"{base}/p/{token}/{self.b}/")[1])
        code, body = request(f"{base}/p/{token}/{self.a}/logo.png")  # the page's own <img src="logo.png">
        self.assertEqual(code, 200)
        for bad in ("%2E%2E/secret.png", "notes.txt", "missing.png"):  # nothing above its folder, nothing but assets
            self.assertEqual(request(f"{base}/p/{token}/{self.a}/{bad}")[0], 404, bad)
        self.assertEqual(request(f"{base}/p/wrong/{self.a}/logo.png")[0], 403)

        code, body = request(f"{base}/answer", json.dumps({"action": "send", "docs": {
            self.a: {"action": "page", "off": [], "comments": [{"id": "e06", "text": "Shorter"}]},
            self.b: {"action": "page", "off": [], "comments": []}}}).encode(),
            {"Content-Type": "application/json", "X-Prep-Token": token})
        self.assertEqual(code, 200, body)
        for _ in range(100):
            if len(results) == 2:
                break
            time.sleep(0.05)
        self.assertEqual((results["a"]["action"], results["a"]["comments"][0]["id"]), ("rework", "e06"))
        self.assertEqual(results["b"]["action"], "finish")   # each session got only its own document
        self.assertEqual([(d["key"], d["status"]) for d in state()["docs"]], [(self.a, "working")])  # b is done here

    def test_leave_stops_only_its_document(self):
        opened, results = [], {}

        def opener(url, choice, **kw):
            opened.append(url)
            return {"ok": True, "method": "test"}

        for name, sid in (("a", self.a), ("b", self.b)):
            threading.Thread(target=lambda n=name, s=sid: results.__setitem__(n, window.ask(s, opener=opener, timeout=20)), daemon=True).start()
            time.sleep(0.3)
        parts = urlsplit(opened[0])
        base, token = f"{parts.scheme}://{parts.netloc}", parse_qs(parts.query)["t"][0]
        for _ in range(20):
            request(f"{base}/state?t={token}")
            time.sleep(0.05)
        code, body = request(f"{base}/answer", json.dumps({"action": "leave", "doc": self.b}).encode(),
                             {"Content-Type": "application/json", "X-Prep-Token": token})
        self.assertEqual(code, 200, body)
        for _ in range(60):
            if "b" in results:
                break
            time.sleep(0.05)
        self.assertEqual(results["b"]["action"], "abandon")
        self.assertNotIn("a", results)  # the other session keeps waiting
        self.assertEqual(store.load_session(self.a)["state"], "asking")


class WaitTests(PrepTestCase):
    """`ask` waits with no limit while the window is open: it runs in the background, and Claude is called back."""

    def setUp(self):
        super().setUp()
        html = self.tmp / "offer.html"
        html.write_text(DOC, encoding="utf-8")
        self.sid = self.cli("new", "--file", str(html))[1]["session"]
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

    def test_no_limit_by_default_and_a_second_ask_is_refused(self):
        self.assertIsNone(store.wait_limit(store.load_config()["timeout"]))
        got = {}
        threading.Thread(target=lambda: got.__setitem__("r", window.ask(self.sid, opener=self.opener)), daemon=True).start()
        self.until(lambda: self.urls)
        h = next(iter(host._inproc.values()))
        self.until(lambda: self.sid in h.waiters)
        self.assertEqual(h.waiters[self.sid].deadline, float("inf"))  # waits as long as the window is open
        with self.assertRaisesRegex(PrepError, "already waiting for this prep's answer"):
            window.ask(self.sid, opener=self.opener)  # asked again while the first one waits
        self.assertNotIn("r", got)
        parts = urlsplit(self.urls[0])
        base, token = f"{parts.scheme}://{parts.netloc}", parse_qs(parts.query)["t"][0]
        request(f"{base}/state?t={token}")
        code, body = request(f"{base}/answer", json.dumps({"action": "send", "docs": {self.sid: {"action": "page", "off": ["e09"], "comments": []}}}).encode(),
                             {"Content-Type": "application/json", "X-Prep-Token": token})
        self.assertEqual(code, 200, body)
        self.until(lambda: "r" in got)
        self.assertEqual((got["r"]["status"], got["r"]["action"]), ("answered", "finish"))

    def test_a_stopped_ask_lets_go_of_its_documents(self):
        h = host.Host(self.opener, "auto", "message").start()
        self.addCleanup(h.stop)
        conn = http.client.HTTPConnection("127.0.0.1", h.port, timeout=5)
        conn.request("POST", "/cli/ask", body=json.dumps({"session": self.sid, "timeout": None}),
                     headers={"X-Prep-Secret": h.secret, "Content-Type": "application/json"})
        self.until(lambda: self.sid in h.waiters)
        conn.sock.shutdown(socket.SHUT_RDWR)  # `prep.py ask` was stopped, or Claude Code quit
        conn.close()
        self.until(lambda: self.sid not in h.waiters)
        self.assertEqual((h.docs[self.sid]["status"], h.docs[self.sid]["away"]), ("ready", True))  # still in review; its session is away

    def test_a_host_from_an_older_prep_is_left_alone(self):
        store.write_json(host.host_file(), {"port": 9, "secret": "s", "pid": 1})  # no protocol: written by an older prep
        self.assertIsNone(host._running())

    def window(self):
        parts = urlsplit(self.urls[-1])
        return f"{parts.scheme}://{parts.netloc}", parse_qs(parts.query)["t"][0]

    def post(self, base, token, body):
        code, res = request(f"{base}/answer", json.dumps(body).encode(), {"Content-Type": "application/json", "X-Prep-Token": token})
        self.assertEqual(code, 200, res)
        return json.loads(res)

    def test_a_document_sent_while_its_session_is_away_reaches_the_next_ask(self):
        got = window.ask(self.sid, opener=self.opener, timeout=0.6)  # the session stops waiting
        self.assertEqual(got["status"], "timeout")
        base, token = self.window()
        state = json.loads(request(f"{base}/state?t={token}")[1])["docs"]
        self.assertEqual([(d["status"], d["away"]) for d in state], [("ready", True)])  # still open for review
        self.post(base, token, {"action": "send", "doc": self.sid, "answer": {"off": ["e09"], "comments": [{"id": "e06", "text": "Shorter"}]}})
        res = window.ask(self.sid, opener=lambda *a, **k: self.fail("no window needed"))
        self.assertEqual((res["status"], res["action"], res["comments"][0]["id"]), ("answered", "rework", "e06"))
        self.assertEqual(window.ask(self.sid, opener=self.opener)["status"], "needs-rework")  # handed over once

    def test_a_prep_asking_again_leaves_its_untouched_documents_alone(self):
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        res = self.cli("new", "--file", str(self.tmp / "offer.html"), "--file", str(mail))[1]
        prep, kids = res["session"], [d["session"] for d in res["docs"]]
        got = {}
        ask = lambda: threading.Thread(target=lambda: got.__setitem__("r", window.ask(prep, opener=self.opener)), daemon=True).start()  # noqa: E731
        ask()
        self.until(lambda: self.urls)
        base, token = self.window()
        revs = lambda: {d["key"]: (d["rev"], d["status"]) for d in json.loads(request(f"{base}/state?t={token}")[1])["docs"]}  # noqa: E731
        self.until(lambda: len(revs()) == 2)
        self.post(base, token, {"action": "send", "doc": kids[0], "answer": {"comments": [{"id": "e06", "text": "Shorter"}]}})
        self.until(lambda: "r" in got)
        self.assertEqual([(d["doc"], d["action"]) for d in got.pop("r")["docs"]], [(1, "rework")])
        self.assertEqual(revs(), {kids[0]: (1, "working"), kids[1]: (1, "ready")})
        self.cli("rework", "--session", kids[0], "--el", "e06", stdin='<p>Basic: €12. <a href="#x">See more</a></p>')
        ask()
        self.until(lambda: revs()[kids[0]][1] == "ready")
        self.assertEqual(revs(), {kids[0]: (2, "ready"), kids[1]: (1, "ready")})  # only the reworked one reloads

    def test_the_background_host_keeps_one_port_and_falls_back_when_taken(self):
        self.assertEqual(host.preferred_port(), host.preferred_port())  # the same address after every restart
        a = host.Host(self.opener).start()
        self.addCleanup(a.stop)
        b = host.Host(self.opener, port=a.port).start()  # taken: any free one will do
        self.addCleanup(b.stop)
        self.assertNotEqual(b.port, a.port)

    def test_the_window_follows_claude_part_by_part(self):
        got = {}
        threading.Thread(target=lambda: got.__setitem__("r", window.ask(self.sid, opener=self.opener)), daemon=True).start()
        self.until(lambda: self.urls)
        base, token = self.window()
        docs = lambda: json.loads(request(f"{base}/state?t={token}")[1])["docs"]  # noqa: E731
        self.until(lambda: docs())
        self.post(base, token, {"action": "send", "doc": self.sid, "answer": {"note": "Warmer overall", "comments": [
            {"id": "e06", "text": "Shorter"}, {"id": "e09", "text": "Rename"}]}})
        self.until(lambda: "r" in got)
        pg = docs()[0]["progress"]
        self.assertEqual((pg["done"], pg["total"], [x["id"] for x in pg["items"]]), (0, 3, ["e06", "e09", "note"]))
        self.assertEqual(pg["items"][0]["label"], "paragraph: Our Basic plan is €12. See more")
        self.cli("rework", "--session", self.sid, "--el", "e06", "--reply", "Shorter now.", stdin='<p>Basic: €12. <a href="#x">See more</a></p>')
        pg = docs()[0]["progress"]
        self.assertEqual((pg["done"], pg["items"][0]["done"], pg["items"][0]["reply"]), (1, True, "Shorter now."))

    def test_a_new_prep_of_the_same_file_takes_the_old_cards_place(self):
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        other = self.cli("new", "--file", str(mail))[1]["session"]
        run = lambda sid: threading.Thread(target=lambda: window.ask(sid, opener=self.opener), daemon=True).start()  # noqa: E731
        run(self.sid)
        self.until(lambda: self.urls)
        base, token = self.window()
        keys = lambda: [(d["key"], d["status"]) for d in json.loads(request(f"{base}/state?t={token}")[1])["docs"]]  # noqa: E731
        run(other)
        self.until(lambda: len(keys()) == 2)
        self.post(base, token, {"action": "send", "doc": self.sid, "answer": {"comments": [{"id": "e06", "text": "Shorter"}]}})
        self.until(lambda: keys()[0][1] == "working")
        again = self.cli("new", "--file", str(self.tmp / "offer.html"))[1]["session"]  # Claude starts over on the same file
        run(again)
        self.until(lambda: keys()[0][0] == again)
        self.assertEqual(keys(), [(again, "ready"), (other, "ready")])  # in the old card's place, not added at the end
