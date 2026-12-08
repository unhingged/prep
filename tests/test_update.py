"""A document rebuilt at its source comes back into the same review, not as a second document."""

from helpers import PrepTestCase
from test_page import DOC

from preplib import page, store
from preplib.store import PrepError

# the document as its build makes it again: prices highlighted as code, a new paragraph, the Pro item gone
REBUILT = (DOC.replace("<td>€12</td>", "<td><code>€12</code></td>").replace("<td>€29</td>", "<td><code>€29</code></td>")
           .replace("<h2>Plans</h2>", "<h2>Plans</h2>\n  <p>New intro.</p>").replace("    <li>Pro</li>\n", ""))


class UpdateTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        self.html = self.tmp / "offer.html"
        self.html.write_text(DOC, encoding="utf-8")
        self.sid = self.cli("new", "--file", str(self.html))[1]["session"]
        sess = store.load_session(self.sid)
        page.apply_answer(sess, {"action": "page", "off": ["e16"], "note": "Highlight the prices",
                                 "comments": [{"id": "e06", "text": "Shorter"}]})
        page.rework(sess, "e06", '<p>Basic is €12. <a href="#x">See more</a></p>', "Shorter.")
        store.save_session(sess)

    def test_a_rebuild_that_drops_a_rework_is_refused(self):
        with self.assertRaisesRegex(PrepError, "undoes the reworks already made here to e06"):
            page.update(store.load_session(self.sid), REBUILT)

    def test_a_rebuilt_document_keeps_its_ids_and_shows_what_changed(self):
        sess = store.load_session(self.sid)
        res = page.update(sess, REBUILT.replace("Our Basic plan is &euro;12.", "Basic is €12."), "Prices in code.")
        store.save_session(sess)
        self.assertEqual(res["changed"], ["e12", "e13"])  # only markup changed in them; the table and section follow
        self.assertEqual((len(res["added"]), res["removed"], res["round"]), (1, 1, 2))
        p, src = sess["page"], page.load(self.sid)
        ids = {e["id"]: e["text"] for e in page.elements(src)}
        self.assertEqual(ids["e06"], "Basic is €12. See more")  # the same part, the same id
        self.assertEqual(ids[res["added"][0]], "New intro.")
        self.assertNotIn("e09", ids)
        self.assertEqual((p["changed"]["e12"]["original"], p["changed"]["e12"]["asked"]),
                         ('<tr data-prep="e12"><td>Basic</td><td>€12</td></tr>', ["Highlight the prices"]))
        self.assertEqual(p["changed"]["e06"]["reply"], "Shorter.")  # the earlier rework stays
        self.assertEqual((p["requests"], p["off"], p["replies"]["note"]), ([], ["e16"], "Prices in code."))

    def test_the_cli_reads_the_rebuilt_file(self):
        self.html.write_text(REBUILT.replace("Our Basic plan is &euro;12.", "Basic is €12."), encoding="utf-8")
        code, res = self.cli("update", "--session", self.sid, "--reply", "Rebuilt.")
        self.assertEqual(code, 0, res)
        self.assertEqual(res["changed"], ["e12", "e13"])
        self.assertIn(f"prep.py ask --session {self.sid}", res["next"])
        mail = self.tmp / "note.txt"
        mail.write_text("Hi Anna,\n\nThanks.\n", encoding="utf-8")
        text = self.cli("new", "--file", str(mail))[1]["session"]
        self.assertEqual(self.cli("update", "--session", text, "--file", str(self.html))[0], 2)  # text pages rework their parts
