import json
import re

from helpers import PrepTestCase
from test_window import User

from preplib import page, store, textpage, window

MAIL = """Subject: Pricing for the app
To: Anna, Bence

Hi Anna,

Our plans:
- Basic, €12 a month
- Pro, €29 a month

We need three things from you:
1. A plan.
2. A start date.
3. A signature.

| Plan | Price |
|---|---|
| Basic | €12 |
| Pro | €29 |

> Earlier: can you send the prices?
>
> Thanks, Anna

Best,
Zoli
"""
PLAN = [{"title": "Greeting", "brief": "Opens the email.", "starts_with": "Hi Anna,"},
        {"title": "Offer", "brief": "Two plans and what we need.", "starts_with": "Our plans:"},
        {"title": "Thread", "brief": "Her earlier question.", "starts_with": "> Earlier"},
        {"title": "Sign-off", "brief": "Name.", "starts_with": "Best,"}]


class TextPageTests(PrepTestCase):
    def new(self, plan=PLAN):
        code, res = self.cli("new", "--title", "Pricing", stdin=MAIL)
        self.assertEqual((code, res["mode"]), (0, "page"), res)
        sid = res["session"]
        if plan:
            code, res = self.cli("segment", "--session", sid, stdin=json.dumps(plan))
            self.assertEqual(code, 0, res)
        return sid

    def ids(self, sid):
        return {e["text"][:20]: e["id"] for e in page.elements(page.load(sid))}

    def answer(self, sid, off=(), comments=()):
        sess = store.load_session(sid)
        page.apply_answer(sess, {"action": "page", "off": list(off), "comments": list(comments)})
        store.save_session(sess)

    def assemble(self, sid):
        code, res = self.cli("assemble", "--session", sid)
        self.assertEqual(code, 0, res)
        return res["text"]

    def test_an_email_looks_like_an_email(self):
        sid = self.new()
        html = page.load(sid)
        self.assertRegex(html, r'<h1 class="subj" data-k="1" data-prep="e\d+">Pricing for the app</h1>')
        self.assertIn('<span>To</span>Anna, Bence', html)
        self.assertIn('<section class="seg" data-title="Offer"', html)
        self.assertNotIn("::before", html)  # sections group parts; no labels
        self.assertIn('<ol data-k="7"', html)
        self.assertIn("<th>Plan</th>", html)
        self.assertRegex(html, r'<blockquote data-k="9"[^>]*><p data-k="9.1"')
        self.assertIn("Best,<br>Zoli", html)
        self.assertEqual([e["cls"] for e in page.elements(html)].count("seg"), 1)  # only sections of two or more blocks get an id

    def test_untouched_text_comes_back_exactly(self):
        sid = self.new()
        self.answer(sid)
        self.assertEqual(self.assemble(sid), MAIL)

    def test_parts_that_are_off_leave_cleanly(self):
        sid = self.new()
        i = self.ids(sid)
        self.answer(sid, off=[i["A start date."], i["Pro €29"], i["Thanks, Anna"], i["To Anna, Bence"]])
        out = self.assemble(sid)
        self.assertIn("1. A plan.\n2. A signature.", out)  # renumbered
        self.assertIn("| Plan | Price |\n|---|---|\n| Basic | €12 |\n\n", out)
        self.assertIn("> Earlier: can you send the prices?\n\nBest,", out)
        self.assertTrue(out.startswith("Subject: Pricing for the app\n\nHi Anna,"))

    def test_a_whole_list_or_section_off(self):
        sid = self.new()
        i = self.ids(sid)
        self.answer(sid, off=[i["Basic, €12 a month"], i["Pro, €29 a month"]])
        self.assertIn("Hi Anna,\n\nOur plans:\n\nWe need three things from you:\n1. A plan.", self.assemble(sid))
        sid = self.new()
        offer = next(e["id"] for e in page.elements(page.load(sid)) if e["cls"] == "seg")
        self.answer(sid, off=[offer])
        self.assertIn("Hi Anna,\n\n> Earlier: can you send the prices?", self.assemble(sid))

    def test_reworked_parts_come_back_as_text(self):
        sid = self.new()
        i = self.ids(sid)
        para, item, row = i["We need three things"], i["A start date."], i["Basic €12"]
        self.answer(sid, comments=[{"id": para, "text": "warmer"}, {"id": item, "text": "say when"},
                                   {"id": row, "text": "add VAT"}])
        sess = store.load_session(sid)
        page.rework(sess, para, "<p>We'd love <strong>three</strong> things from you:</p>", None)
        page.rework(sess, item, "<li>A start date, by <em>Friday</em>.</li>", None)
        page.rework(sess, row, "<tr><td>Basic</td><td>€12 + VAT</td></tr>", None)
        store.save_session(sess)
        self.answer(sid)
        out = self.assemble(sid)
        self.assertIn("We'd love three things from you:\n1. A plan.\n2. A start date, by Friday.\n3. A signature.", out)
        self.assertIn("| Basic | €12 + VAT |\n| Pro | €29 |", out)

    def test_a_batch_rework_and_the_header_stays_a_header(self):
        sid = self.new()
        i = self.ids(sid)
        top = page.elements(page.load(sid))[0]["id"]
        self.answer(sid, comments=[{"id": top, "text": "all in Hungarian"}])
        code, res = self.cli("rework", "--session", sid, "--batch", stdin=json.dumps([
            {"el": i["Pricing for the app"], "html": '<h1 class="subj">Árak az apphoz</h1>'},
            {"el": i["Hi Anna,"], "html": "<p>Szia Anna!</p>"},
            {"el": top, "none": True, "reply": "Translated part by part."}]))
        self.assertEqual((code, res["left"]), (0, []), res)
        self.answer(sid)
        out = self.assemble(sid)
        self.assertTrue(out.startswith("Subject: Árak az apphoz\nTo: Anna, Bence\n\nSzia Anna!\n\nOur plans:"), out)

    def test_markdown_keeps_its_markup_when_reworked(self):
        code, res = self.cli("new", "--title", "Doc", "--markdown", stdin="# Title\n\nSome *text* here.\n\n## Next\n\nMore.\n")
        sid = res["session"]
        p = {e["text"]: e["id"] for e in page.elements(page.load(sid))}["Some text here."]
        self.answer(sid, comments=[{"id": p, "text": "bold"}])
        sess = store.load_session(sid)
        page.rework(sess, p, "<p>Some <strong>bold</strong> text.</p>", None)
        store.save_session(sess)
        self.answer(sid)
        self.assertEqual(self.assemble(sid), "# Title\n\nSome **bold** text.\n\n## Next\n\nMore.\n")

    def test_cutting_again_after_marks_is_refused(self):
        sid = self.new()
        self.answer(sid, off=[self.ids(sid)["A plan."]])
        code, _ = self.cli("segment", "--session", sid, stdin=json.dumps(PLAN))
        self.assertEqual(code, 2)

    def test_a_section_session_moves_to_the_page(self):
        code, res = self.cli("new", "--segments", "--title", "Pricing", stdin=MAIL)
        sid = res["session"]
        self.cli("segment", "--session", sid, stdin=json.dumps([{"title": "Header", "starts_with": "Subject:"}] + PLAN))
        code, res = self.cli("page", "--session", sid)
        self.assertEqual((code, res["sections"]), (0, 5), res)
        self.assertIn('data-title="Thread"', page.load(sid))

        def act(u):
            body = u.page()[1]
            u.log.append(re.search(r'<script nonce="', body) is not None)
            u.answer({"action": "page", "off": [], "comments": [], "finish": True})
        user = User(act)
        res = window.ask(sid, opener=user, timeout=10)
        self.assertEqual((res["status"], res["action"], user.log), ("answered", "finish", [True]))
        self.assertEqual(self.assemble(sid), MAIL)
