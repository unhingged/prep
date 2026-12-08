"""Files attached to comments and to the note: kept in the session, shown in the window, and handed to Claude."""

import json
import threading
import time
from pathlib import Path
from urllib.parse import quote

from helpers import PrepTestCase
from test_page import DOC
from test_window import request

from preplib import host, page, store, window
from preplib.store import PrepError

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


class AttachTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        html = self.tmp / "offer.html"
        html.write_text(DOC, encoding="utf-8")
        self.sid = self.cli("new", "--file", str(html))[1]["session"]

    def tearDown(self):
        for h in list(host._inproc.values()):
            h.stop()
        host._inproc.clear()
        super().tearDown()

    def test_files_are_kept_with_safe_names(self):
        a = page.save_attachment(self.sid, "../../Kép 1.png", "image/png", PNG)
        self.assertEqual((a["name"], a["type"], a["size"]), ("Kép 1.png", "image/png", len(PNG)))
        path = page.attachment_path(self.sid, a["id"])
        self.assertEqual(path.parent, store.session_dir(self.sid) / "attachments")  # inside the session, whatever the name
        self.assertEqual(path.read_bytes(), PNG)
        self.assertEqual(page.save_attachment(self.sid, "notes.md", "", b"# hi")["type"], "text/markdown")
        with self.assertRaisesRegex(PrepError, "empty"):
            page.save_attachment(self.sid, "x.png", "image/png", b"")
        with self.assertRaisesRegex(PrepError, "too big"):
            page.save_attachment(self.sid, "x.bin", "", b"0" * (page.ATTACH_MAX + 1))

    def test_answers_carry_the_files_for_claude(self):
        shot = page.save_attachment(self.sid, "layout.png", "image/png", PNG)["id"]
        brief = page.save_attachment(self.sid, "brief.pdf", "application/pdf", b"%PDF-1.4")["id"]
        page.save_draft(self.sid, 1, {"comments": [{"id": "e06", "text": "Like this", "files": [shot]}], "note_files": [brief]})
        draft = page.load_draft(self.sid, 1)
        self.assertEqual((draft["comments"][0]["files"], draft["note_files"]), ([shot], [brief]))
        sess = store.load_session(self.sid)
        res = page.apply_answer(sess, {"action": "page", "off": [], "note": "", "note_files": [brief, "nope"],
                                       "comments": [{"id": "e06", "text": "Like this", "files": [shot, "nope"]},
                                                    {"id": "e08", "text": "", "files": [shot]}]})
        asks = {c["id"]: c["asks"][0] for c in res["comments"]}
        self.assertEqual(asks["e06"]["files"], [{"name": "layout.png", "type": "image/png", "path": str(page.attachment_path(self.sid, shot))}])
        self.assertEqual(asks["e08"]["comment"], "See the attached reference.")  # a file says enough
        self.assertEqual((res["note"], [f["name"] for f in res["note_files"]]), ("See the attached reference.", ["brief.pdf"]))
        self.assertEqual(page.question(store.load_session(self.sid), page.load(self.sid))["attachments"][shot]["name"], "layout.png")

    def test_the_window_takes_and_shows_them(self):
        u = {}

        def opener(url, choice, **kw):
            u["url"] = url
            return {"ok": True, "method": "test"}

        threading.Thread(target=lambda: window.ask(self.sid, opener=opener, timeout=20), daemon=True).start()
        while "url" not in u:
            time.sleep(0.02)
        base, token = u["url"].split("/?t=")
        up = lambda data, name, ctype, tok=token, doc=self.sid: request(  # noqa: E731
            f"{base}/attach?doc={doc}", data, {"Content-Type": ctype, "X-Prep-Token": tok, "X-Prep-Name": quote(name)})
        code, body = up(PNG, "kép.png", "image/png")
        self.assertEqual(code, 200, body)
        img = json.loads(body)
        code, got = request(f"{base}/a/{token}/{self.sid}/{img['id']}")
        self.assertEqual(code, 200)
        doc = json.loads(up(b"%PDF-1.4", "brief.pdf", "application/pdf")[1])
        req = __import__("urllib.request").request
        with req.urlopen(f"{base}/a/{token}/{self.sid}/{doc['id']}") as r:
            self.assertIn("attachment;", r.headers["Content-Disposition"])  # only images open in the window
            self.assertEqual(r.headers["Content-Security-Policy"].split(";")[-1].strip(), "sandbox")
        self.assertEqual(up(PNG, "x.png", "image/png", tok="wrong")[0], 403)
        self.assertEqual(up(PNG, "x.png", "image/png", doc="nope")[0], 400)
        self.assertEqual(request(f"{base}/a/wrong/{self.sid}/{img['id']}")[0], 403)
        self.assertEqual(request(f"{base}/a/{token}/{self.sid}/nope")[0], 404)
