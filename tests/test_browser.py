"""The prep window in a real (headless) Chrome: what the person sees and does, round by round.

Skipped when no Chrome, Chromium, Brave or Edge is installed, or with PREP_SKIP_BROWSER_TESTS=1.
"""

import json
import struct
from pathlib import Path
import threading
import time
import unittest
import zlib

from helpers import PrepTestCase  # first: it puts preplib on the path
import cdp  # noqa: I100
from test_page import DOC
from test_textpage import MAIL

from preplib import host, page, store, window


# system notifications, recorded instead of shown, and a person who is in another app
NOTIFY = """window.__notes = [];
window.Notification = class { constructor(title, o) { window.__notes.push({ title, body: (o || {}).body, renotify: !!(o || {}).renotify }); } close() {}
  static requestPermission() { window.Notification.permission = 'granted'; return Promise.resolve('granted'); } };
window.Notification.permission = 'default';
document.hasFocus = () => false;"""


def png(w: int, h: int) -> bytes:
    raw = b"".join(b"\x00" + b"\x7c\x9c\xff" * w for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)  # noqa: E731
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


@unittest.skipUnless(cdp.available(), "needs Chrome, Chromium, Brave or Edge")
class WindowInChromeTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        self.cli("config", "set", "after_answer", "message")  # the test's window must stay open to be looked at
        self.cli("config", "set", "send_undo", "0")  # Send goes at once, unless a test looks at its Undo
        (self.tmp / "doc").mkdir()
        html = self.tmp / "doc" / "offer.html"
        html.write_text(DOC, encoding="utf-8")
        (self.tmp / "doc" / "logo.png").write_bytes(png(40, 12))
        self.sid = self.cli("new", "--file", str(html), "--title", "Offer")[1]["session"]
        self.urls, self.results = [], {}

        def opener(url, choice, **kw):
            self.urls.append(url)
            return {"ok": True, "method": "test"}

        self.opener = opener
        self.c = cdp.Chrome()
        self.addCleanup(self.c.close)

    def tearDown(self):
        for h in list(host._inproc.values()):
            h.stop()
        host._inproc.clear()
        super().tearDown()

    # ---------------------------------------------------------------- Claude's side
    def ask(self, sid, name):
        def run():
            self.results[name] = window.ask(sid, opener=self.opener, timeout=90)
        threading.Thread(target=run, daemon=True).start()

    def result(self, name, timeout=20):
        end = time.monotonic() + timeout
        while name not in self.results:
            self.assertLess(time.monotonic(), end, f"no answer for {name}")
            time.sleep(0.05)
        return self.results.pop(name)

    def rework(self, sid, el, html, reply="Done."):
        code, res = self.cli("rework", "--session", sid, "--el", el, "--reply", reply, stdin=html)
        self.assertEqual(code, 0, res)

    # ---------------------------------------------------------------- the person's side
    def open_window(self):
        end = time.monotonic() + 10
        while not self.urls:
            self.assertLess(time.monotonic(), end, "the window was never opened")
            time.sleep(0.05)
        self.c.navigate(self.urls[0])
        self.shown()

    def shown(self, key=None):
        """Waits until the window shows a document (that one, when given) with its review layer ready."""
        cond = "return !!R && d.readyState === 'complete'" + (f" && f.src.includes({json.dumps(key)})" if key else "")
        self.c.until(cond, frame=True)

    def part(self, text):
        """The innermost part whose text has `text`, scrolled into view: its id and box in window coordinates."""
        body = ("const e = [...d.querySelectorAll('[data-prep]')].filter((e) => e.textContent.includes(TEXT)).pop();"
                "if (!e) return null; e.scrollIntoView({block: 'center'}); const r = e.getBoundingClientRect();"
                "return {id: e.getAttribute('data-prep'), x: o.x + r.x, y: o.y + r.y, w: r.width, h: r.height};")
        got = self.c.frame(body.replace("TEXT", json.dumps(text)))
        self.assertIsNotNone(got, text)
        return got

    def click_part(self, text, fx=0.5, fy=0.5):
        p = self.part(text)
        self.c.click(p["x"] + p["w"] * fx, p["y"] + p["h"] * fy)
        return p["id"]

    def ui(self, js):
        return self.c.frame(js)

    def at(self, eid, fx=0.5):
        """Where part `eid` is in the window, scrolled into view."""
        return self.ui(f"const e = d.querySelector('[data-prep={eid}]'); e.scrollIntoView({{block: 'center'}}); const r = e.getBoundingClientRect();"
                       f"return {{x: o.x + r.x + r.width * {fx}, y: o.y + r.y + r.height / 2}};")

    def picks(self):
        """The parts the docked bar holds, for one comment."""
        return self.ui("return [...R.querySelectorAll('.bar.dock [data-pk]')].map((x) => x.dataset.pk)")

    def send(self):
        self.ui("R.querySelector('.go').click(); return true;")

    def finish_yes(self):
        """Says yes to Finish's second check."""
        self.c.until("!document.getElementById('scrim').hidden && !!document.querySelector('#dlg [data-b=yes]')")
        self.c.eval("document.querySelector('#dlg [data-b=yes]').click()")

    # ---------------------------------------------------------------- the tests
    def test_a_review_from_the_first_mark_to_finish(self):
        self.ask(self.sid, "r1")
        self.open_window()
        c = self.c
        # one document gets the whole window, and its own image loads from its folder
        self.assertTrue(c.eval("document.getElementById('dock').hidden && document.getElementById('tab').hidden"))
        self.assertGreater(c.until("const i = d.querySelector('img'); return i.complete && i.naturalWidth", frame=True), 0)

        self.assertEqual(self.click_part("Our Basic plan", 0.2), "e06")
        c.type("Shorter")
        c.key("Enter")
        self.assertEqual(self.click_part("€29", 0.1), "e13")
        c.key("Backspace", cdp.MOD)
        c.key("Escape")
        self.assertEqual(self.ui("return R.querySelector('.sum').textContent"),
                         "Claude will rework 1 part, and leave out 1 part. The next round shows the changes.")
        self.send()
        r = self.result("r1")
        self.assertEqual((r["action"], r["off"]), ("rework", ["e13"]))
        self.assertEqual([(x["id"], [a["comment"] for a in x["asks"]]) for x in r["comments"]], [("e06", ["Shorter"])])
        self.assertIn("Claude is working", c.until("!document.getElementById('cover').hidden && document.getElementById('cover').textContent"))

        self.assertIn("0 of 1 part reworked", c.eval("document.getElementById('cover').textContent"))  # how far Claude got
        self.rework(self.sid, "e06", '<p>Basic: €12 a month. <a href="#x">See more</a></p>', "Shorter.")
        c.until("document.getElementById('cover').textContent.includes('All of it reworked')")
        self.assertIn("“Shorter.”", c.eval("document.getElementById('cover').textContent"))
        self.assertIn("Claude is working… 1/1", c.eval("document.querySelector('.doc').textContent"))  # and on its card
        self.ask(self.sid, "r2")
        c.until("const e = d.querySelector('[data-prep=\"e06\"]'); return e && e.textContent.startsWith('Basic: €12')", frame=True)
        self.assertTrue(c.eval("document.getElementById('cover').hidden"))
        c.until("return R.querySelector('.layer').textContent.includes('e06 · what changed')", frame=True)

        # what Claude changed, word by word: removed words struck through, added ones painted, the text itself untouched
        shown = ("const e = d.querySelector('[data-prep=\"e06\"]'); const h = d.defaultView.CSS.highlights.get('prep-ins');"
                 "return {del: [...e.querySelectorAll('prep-del')].map((x) => x.dataset.t), ins: h ? h.size : 0, text: e.textContent.trim()};")
        self.assertEqual(self.ui(shown), {"del": ["Our Basic plan is €12."], "ins": 1, "text": "Basic: €12 a month. See more"})
        self.click_part("Basic: €12", 0.5)
        self.assertIn("5 words out, 4 in", self.ui("return R.querySelector('.bar .said').textContent"))
        c.key("Escape")
        c.key("c")  # every change hidden, then shown again
        self.assertEqual(self.ui(shown), {"del": [], "ins": 0, "text": "Basic: €12 a month. See more"})
        c.key("c")
        self.assertEqual(self.ui(shown)["del"], ["Our Basic plan is €12."])
        self.assertEqual(self.ui("return R.querySelector('.send').textContent.trim()").split()[0], "Finish")
        self.send()
        self.finish_yes()  # Finish asks once more
        self.assertEqual(self.result("r2")["action"], "finish")
        c.until("!document.getElementById('empty').hidden")
        self.assertEqual(c.errors(), [])

    def test_two_sessions_share_the_window_and_leave_stops_one(self):
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        other = self.cli("new", "--file", str(mail), "--title", "Pricing email")[1]["session"]
        self.ask(self.sid, "a")
        self.open_window()
        self.ask(other, "b")  # another Claude session asks while the window is open
        c = self.c
        c.until("document.querySelectorAll('.doc').length === 2 && !document.getElementById('dock').hidden")
        self.assertEqual(c.eval("document.getElementById('sub').textContent"), "2 documents in 2 projects")  # two folders
        self.assertEqual(len(self.urls), 1)

        card = c.eval(f"(() => {{ const r = document.querySelector('.doc[data-key=\"{other}\"]').getBoundingClientRect();"
                      " return {x: r.x + r.width / 2, y: r.y + 30}; })()")
        c.click(card["x"], card["y"])
        self.shown(other)
        self.ui("R.querySelector('.quit').click(); return true;")
        self.assertIn("Leave this document without changes?", self.ui("return R.querySelector('.rconfirm').textContent"))
        self.ui("R.querySelector('.rconfirm [data-c=abandon]').click(); return true;")
        self.assertEqual(self.result("b")["action"], "abandon")
        self.assertNotIn("a", self.results)  # the other session keeps waiting
        c.until("document.querySelectorAll('.doc').length === 1 && document.getElementById('dock').hidden")

        self.shown(self.sid)
        self.send()
        self.finish_yes()  # Finish asks once more
        self.assertEqual(self.result("a")["action"], "finish")
        self.assertEqual(c.errors(), [])

    def test_more_documents_than_fit_scroll_along_the_strip(self):
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        others = [self.cli("new", "--file", str(mail), "--title", f"Email {n}")[1]["session"] for n in range(2, 9)]
        self.ask(self.sid, "a")
        self.open_window()
        for n, sid in enumerate(others):
            self.ask(sid, f"b{n}")
        c = self.c
        c.until("document.querySelectorAll('.doc').length === 8")
        b = c.eval("(() => { const s = document.getElementById('docs'), r = s.getBoundingClientRect();"
                   " return {win: innerWidth, right: r.right, inner: s.clientWidth, content: s.scrollWidth, y: r.y + r.height / 2,"
                   " close: document.getElementById('close').getBoundingClientRect().right}; })()")
        self.assertLessEqual(b["right"], b["win"])  # the strip fits the window
        self.assertLessEqual(b["close"], b["win"])  # and so does its hide button
        self.assertGreater(b["content"], b["inner"])  # the cards run past it

        c.send("Input.dispatchMouseEvent", type="mouseWheel", x=b["win"] / 2, y=b["y"], deltaX=0, deltaY=240)
        c.until("document.getElementById('docs').scrollLeft > 0")  # a plain mouse wheel scrolls it sideways
        c.eval("document.getElementById('docs').scrollLeft = 0")
        for _ in others:  # ⌥→ to the last document brings its card into view
            c.eval("document.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowRight', altKey: true}))")
        c.until("(() => { const s = document.getElementById('docs').getBoundingClientRect(),"
                " r = [...document.querySelectorAll('.doc')].pop().getBoundingClientRect();"
                " return r.left >= s.left && r.right <= s.right + 1; })()")
        self.assertEqual(c.eval("document.querySelector('.doc.on .no').textContent"), "8")
        self.assertEqual(c.eval("document.scrollingElement.scrollLeft + document.querySelector('.app').scrollLeft"), 0)
        self.assertEqual(c.errors(), [])

    def test_a_section_and_an_image_zoom_into_a_dialog_to_comment_on(self):
        self.ask(self.sid, "r1")
        self.open_window()
        c = self.c
        p = self.part("Our Basic plan")  # the pointer in the section: its way into the zoom
        c.send("Input.dispatchMouseEvent", type="mouseMoved", x=p["x"] + 20, y=p["y"] + p["h"] / 2, button="none")
        z = c.until("""const b = R.querySelector('.zin'); if (!b) return null; const r = b.getBoundingClientRect();
                       return {id: b.dataset.zoom, x: o.x + r.x + r.width / 2, y: o.y + r.y + r.height / 2};""", frame=True)
        self.assertEqual(z["id"], "e04")
        c.click(z["x"], z["y"])
        c.until("return !R.querySelector('.zhead').hidden", frame=True)
        fit = self.ui("""const z = d.querySelector('prep-zoom'), sec = d.querySelector('[data-prep=e04]'), paper = z.shadowRoot.querySelector('.paper');
          const c = z.shadowRoot.querySelector('.card').getBoundingClientRect(), s = sec.getBoundingClientRect();
          return {inside: z.contains(sec), copy: !!d.body.querySelector('section[aria-hidden]:not([data-prep])'), title: R.querySelector('.zhead b').textContent,
                  fits: s.left >= c.left && s.right <= c.right, wraps: paper.scrollWidth <= paper.clientWidth, larger: s.width > 0};""")
        self.assertEqual(fit, {"inside": True, "copy": True, "title": "Plans", "fits": True, "wraps": True, "larger": True})

        self.assertEqual(self.click_part("Our Basic plan", 0.2), "e06")  # the same comments as on the page
        c.type("Say it per month")
        c.key("Enter")
        self.ui("R.querySelector('.zwhole textarea').focus(); return true;")
        c.type("Tighter, one screen")
        c.key("Enter")
        self.assertIn("2 marks", self.ui("return R.querySelector('.zhead').textContent"))
        c.key("Escape")
        c.until("return R.querySelector('.zhead').hidden && d.querySelector('[data-prep=e04]').parentElement === d.body && !d.querySelector('prep-zoom').children.length", frame=True)
        self.assertIn("e04 · comment", self.ui("return R.querySelector('.layer').textContent"))  # the marks stay on the page

        logo = self.ui("""const e = d.querySelector('[data-prep=e17]'); e.scrollIntoView({block: 'center'}); const r = e.getBoundingClientRect();
                          return {x: o.x + r.x + r.width / 2, y: o.y + r.y + r.height / 2};""")
        c.click(logo["x"], logo["y"])  # a logo too small for the button on it: through its bar
        c.until("return !!R.querySelector('.bar [data-a=zoom]')", frame=True)
        self.ui("R.querySelector('.bar [data-a=zoom]').click(); return true;")
        c.until("return !R.querySelector('.zhead').hidden", frame=True)
        box = self.ui("const r = d.querySelector('[data-prep=e17]').getBoundingClientRect(); return {x: o.x + r.x, y: o.y + r.y, w: r.width, h: r.height};")
        self.assertGreater(box["w"], 40 * 2)  # a 40 px logo, scaled up to be seen
        c.drag(box["x"] + box["w"] * 0.1, box["y"] + box["h"] * 0.2, box["x"] + box["w"] * 0.6, box["y"] + box["h"] * 0.9)
        self.assertIn("area 50%", self.ui("return R.querySelector('.bar .qt').textContent"))
        c.type("Use the dark logo here")
        c.key("Enter")
        c.until("return R.querySelectorAll('.area.note').length === 1", frame=True)
        c.key("Escape")
        c.until("return R.querySelector('.zhead').hidden", frame=True)

        self.send()
        r = self.result("r1")
        asks = {x["id"]: x["asks"] for x in r["comments"]}
        self.assertEqual(asks["e04"], [{"comment": "Tighter, one screen", "quote": ""}])
        self.assertEqual(asks["e06"], [{"comment": "Say it per month", "quote": ""}])
        a = asks["e17"][0]
        self.assertEqual((a["comment"], round(a["area"]["x"], 1), round(a["area"]["w"], 1)), ("Use the dark logo here", 0.1, 0.5))
        self.assertEqual(c.errors(), [])

    def test_one_comment_on_several_parts(self):
        self.ask(self.sid, "r1")
        self.open_window()
        c = self.c
        p = self.at("e08")
        c.click(p["x"], p["y"])  # Basic, the first item
        c.type("Name them the same way")
        p = self.at("e09")
        c.click(p["x"], p["y"], cdp.MOD)  # ⌘-click Pro, under the bar: the bar docks and keeps what was typed
        got = self.ui("const b = R.querySelector('.bar'); return {dock: b.classList.contains('dock'), text: b.querySelector('textarea').value};")
        self.assertEqual((got, self.picks()), ({"dock": True, "text": "Name them the same way"}, ["e08", "e09"]))
        p = self.at("e13")
        c.click(p["x"], p["y"], 8)  # ⇧-click the Pro row: every part from Pro down to it
        self.assertEqual(self.picks(), ["e08", "e09", "e11", "e12", "e13"])
        p = self.at("e11")
        c.click(p["x"], p["y"], cdp.MOD)  # the header row out again
        self.assertEqual(self.picks(), ["e08", "e09", "e12", "e13"])
        c.key("Enter")
        layer = c.until("const t = R.querySelector('.layer').textContent; return t.includes('4 parts') && t", frame=True)
        self.assertIn("e08–e09 · comment on 4 parts", layer)  # one box around the parts that follow one another
        self.assertIn("e12–e13 · comment on 4 parts", layer)

        r = self.ui("""const a = d.querySelector('[data-prep=e05]').getBoundingClientRect(), b = d.querySelector('[data-prep=e06]').getBoundingClientRect();
                       return {x1: o.x + 3, y1: o.y + a.top - 4, x2: o.x + b.left + b.width / 2, y2: o.y + b.top + b.height / 2};""")
        c.drag(r["x1"], r["y1"], r["x2"], r["y2"])  # from the margin across the heading and the paragraph
        self.assertEqual(self.picks(), ["e05", "e06"])
        c.type("One idea per line")
        c.key("Escape")  # kept, as on one part

        p = self.at("e09")
        c.click(p["x"], p["y"])  # Pro on its own: its bar names the comment it shares
        self.assertIn("with e08, e12, e13", self.ui("return R.querySelector('.bar .others').textContent"))
        self.ui("R.querySelector('.bar [data-g]').click(); return true;")
        self.assertEqual(self.picks(), ["e08", "e09", "e12", "e13"])
        self.assertEqual(self.ui("return R.querySelector('.bar textarea').value"), "Name them the same way")
        c.key("Escape")
        p = self.at("e02")
        c.click(p["x"], p["y"])
        c.key("ArrowRight", 8)  # ⇧→: the next part too
        self.assertEqual(self.picks(), ["e02", "e03"])
        c.key("Escape")  # nothing typed, nothing kept

        time.sleep(0.6)  # the draft reaches the session
        c.eval("location.reload()")
        self.shown()
        c.until("return R.querySelector('.layer').textContent.includes('e08–e09 · comment on 4 parts')", frame=True)  # a reload keeps them shared
        rows = self.ui("return [...R.querySelectorAll('.rows li[data-lit]')].map((x) => x.querySelector('.l1').textContent.trim())")
        self.assertEqual(len(rows), 2)
        self.assertIn("Parts that share a comment are reworked together.", self.ui("return R.querySelector('.sum').textContent"))
        self.send()
        res = self.result("r1")
        asks = {x["id"]: x["asks"] for x in res["comments"]}
        self.assertEqual(sorted(asks), ["e05", "e06", "e08", "e09", "e12", "e13"])
        self.assertEqual(asks["e08"], [{"comment": "Name them the same way", "quote": "", "with": ["e09", "e12", "e13"]}])
        self.assertEqual(asks["e06"], [{"comment": "One idea per line", "quote": "", "with": ["e05"]}])
        self.assertEqual(c.errors(), [])

    # ---------------------------------------------------------------- the strip: groups, and acting on a document from its card
    def card_action(self, key, act):
        """Points at a document's card and clicks one of its quick actions (send, finish, menu)."""
        c = self.c
        p = c.eval(f"(() => {{ const r = document.querySelector('.doc[data-key=\"{key}\"] .thumb').getBoundingClientRect(); return {{x: r.x + r.width / 2, y: r.y + 20}}; }})()")
        c.send("Input.dispatchMouseEvent", type="mouseMoved", x=p["x"], y=p["y"], button="none")
        b = c.until(f"(() => {{ const b = document.querySelector('.doc[data-key=\"{key}\"] [data-do={act}]'); if (!b) return null;"
                    " const r = b.getBoundingClientRect(); return {x: r.x + r.width / 2, y: r.y + r.height / 2}; })()")
        c.click(b["x"], b["y"])

    def menu_item(self, act):
        self.c.until(f"!document.getElementById('menu').hidden && !!document.querySelector('#menu [data-act={act}]:not([disabled])')")
        self.c.eval(f"document.querySelector('#menu [data-act={act}]').click()")

    def test_the_strip_groups_documents_and_sends_or_finishes_them_from_a_card(self):
        (self.tmp / "mail").mkdir()
        mails = []
        for n in (1, 2):
            f = self.tmp / "mail" / f"pricing-{n}.txt"
            f.write_text(MAIL, encoding="utf-8")
            mails.append(self.cli("new", "--file", str(f), "--title", f"Pricing email {n}")[1]["session"])
        s2 = store.load_session(mails[1])  # a comment left in an earlier window, never opened in this one
        page.save_draft(mails[1], s2["page"]["round"], {"comments": [{"id": "e03", "text": "Warmer"}], "off": []})
        self.ask(self.sid, "a")
        self.open_window()
        for n, sid in enumerate(mails):
            self.ask(sid, f"m{n}")
        c = self.c
        c.until("document.querySelectorAll('.doc[data-key]').length === 3")
        groups = c.eval("[...document.querySelectorAll('.grp .gh b')].map((b) => b.textContent)")
        self.assertEqual(groups, ["doc", "mail"])  # by project: the folder each document is in
        self.assertEqual(c.eval("document.getElementById('sub').textContent"), "3 documents in 2 projects")

        self.card_action(mails[1], "send")  # its card counts the draft's comment, and sends it without opening it
        res = self.result("m1")
        self.assertEqual((res["action"], res["comments"][0]["asks"][0]["comment"]), ("rework", "Warmer"))

        self.click_part("Our Basic plan", 0.3)  # a comment in the open document, then Finish from its card
        c.type("Say it per month")
        c.key("Enter")
        self.card_action(self.sid, "finish")
        c.until("!document.getElementById('scrim').hidden")
        self.assertIn("1 comment that hasn't gone to Claude", c.eval("document.getElementById('dlg').textContent"))
        c.eval("document.querySelector('#dlg [data-b=anyway]').click()")
        res = self.result("a")
        self.assertEqual((res["action"], res["comments"]), ("finish", []))  # written as it is, the comment not sent
        c.until("document.querySelectorAll('.doc[data-key]').length === 2")  # the email sent stays, while Claude works on it

        c.eval("document.querySelector('#by [data-by=none]').click()")  # no groups
        self.assertEqual(c.eval("document.querySelectorAll('.grp').length"), 0)
        self.assertEqual(c.errors(), [])

    def test_a_pdf_and_discarding_from_the_strip_the_files_kept_or_in_the_trash(self):
        from unittest import mock
        from preplib import trash
        (self.tmp / "mail").mkdir()
        mails = []
        for n in (1, 2):
            f = self.tmp / "mail" / f"pricing-{n}.txt"
            f.write_text(MAIL, encoding="utf-8")
            mails.append(self.cli("new", "--file", str(f), "--title", f"Pricing email {n}")[1]["session"])
        bin_ = self.tmp / "Trash"
        bin_.mkdir()

        def fake_trash(paths):  # never the real Trash in a test
            moved = []
            for p in paths:
                p.rename(bin_ / p.name)
                moved.append(str(p))
            return moved, []
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(trash, "move", fake_trash).start()
        mock.patch.object(trash, "available", lambda: True).start()
        self.ask(self.sid, "a")
        self.open_window()
        for n, sid in enumerate(mails):
            self.ask(sid, f"m{n}")
        c = self.c
        c.until("document.querySelectorAll('.doc[data-key]').length === 3")

        got = c.eval("""fetch('/pdf', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Prep-Token': JSON.parse(document.getElementById('prep-data').textContent).token},
                       body: JSON.stringify({docs: [{doc: %s}]})}).then(async (r) => ({type: r.headers.get('Content-Type'), name: r.headers.get('Content-Disposition'),
                       head: new TextDecoder().decode((await r.arrayBuffer()).slice(0, 5))}))""" % json.dumps(self.sid))
        self.assertEqual((got["type"], got["head"]), ("application/pdf", "%PDF-"))  # as it stands, printed
        self.assertIn("offer.pdf", got["name"])

        self.card_action(mails[0], "menu")
        self.menu_item("discard")  # the card goes at once, with an Undo
        c.until("document.querySelectorAll('.doc[data-key]').length === 2 && document.getElementById('toast').textContent.includes('Undo')")
        c.eval("document.querySelector('#toast [data-t]').click()")
        c.until("document.querySelectorAll('.doc[data-key]').length === 3")
        self.assertNotIn("m0", self.results)  # undone: its session heard nothing
        self.card_action(mails[0], "menu")
        self.menu_item("discard")
        res = self.result("m0", timeout=20)  # after the Undo has passed
        self.assertEqual(res["action"], "abandon")
        self.assertTrue((self.tmp / "mail" / "pricing-1.txt").exists())  # its files stay

        self.card_action(mails[1], "menu")
        self.menu_item("delete")
        c.until("!document.getElementById('scrim').hidden && document.getElementById('dlg').textContent.includes('pricing-2.txt')")
        self.assertIn("Move 1 file to the Trash", c.eval("document.getElementById('dlg').textContent"))
        c.eval("document.querySelector('#dlg [data-b=hard]').click()")
        res = self.result("m1")
        self.assertEqual((res["action"], res["deleted"], [Path(x).name for x in res["trashed"]]), ("abandon", True, ["pricing-2.txt"]))
        self.assertTrue((bin_ / "pricing-2.txt").exists())
        self.assertFalse(store.session_dir(mails[1]).exists())  # prep forgot the review once its session read the answer
        self.assertEqual(c.errors(), [])

    def test_send_waits_with_an_undo_and_finish_asks_once_more(self):
        self.cli("config", "set", "send_undo", "2")
        self.ask(self.sid, "a")
        self.open_window()
        c = self.c
        self.click_part("Our Basic plan", 0.2)
        c.type("Shorter")
        c.key("Enter")
        self.send()
        c.until("document.getElementById('toast').textContent.includes('Undo')")
        self.assertIn("Sending “Offer” in", c.eval("document.getElementById('toast').textContent"))
        c.eval("document.querySelector('#toast [data-t]').click()")  # Undo: nothing goes
        time.sleep(2.6)
        self.assertNotIn("a", self.results)
        self.send()  # again, and this time it goes when the seconds are up
        r = self.result("a")
        self.assertEqual((r["action"], [x["id"] for x in r["comments"]]), ("rework", ["e06"]))

        self.rework(self.sid, "e06", '<p>Basic: €12 a month. <a href="#x">See more</a></p>', "Shorter.")
        self.ask(self.sid, "a2")
        c.until("const e = d.querySelector('[data-prep=\"e06\"]'); return e && e.textContent.startsWith('Basic: €12')", frame=True)  # round 2 is in
        self.send()  # nothing marked: a Finish, which asks once more
        c.until("!document.getElementById('scrim').hidden && !!document.querySelector('#dlg [data-b=yes]')")
        self.assertIn("Finish “Offer”?", c.eval("document.getElementById('dlg').textContent"))
        self.assertIn("With Claude's 1 change", c.eval("document.getElementById('dlg').textContent"))
        c.key("Enter")  # pressed right away, like a second ⌘⏎: not an answer
        time.sleep(0.3)
        self.assertFalse(c.eval("document.getElementById('scrim').hidden"))
        c.eval("document.querySelector('#dlg [data-b=cancel]').click()")  # Not yet
        time.sleep(0.5)
        self.assertNotIn("a2", self.results)
        self.send()
        self.finish_yes()
        self.assertEqual(self.result("a2")["action"], "finish")
        self.assertEqual(c.errors(), [])

    def test_finishing_an_email_asks_where_it_goes(self):
        from preplib import places
        places.save({"gmail": "on", "claude-docs": "on", "drive": "signin"})  # what Claude reported it can reach
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        sid = self.cli("new", "--file", str(mail), "--title", "Pricing email")[1]["session"]
        self.ask(self.sid, "a")
        self.open_window()
        self.ask(sid, "m")
        c = self.c
        c.until("document.querySelectorAll('.doc[data-key]').length === 2")
        self.card_action(sid, "finish")
        c.until("!document.getElementById('scrim').hidden && !!document.querySelector('#dlg [data-pl]')")
        got = c.eval("[...document.querySelectorAll('#dlg [data-pl]')].map((x) => [x.dataset.pl, x.classList.contains('on')])")
        self.assertEqual(got, [["gmail-reply", True], ["gmail-draft", False], ["copy", False]])  # an email's places; its reply, as a draft, to start with
        c.eval("document.querySelector('#dlg [data-own]').focus()")
        c.type("Copy Bence too")
        self.assertIn("reply in its Gmail thread", c.eval("document.querySelector('#dlg [data-sum]').textContent"))
        c.eval("document.querySelector('#dlg [data-b=go]').click()")
        res = self.result("m")
        self.assertEqual(res["action"], "finish")
        self.assertEqual(res["deliver"], {"then": [{"place": "gmail-reply", "send": False, "reply_all": True}], "next": "Copy Bence too"})
        self.assertIn("references/deliver.md", res["next"])
        self.assertEqual(c.errors(), [])

    def test_syncing_with_google_docs_brings_their_comments_onto_the_page(self):
        from preplib import places, sync
        places.save({"drive": "on"})  # what Claude reported it can reach
        self.ask(self.sid, "a")
        self.open_window()
        c = self.c
        self.ui("R.querySelector('.rail .sy').click(); return true;")  # the cloud on the rail opens the panel
        c.until("!document.getElementById('sp').hidden && !!document.querySelector('#sp [data-pick]')")
        got = c.eval("[...document.querySelectorAll('#sp [data-pick]')].map((x) => [x.dataset.pick, x.classList.contains('on')])")
        self.assertEqual(got, [["gdocs", True], ["drive-pdf", False], ["claude-doc", False]])  # what fits a designed page; Google Docs to start with
        c.eval("document.querySelector('#sp [data-sy=connect]').click()")
        res = self.result("a")  # the waiting session is woken to make the copy
        self.assertEqual((res["status"], res["docs"][0]["why"], res["docs"][0]["place"]), ("sync", "connect", "gdocs"))
        c.until("document.getElementById('sp').textContent.includes('Claude is making the copy in Google Docs')")

        self.cli("sync", "--session", self.sid)
        self.cli("synced", "--session", self.sid, stdin=json.dumps({
            "pushed": {"url": "https://docs.google.com/document/d/abc/edit", "id": "abc", "name": "Offer"},
            "comments": [{"id": "c1", "author": "Anna Kovács", "at": "2026-12-04T09:10:00Z", "text": "Per month?", "quote": "plan is €12"},
                         {"id": "c2", "author": "Bence Tóth", "text": "Looks good overall"}]}))
        self.ask(self.sid, "b")
        c.until("document.getElementById('sp').textContent.includes('Up to date')")
        self.assertIn("Looks like the page there.", c.eval("document.querySelector('#sp .sp-look').textContent"))
        self.assertEqual(c.eval("document.querySelectorAll('#sp [data-cm]').length"), 2)
        self.assertIn("on the whole document", c.eval("document.querySelector('#sp [data-cm=c2]').textContent"))
        # on the page: their words lit, a box on the part, and the count on the rail
        c.until("const h = f.contentWindow.CSS.highlights.get('prep-remote'); return !!h && h.size === 1", frame=True)
        self.assertIn("Anna in Google Docs", self.ui("return [...R.querySelectorAll('.chip.remote')].map((x) => x.textContent).join()"))
        self.assertEqual(self.ui("return R.querySelector('.rail .sy i').textContent"), "2")

        self.click_part("Our Basic plan", 0.3)  # the bar shows Anna's comment, to make it the person's own
        self.assertIn("Anna Kovács in Google Docs", self.ui("return R.querySelector('.bar .said.t').textContent"))
        self.ui("R.querySelector('.bar [data-ra=ask]').click(); return true;")
        self.send()
        res = self.result("b")
        self.assertEqual(res["action"], "rework")
        self.assertEqual(res["comments"][0]["asks"][0], {"comment": "Anna Kovács in Google Docs: Per month?", "quote": "plan is €12"})
        self.assertEqual(store.load_session(self.sid)["page"]["requests"][0]["remote"], "c1")  # Claude's reply goes on her thread
        self.assertEqual(sync.load(self.sid)["comments"]["c1"]["state"], "asked")
        self.assertEqual(c.errors(), [])

    def test_a_removal_comes_back_as_a_suggestion_to_accept(self):
        self.ask(self.sid, "r1")
        self.open_window()
        c = self.c
        self.assertEqual(self.click_part("€12", 0.1), "e12")  # the Basic row of the table
        c.key("Backspace", cdp.MOD)
        c.key("Escape")
        self.send()
        self.finish_yes()  # Finish asks once more
        r = self.result("r1")
        self.assertEqual((r["action"], [x["id"] for x in r["removed"]]), ("finish", ["e12"]))
        self.assertIn("Claude is checking", c.until("!document.getElementById('cover').hidden && document.getElementById('cover').textContent"))

        code, res = self.cli("suggest", "--session", self.sid, stdin=json.dumps(
            [{"id": "e06", "text": "Basic is gone from the table: drop its price here too.", "because": ["e12"]}]))
        self.assertEqual(code, 0, res)
        self.ask(self.sid, "r2")
        c.until("return R.querySelector('.layer').textContent.includes('e06 · Claude suggests')", frame=True)
        self.assertIn("Claude suggests", self.ui("return R.querySelector('.rows').textContent"))  # the list opens with it
        self.assertIn("A suggestion from Claude is still open.", self.ui("return R.querySelector('.sum').textContent"))

        self.click_part("Our Basic plan", 0.2)
        self.assertIn("because e12 is off", self.ui("return R.querySelector('.bar .said.s').textContent"))
        self.ui("R.querySelector('.bar .said.s [data-a=accept]').click(); return true;")
        c.until("return !R.querySelector('.bar .said.s') && R.querySelector('.sum').textContent.includes('rework 1 part')", frame=True)
        c.key("Escape")
        self.send()
        r = self.result("r2")
        self.assertEqual(r["action"], "rework")
        self.assertEqual(r["comments"][0]["asks"], [{"comment": "Basic is gone from the table: drop its price here too.", "quote": ""}])
        self.assertEqual(r["suggested"]["accepted"], ["e06"])
        self.assertEqual(c.errors(), [])

    def test_sending_one_document_leaves_the_others_in_review(self):
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        other = self.cli("new", "--file", str(mail), "--title", "Pricing email")[1]["session"]
        self.ask(self.sid, "a")
        self.open_window()
        self.ask(other, "b")
        c = self.c
        c.until("document.querySelectorAll('.doc').length === 2")
        state = lambda: [(d["key"], d["status"]) for d in c.eval(  # noqa: E731
            "fetch('/state?t=' + encodeURIComponent(JSON.parse(document.getElementById('prep-data').textContent).token)).then((r) => r.json())")["docs"]]

        self.shown(self.sid)
        self.click_part("Our Basic plan", 0.2)
        c.type("Shorter")
        c.key("Enter")
        self.send()  # Send in the offer: the offer alone
        r = self.result("a")
        self.assertEqual((r["action"], [x["id"] for x in r["comments"]]), ("rework", ["e06"]))
        time.sleep(0.5)
        self.assertNotIn("b", self.results)  # the email's session is still waiting for it
        self.assertEqual(state(), [(self.sid, "working"), (other, "ready")])
        self.shown(other)  # the window moved on to the email

        self.send()  # nothing marked in the email: Finish, for it alone
        self.finish_yes()  # Finish asks once more
        self.assertEqual(self.result("b")["action"], "finish")
        c.until("document.querySelectorAll('.doc').length === 1")
        self.assertEqual(state(), [(self.sid, "working")])
        self.assertEqual(c.errors(), [])

    def test_a_notification_when_a_document_arrives_or_comes_back(self):
        self.c.before_load(NOTIFY)
        mail = self.tmp / "pricing.txt"
        mail.write_text(MAIL, encoding="utf-8")
        other = self.cli("new", "--file", str(mail), "--title", "Pricing email")[1]["session"]
        self.ask(self.sid, "a")
        self.open_window()
        c = self.c
        c.until("!document.getElementById('ask').hidden")  # asks once
        self.assertEqual(c.eval("window.__notes.length"), 0)  # nothing for what the window opened with
        c.eval("document.getElementById('ask-on').click()")
        c.until("Notification.permission === 'granted'")

        self.ask(other, "b")  # a document arrives from another session
        c.until("window.__notes.length === 1")
        note = c.eval("window.__notes[0]")
        self.assertEqual((note["title"], note["renotify"]), ("New in prep: Pricing email", True))  # alerts again when replaced
        self.assertTrue(note["body"].startswith("email · "), note)
        self.assertTrue(c.eval("document.title.startsWith('(1) New in prep: Pricing email')"))

        self.shown(self.sid)
        self.click_part("Our Basic plan", 0.2)
        c.type("Shorter")
        c.key("Enter")
        self.send()
        self.assertEqual(self.result("a")["action"], "rework")
        self.rework(self.sid, "e06", '<p>Basic: €12 a month. <a href="#x">See more</a></p>', "Shorter.")
        self.ask(self.sid, "a2")  # the offer comes back from Claude
        c.until("window.__notes.length === 2")
        self.assertEqual(c.eval("window.__notes[1]"), {"title": "Offer is back from Claude", "body": "round 2 · 1 part changed", "renotify": True})
        self.assertTrue(c.eval("document.title.startsWith('(1) Offer is back from Claude')"))  # the count restarted when the window was used
        self.assertIn("Notifications are on", c.eval("document.getElementById('bell').title"))
        c.eval("document.getElementById('bell').click()")  # the bell sends a test one, to see whether the system lets it through
        c.until("window.__notes.length === 3")
        self.assertEqual(c.eval("window.__notes[2].title"), "prep notifications are on")
        self.assertIn("System Settings", c.eval("document.getElementById('toast').textContent"))
        self.assertEqual(c.errors(), [])

    def test_files_attached_to_a_comment_and_the_note_reach_claude(self):
        shot, brief = self.tmp / "layout.png", self.tmp / "brief.pdf"
        shot.write_bytes(png(30, 20))
        brief.write_bytes(b"%PDF-1.4 a tiny brief")
        pick = ("document.querySelector('main iframe:not([hidden])').contentDocument"
                ".querySelector('prep-ui').shadowRoot.querySelector('.pick')")
        self.ask(self.sid, "r1")
        self.open_window()
        c = self.c
        self.click_part("Our Basic plan", 0.2)
        self.assertTrue(self.ui("return !!R.querySelector('.bar [data-a=attach]')"))
        c.eval(pick + ".dataset.into = 'bar'")
        c.set_files(pick, [shot])  # as picked with the paperclip
        c.until("const i = R.querySelector('.bar .bf img'); return !!i && i.complete && i.naturalWidth > 0", frame=True)
        c.type("Like this layout")
        c.key("Enter")
        c.eval(pick + ".dataset.into = 'note'")
        c.set_files(pick, [brief])  # and a file on the note, with no words
        c.until("return R.querySelector('.nf').textContent.includes('brief.pdf')", frame=True)
        self.assertIn("1", self.ui("return R.querySelector('.rows .att').textContent"))
        self.send()
        r = self.result("r1")
        ask = r["comments"][0]["asks"][0]
        self.assertEqual(ask["comment"], "Like this layout")
        self.assertEqual(Path(ask["files"][0]["path"]).read_bytes(), shot.read_bytes())
        self.assertEqual(r["note"], "See the attached reference.")
        self.assertEqual(Path(r["note_files"][0]["path"]).read_bytes(), brief.read_bytes())
        self.assertEqual(c.errors(), [])
