import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from helpers import PrepTestCase

from preplib import segments, store, window
from preplib.store import PrepError


def request(url, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        with e:
            return e.code, e.read().decode("utf-8")


class User:
    """Stands in for the browser and the person in front of it."""

    def __init__(self, act):
        self.act = act
        self.calls = 0
        self.log = []

    def __call__(self, url, choice, **kw):
        self.calls += 1
        parts = urlsplit(url)
        self.base = f"{parts.scheme}://{parts.netloc}"
        self.token = parse_qs(parts.query)["t"][0]
        self.url = url
        threading.Thread(target=self.act, args=(self,), daemon=True).start()
        return {"ok": True, "method": "test"}

    def page(self, **headers):
        return request(self.url, headers=headers)

    def answer(self, ans, token=None):
        return request(self.base + "/answer", json.dumps(ans).encode("utf-8"),
                       {"Content-Type": "application/json", "X-Prep-Token": self.token if token is None else token})

    def close(self):
        return request(self.base + "/closed", self.token.encode("utf-8"), {"Content-Type": "text/plain"})


class WindowTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        self.sid = self.new_email_session()

    def ask(self, act, **kw):
        user = User(act)
        res = window.ask(self.sid, opener=user, timeout=kw.pop("timeout", 10), **kw)
        return res, user

    def status_of(self, seg_id):
        sess, src = store.load_session(self.sid), store.load_source(self.sid)
        return segments.find(sess, src, seg_id)[0]["status"]

    def test_keep_is_recorded_and_returned(self):
        def act(u):
            u.log.append(u.page())
            u.log.append(u.answer({"action": "keep"}))
        res, user = self.ask(act)
        self.assertEqual((res["status"], res["action"], res["seg"]), ("answered", "keep", "1"))
        self.assertEqual(user.log[0][0], 200)
        self.assertIn("Hi Anna,", user.log[0][1])
        self.assertEqual(user.log[1], (200, '{"ok": true}'))
        self.assertEqual(self.status_of("1"), "keep")
        self.assertIn("1/5", res["progress"])

    def test_requests_without_token_or_with_a_foreign_host_are_refused(self):
        def act(u):
            u.log.append(request(u.base + "/?t=wrong")[0])
            u.log.append(u.page(Host="evil.example")[0])
            u.log.append(u.answer({"action": "keep"}, token="wrong")[0])
            u.log.append(u.answer({"action": "accept"}))
            u.log.append(u.answer({"action": "drop"})[0])
        res, user = self.ask(act)
        self.assertEqual(user.log[:3], [403, 403, 403])
        self.assertEqual(user.log[3][0], 400)
        self.assertIn("not an answer", json.loads(user.log[3][1])["error"])
        self.assertEqual(user.log[4], 200)
        self.assertEqual(res["action"], "drop")

    def test_modify_with_selections_then_needs_a_proposal(self):
        def act(u):
            u.answer({"action": "modify", "instruction": None,
                      "edits": [{"start": 0, "end": 2, "text": "Hi", "instruction": "use Dear"}]})
        res, _ = self.ask(act)
        self.assertEqual(res["action"], "modify")
        self.assertEqual(res["request"]["edits"][0]["text"], "Hi")
        self.assertIn("propose", res["next"])
        # the next ask doesn't open a window: Claude owes a proposal first
        res, user = self.ask(lambda u: None)
        self.assertEqual((res["status"], user.calls), ("needs-proposal", 0))

    def test_review_mode_after_a_proposal(self):
        def act(u):
            u.answer({"action": "modify", "instruction": "warmer"})
        self.ask(act)
        sess, src = store.load_session(self.sid), store.load_source(self.sid)
        segments.propose(sess, src, "1", "Dear Anna,")
        store.save_session(sess)

        def act2(u):
            status, html = u.page()
            u.log.append('"mode": "review"' in html)
            u.answer({"action": "accept"})
        res, user = self.ask(act2)
        self.assertTrue(user.log[0])
        self.assertEqual((res["mode"], res["action"]), ("review", "accept"))
        self.assertEqual(self.status_of("1"), "modified")

    def test_partial_and_split(self):
        self.ask(lambda u: u.answer({"action": "keep"}))
        self.ask(lambda u: u.answer({"action": "partial", "drop": [1]}))
        self.assertEqual(self.status_of("2"), "split")
        res, _ = self.ask(lambda u: u.answer({"action": "split"}))
        self.assertEqual(res["seg"], "3")
        self.assertIn("Our Basic plan", res["text"])
        res, user = self.ask(lambda u: None)
        self.assertEqual((res["status"], user.calls), ("needs-split", 0))

    def test_closing_the_window_returns_dismissed(self):
        with mock.patch.object(window, "REOPEN_GRACE", 0.1):
            res, _ = self.ask(lambda u: (u.page(), u.close()))
        self.assertEqual(res["status"], "dismissed")
        self.assertEqual(self.status_of("1"), "pending")

    def test_a_reload_is_not_a_dismissal(self):
        def act(u):
            u.page()
            u.close()   # pagehide fires on reload too
            u.page()    # ...and the reloaded page arrives within the grace
            time.sleep(0.5)
            u.answer({"action": "keep"})
        with mock.patch.object(window, "REOPEN_GRACE", 0.3):
            res, _ = self.ask(act)
        self.assertEqual(res["status"], "answered")

    def test_timeout(self):
        res, _ = self.ask(lambda u: None, timeout=0.4)
        self.assertEqual(res["status"], "timeout")
        self.assertIn("reopen", res["next"])

    def test_no_browser(self):
        res = window.ask(self.sid, opener=lambda url, choice: {"ok": False, "method": "none"}, timeout=5)
        self.assertEqual(res["status"], "no-browser")

    def test_done_opens_no_window(self):
        for _ in range(5):
            self.ask(lambda u: u.answer({"action": "keep"}))
        res, user = self.ask(lambda u: None)
        self.assertEqual((res["status"], user.calls), ("done", 0))

    def test_page_data_cannot_break_out_of_its_script_tag(self):
        sess = store.load_session(self.sid)
        sess["segments"][0]["title"] = "</script><script>alert(1)</script>"
        store.save_session(sess)

        def act(u):
            u.log.append(u.page()[1])
            u.answer({"action": "keep"})
        _, user = self.ask(act)
        self.assertNotIn("<script>alert(1)", user.log[0])
        self.assertIn("\\u003c/script\\u003e", user.log[0])

    def test_one_window_per_session_at_a_time(self):
        release = threading.Event()
        errors = []

        def act(u):
            try:
                window.ask(self.sid, opener=User(lambda v: None), timeout=1)
            except PrepError as e:
                errors.append(str(e))
            release.set()
            u.answer({"action": "keep"})
        self.ask(act)
        self.assertTrue(release.is_set())
        self.assertEqual(len(errors), 1)
        self.assertIn("already waiting for this prep's answer", errors[0])


if __name__ == "__main__":
    unittest.main()
