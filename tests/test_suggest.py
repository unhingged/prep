"""What a removal breaks: Claude's suggestions for parts that lean on what the person turned off."""

import json
import threading
import time
from unittest import mock

from helpers import PrepTestCase
from test_page import DOC
from test_window import request

from preplib import host, page, store, window
from preplib.store import PrepError


class SuggestTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        html = self.tmp / "offer.html"
        html.write_text(DOC, encoding="utf-8")
        self.sid = self.cli("new", "--file", str(html), "--title", "Offer")[1]["session"]

    def sess(self):
        return store.load_session(self.sid)

    def answer(self, ans):
        sess = self.sess()
        res = page.apply_answer(sess, dict({"action": "page", "off": [], "comments": []}, **ans))
        store.save_session(sess)
        return res

    def test_a_removal_comes_back_in_full_and_once(self):
        res = self.answer({"off": ["e07", "e08", "e12"]})  # the list, an item inside it, and a table row
        self.assertEqual(res["action"], "finish")
        self.assertEqual(res["removed"], [{"id": "e07", "kind": "list", "text": "Basic Pro"},
                                          {"id": "e12", "kind": "row", "text": "Basic €12"}])  # e08 went with its list
        self.assertNotIn("removed", self.answer({"off": ["e07", "e08", "e12"]}))  # nothing new this round

    def test_suggestions_are_checked_kept_in_order_and_shown(self):
        self.answer({"off": ["e12"]})
        bad = [([{"id": "e99", "text": "x"}], "no part e99"), ([{"id": "e12", "text": "x"}], "e12 is off"),
               ([{"id": "e06", "text": " "}], "says nothing"), ({"id": "e06"}, "JSON list")]
        for items, why in bad:
            with self.assertRaisesRegex(PrepError, why):
                page.suggest(self.sess(), items)
        code, res = self.cli("suggest", "--session", self.sid, stdin=json.dumps([
            {"id": "e13", "text": "Only Pro is left: say so.", "because": ["e12"]},
            {"id": "e06", "text": "Basic is gone from the table; drop its price here.", "because": ["e12", "e99"]}]))
        self.assertEqual(code, 0, res)
        self.assertEqual(res["suggestions"], ["e06", "e13"])
        self.assertIn(f"prep.py ask --session {self.sid}", res["next"])
        shown = page.question(self.sess(), page.load(self.sid))["suggestions"]
        self.assertEqual(shown[0], {"id": "e06", "text": "Basic is gone from the table; drop its price here.", "because": ["e12"]})

    def test_accepted_ones_are_comments_and_dismissed_ones_stay_dismissed(self):
        self.answer({"off": ["e12"]})
        page_sess = self.sess()
        page.suggest(page_sess, [{"id": "e06", "text": "Drop the Basic price.", "because": ["e12"]},
                                 {"id": "e13", "text": "Say only Pro is left.", "because": ["e12"]},
                                 {"id": "e05", "text": "Plan, not Plans.", "because": ["e12"]}])
        store.save_session(page_sess)
        res = self.answer({"off": ["e12"], "comments": [{"id": "e06", "text": "Drop the Basic price."}],
                           "accepted": ["e06"], "dismissed": ["e13"]})
        self.assertEqual(res["action"], "rework")
        self.assertEqual(res["comments"][0]["asks"], [{"comment": "Drop the Basic price.", "quote": ""}])
        self.assertEqual(res["suggested"], {"accepted": ["e06"], "dismissed": ["e13"], "unanswered": ["e05"]})
        self.assertEqual(self.sess()["page"]["suggestions"], [])
        again = page.suggest(self.sess(), [{"id": "e13", "text": "Pro only now.", "because": ["e12"]},
                                           {"id": "e05", "text": "Plan, not Plans.", "because": ["e12"]}])
        self.assertEqual((again["suggestions"], again["skipped"]), (["e05"], ["e13"]))  # dismissed for the same reason
        self.assertEqual(page.suggest(self.sess(), [{"id": "e13", "text": "Pro only.", "because": ["e11"]}])["skipped"], [])

    def test_the_hint_says_to_check_before_writing(self):
        u = {}

        def opener(url, choice, **kw):
            u["url"] = url
            return {"ok": True, "method": "test"}

        got = {}
        threading.Thread(target=lambda: got.update(r=window.ask(self.sid, opener=opener, timeout=20)), daemon=True).start()
        while "url" not in u:
            time.sleep(0.02)
        base, token = u["url"].split("/?t=")
        request(f"{base}/state?t={token}")
        code, body = request(f"{base}/answer", json.dumps({"action": "send", "docs": {self.sid: {"action": "page", "off": ["e12"], "comments": []}}}).encode(),
                             {"Content-Type": "application/json", "X-Prep-Token": token})
        self.assertEqual(code, 200, body)
        while "r" not in got:
            time.sleep(0.02)
        self.assertIn("Before assembling, check whether a part that stays leans on them", got["r"]["next"])
        state = json.loads(request(f"{base}/state?t={token}")[1])
        self.assertEqual([(d["key"], d["status"]) for d in state["docs"]], [(self.sid, "checking")])  # held while Claude checks
        self.cli("assemble", "--session", self.sid, "--no-copy")
        self.assertEqual(json.loads(request(f"{base}/state?t={token}")[1])["docs"], [])  # written: it leaves the window
        for h in list(host._inproc.values()):
            h.stop()
        host._inproc.clear()

    def test_the_desktop_app_has_them_too(self):
        import prep_mcp
        self.answer({"off": ["e12"]})
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"}):
            import io
            buf = io.StringIO()
            server = prep_mcp.Server(out=buf)
            quiet = mock.patch("sys.stderr", io.StringIO())  # the server logs each call
            quiet.start()
            self.addCleanup(quiet.stop)

            def rpc(method, params):
                buf.seek(0)
                buf.truncate()
                server.handle({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                return json.loads(buf.getvalue())["result"]

            rpc("initialize", {"protocolVersion": "2026-01-26", "capabilities": {"extensions": {
                "io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}}})
            self.assertIn("prep_suggest", [t["name"] for t in rpc("tools/list", {})["tools"]])
            req = rpc("tools/call", {"name": "prep_requests", "arguments": {"session": self.sid}})["structuredContent"]
            self.assertEqual([x["id"] for x in req["removed"]], ["e12"])
            self.assertIn("call prep_suggest", req["next"])
            res = rpc("tools/call", {"name": "prep_suggest", "arguments": {"session": self.sid, "suggestions": [
                {"id": "e13", "text": "Say only Pro is left.", "because": ["e12"]}]}})["structuredContent"]
            self.assertEqual(res["suggestions"], ["e13"])
