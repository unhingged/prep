import io
import json
import subprocess
import sys
from pathlib import Path
from unittest import mock

from helpers import ROOT, PrepTestCase
from test_page import DOC

import prep_mcp
from preplib import output, page, store

UI_CLIENT = {"capabilities": {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": ["text/html;profile=mcp-app"]}}},
             "protocolVersion": "2025-06-18", "clientInfo": {"name": "test", "version": "1"}}


class McpTests(PrepTestCase):
    def setUp(self):
        super().setUp()
        env = mock.patch.dict("os.environ", {"CLAUDE_CODE_ENTRYPOINT": "claude-desktop"})
        env.start()
        self.addCleanup(env.stop)
        self.buf = io.StringIO()
        self.server = prep_mcp.Server(out=self.buf)
        self.n = 0
        self.html = self.tmp / "offer.html"
        self.html.write_text(DOC.replace("@page { size: A4; margin: 20mm 18mm; }", ""), encoding="utf-8")

    def rpc(self, method, params=None):
        self.n += 1
        self.buf.seek(0)
        self.buf.truncate()
        self.server.handle({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        msg = json.loads(self.buf.getvalue())
        self.assertEqual(msg["id"], self.n)
        return msg

    def call(self, name, **args):
        return self.rpc("tools/call", {"name": name, "arguments": args})["result"]

    def test_tools_and_the_view(self):
        init = self.rpc("initialize", UI_CLIENT)["result"]
        self.assertEqual(init["serverInfo"]["name"], "prep")
        tools = {t["name"]: t for t in self.rpc("tools/list")["result"]["tools"]}
        self.assertEqual(tools["prep_review"]["_meta"]["ui"]["resourceUri"], "ui://prep/review")
        self.assertEqual(tools["prep_submit"]["_meta"]["ui"]["visibility"], ["app"])
        view = self.rpc("resources/read", {"uri": "ui://prep/review"})["result"]["contents"][0]
        self.assertEqual(view["mimeType"], "text/html;profile=mcp-app")
        self.assertIn("ui/initialize", view["text"])
        self.assertIn("window.__prepStart = function", view["text"])
        self.assertNotIn("__PREP_", view["text"])

    def test_no_tools_without_views_or_in_a_terminal(self):
        self.rpc("initialize", {"capabilities": {}})
        self.assertEqual(self.rpc("tools/list")["result"]["tools"], [])
        with mock.patch.dict("os.environ", {"CLAUDE_CODE_ENTRYPOINT": "cli"}):
            init = self.rpc("initialize", UI_CLIENT)["result"]
        self.assertIn("terminal", init["instructions"])
        self.assertEqual(self.rpc("tools/list")["result"]["tools"], [])

    def test_a_whole_review(self):
        self.rpc("initialize", UI_CLIENT)
        res = self.call("prep_review", file=str(self.html), title="Offer")
        sid = res["structuredContent"]["data"]["session"]
        self.assertIn(f"[prep session {sid}]", res["content"][0]["text"])
        self.assertIn('data-prep="e06"', res["structuredContent"]["html"])
        self.assertNotIn("<script nonce", res["structuredContent"]["html"])  # the view brings the code

        self.assertFalse(self.call("prep_draft", session=sid, draft={"off": ["e09"], "comments": []}).get("isError"))
        self.assertEqual(page.load_draft(sid, 1)["off"], ["e09"])
        sub = self.call("prep_submit", session=sid, answer={"action": "page", "off": ["e09"],
                                                             "comments": [{"id": "e06", "text": "Shorter"}]})
        self.assertEqual(sub["structuredContent"]["action"], "rework")

        req = self.call("prep_requests", session=sid)["structuredContent"]
        self.assertEqual([c["id"] for c in req["comments"]], ["e06"])
        self.assertIn('data-prep="e06"', req["comments"][0]["html"])
        self.assertTrue(self.call("prep_review", session=sid).get("isError"))  # rework first

        rw = self.call("prep_rework", session=sid, el="e06", html="<p>Basic: €12.</p>", reply="Shorter.")
        self.assertEqual(rw["structuredContent"]["left"], [])
        nxt = self.call("prep_review", session=sid)["structuredContent"]["data"]
        self.assertEqual((nxt["round"], nxt["changed"]["e06"]["reply"]), (2, "Shorter."))

        self.call("prep_submit", session=sid, answer={"action": "page", "off": ["e09"], "comments": [], "finish": True})
        self.assertIn("prep_assemble", self.call("prep_requests", session=sid)["structuredContent"]["next"])
        res = self.call("prep_assemble", session=sid)["structuredContent"]
        self.assertEqual([Path(f).name for f in res["files"]], ["offer.prepped.html"])
        final = (self.tmp / "offer.prepped.html").read_text(encoding="utf-8")
        self.assertIn("<p>Basic: €12.</p>", final)
        self.assertNotIn("Pro</li>", final)

    def test_the_documents_own_images_come_inline(self):
        (self.tmp / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")  # the view can't load files
        self.rpc("initialize", UI_CLIENT)
        html = self.call("prep_review", file=str(self.html), title="Offer")["structuredContent"]["html"]
        self.assertIn('src="data:image/png;base64,iVBORw0KGgo="', html)
        self.assertNotIn('src="logo.png"', html)
        (self.tmp / "sub").mkdir()
        (self.tmp / "sub" / "notes.txt").write_text("private", encoding="utf-8")
        kept = '<img src="../logo.png"><img src="notes.txt"><img src="https://example.com/a.png">'
        self.assertEqual(page.inline_images(kept, self.tmp / "sub"), kept)  # nothing above its folder, nothing but images

    def test_errors_come_back_as_tool_errors(self):
        self.rpc("initialize", UI_CLIENT)
        plain = self.tmp / "note.txt"
        plain.write_text("Subject: Hi\n\nHello Anna,\n\nThanks.\n", encoding="utf-8")
        res = self.call("prep_review", file=str(plain), sections=[{"title": "Body", "starts_with": "Hello Anna"}])
        self.assertIn('<h1 class="subj"', res["structuredContent"]["html"])  # any text opens as a page now
        self.assertIn('data-title="Body"', res["structuredContent"]["html"])
        self.assertTrue(self.call("prep_review", file=str(self.tmp / "missing.txt"))["isError"])
        self.assertTrue(self.call("prep_nope")["isError"])
        self.assertEqual(self.rpc("nope/method")["error"]["code"], -32601)

    def test_stdio(self):
        lines = "\n".join(json.dumps(m) for m in [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": UI_CLIENT},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]) + "\nnot json\n"
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "prep_mcp.py")], input=lines, capture_output=True,
                             text=True, timeout=30, env={"PREP_HOME": str(self.tmp / "home"), "PATH": "/usr/bin:/bin"})
        msgs = [json.loads(x) for x in out.stdout.splitlines()]
        self.assertEqual([m.get("id") for m in msgs], [1, 2, None])
        self.assertEqual(msgs[2]["error"]["code"], -32700)
