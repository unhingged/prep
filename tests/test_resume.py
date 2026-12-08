import os
from unittest import mock

from helpers import PrepTestCase

from preplib import page, store
from test_textpage import MAIL


class ResumeTests(PrepTestCase):
    def new(self, title, at):
        with mock.patch.dict(os.environ, {"PREP_NOW": str(at)}):
            code, res = self.cli("new", "--title", title, stdin=MAIL)
        self.assertEqual(code, 0, res)
        return res["session"]

    def test_the_picker_lists_the_most_recent_first(self):
        a = self.new("Pricing email", 1000)
        b = self.new("Board memo", 2000)
        with mock.patch.dict(os.environ, {"PREP_NOW": str(2000 + 7200)}):
            code, rows = self.cli("list", "--limit", "4")
        self.assertEqual([r["session"] for r in rows], [b, a])
        self.assertEqual((rows[0]["what"], rows[0]["state"], rows[0]["updated"], rows[0]["source"]),
                         ("email", "open", "2 h ago", "pasted text"))

    def test_sessions_are_found_by_prefix_or_title_words(self):
        a = self.new("Pricing email", 1000)
        self.new("Pricing memo", 2000)
        self.assertEqual(store.resolve_session(a[:-3]), a)
        self.assertEqual(store.resolve_session("email pricing"), a)
        with self.assertRaisesRegex(store.PrepError, "2 sessions match"):
            store.resolve_session("pricing")
        with self.assertRaisesRegex(store.PrepError, "no session matches"):
            store.resolve_session("nothing like it")
        code, rows = self.cli("list", "--search", "memo")
        self.assertEqual([r["title"] for r in rows], ["Pricing memo"])

    def test_last_and_reopening_a_finished_page(self):
        sid = self.new("Pricing email", 1000)
        sess = store.load_session(sid)
        page.apply_answer(sess, {"action": "page", "off": [], "comments": [], "finish": True})
        store.save_session(sess)
        self.cli("assemble", "--session", sid)
        self.assertEqual(store.load_session(sid)["state"], "done")
        self.assertEqual(store.resolve_session("last"), sid)
        with self.assertRaisesRegex(store.PrepError, "no open session"):
            store.resolve_session(None)
        code, res = self.cli("reopen", "--session", "last")
        self.assertEqual((code, res["reopened"], res["round"]), (0, True, 2))
        self.assertEqual(store.resolve_session(None), sid)
        code, out = self.cli("status", "--compact")
        self.assertIn("latest:", out)

    def test_abandoning_from_the_window(self):
        from test_window import User
        from preplib import window
        sid = self.new("Pricing email", 1000)
        res = window.ask(sid, opener=User(lambda u: (u.page(), u.answer({"action": "abandon"}))), timeout=10)
        self.assertEqual((res["status"], res["action"]), ("answered", "abandon"))
        self.assertIn("nothing is assembled", res["next"])
        code, rows = self.cli("list")
        self.assertEqual((rows[0]["state"], rows[0]["progress"]), ("stopped", "stopped in round 1, nothing written"))
        with self.assertRaisesRegex(store.PrepError, "no open session"):
            store.resolve_session(None)
        code, res = self.cli("reopen", "--session", sid)
        self.assertEqual((res["reopened"], res["round"]), (True, 1))  # back where it was left
        self.assertEqual(store.resolve_session(None), sid)

    def test_a_finished_section_by_section_session_stays_finished(self):
        code, res = self.cli("new", "--segments", "--title", "Old way", stdin=MAIL)
        sess = store.load_session(res["session"])
        sess["state"] = "done"
        store.save_session(sess)
        code, _ = self.cli("reopen", "--session", res["session"])
        self.assertEqual(code, 2)
