#!/usr/bin/env python3
"""Prep as an MCP server with an MCP App view (MCP Apps 2026-01-26), for Claude Desktop.

Stdio transport, one JSON-RPC message per line, standard library only.

The loop: Claude calls prep_review, and the chat shows the document in its own
design with every block's id. The person turns parts off and comments, then
sends from the view. The view stores that through prep_submit (only the view
can call it) and posts a message in the chat. Claude reads the comments with
prep_requests, rewrites parts with prep_rework, shows the next round with
prep_review, and writes the result with prep_assemble.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from preplib import extract, page, store, textpage  # noqa: E402
from preplib.store import PrepError  # noqa: E402

VERSION = "0.1.0"
VIEW = "ui://prep/review"
MIME = "text/html;profile=mcp-app"
UI = Path(__file__).resolve().parents[1] / "ui"
UI_EXT = "io.modelcontextprotocol/ui"
SESSION = {"type": "string", "description": "The prep session id, as prep_review returned it or the person's message names it"}

TOOLS = [
    {"name": "prep_review", "title": "Review a document",
     "description": "Show a document in the chat as a page, so the person can turn parts off and comment on them, "
                    "then send. A designed HTML file (or a PDF whose HTML sits next to it or in build/) keeps its own "
                    "design; an email, Word, Markdown or other PDF is shown as a clean page (an email looks like one). "
                    "Pass file to start, or session to show the next round after prep_rework. Their message in the chat "
                    "names the session; then call prep_requests.",
     "inputSchema": {"type": "object", "properties": {
         "file": {"type": "string", "description": "Absolute path of the .html or .pdf to review"},
         "session": SESSION,
         "title": {"type": "string", "description": "A short title, when starting from a file"},
         "sections": {"type": "array", "description": "Optional, for a non-HTML document (an email, Word, Markdown): its "
                      "sections as [{title, brief, starts_with}] in order, starts_with being the first words verbatim; "
                      "they group their parts (no labels are shown). An email's plan may start after its header lines.",
                      "items": {"type": "object", "properties": {"title": {"type": "string"}, "brief": {"type": "string"},
                                                                  "starts_with": {"type": "string"}}}}}},
     "_meta": {"ui": {"resourceUri": VIEW, "visibility": ["model", "app"]}}},
    {"name": "prep_requests", "title": "Read the person's review",
     "description": "What the person sent from the review: the parts they turned off, and each comment with the part's "
                    "current HTML, for you to rework with prep_rework.",
     "inputSchema": {"type": "object", "properties": {"session": SESSION}}},
    {"name": "prep_rework", "title": "Rework a part",
     "description": "Replace one part with its new version: the complete HTML of that one element, keeping its tag, "
                    "classes and inner markup and changing only what the comment asks. Or none=true with a reply when "
                    "nothing should change. el 'note' closes the note for the whole document (none=true).",
     "inputSchema": {"type": "object", "required": ["session", "el"], "properties": {
         "session": SESSION,
         "el": {"type": "string", "description": "The part's id, like e26, or 'note'"},
         "html": {"type": "string", "description": "The element's new HTML"},
         "reply": {"type": "string", "description": "One short line for the person about this change"},
         "none": {"type": "boolean", "description": "Leave the part as it is (needs reply)"}}}},
    {"name": "prep_suggest", "title": "Suggest a change",
     "description": "After the person turned parts off: for each part that stays but leans on what was removed (a total, "
                    "a count, a reference), a suggestion they accept as a comment or dismiss in the next round. "
                    "Never changes a part by itself. Then call prep_review with the session.",
     "inputSchema": {"type": "object", "required": ["session", "suggestions"], "properties": {
         "session": SESSION,
         "suggestions": {"type": "array", "items": {"type": "object", "required": ["id", "text"], "properties": {
             "id": {"type": "string", "description": "The part that leans on what was removed, like e28"},
             "text": {"type": "string", "description": "The change to make, in one or two sentences the person can accept as is"},
             "because": {"type": "array", "items": {"type": "string"}, "description": "The removed parts it leans on"}}}}}}},
    {"name": "prep_assemble", "title": "Write the result",
     "description": "After the person finishes: write the document without the parts that are off and with the "
                    "reworked ones, beside its source HTML, and print the PDF when the input was one.",
     "inputSchema": {"type": "object", "properties": {
         "session": SESSION,
         "out": {"type": "string", "description": "Optional path for the result (.pdf or .html)"}}}},
    {"name": "prep_submit", "title": "Send the review",
     "description": "Used by the review view: records one round (parts off, comments, restores, note).",
     "inputSchema": {"type": "object", "required": ["session", "answer"],
                     "properties": {"session": SESSION, "answer": {"type": "object"}}},
     "_meta": {"ui": {"visibility": ["app"]}}},
    {"name": "prep_draft", "title": "Keep unsent marks",
     "description": "Used by the review view: keeps marks that are not sent yet.",
     "inputSchema": {"type": "object", "required": ["session", "draft"],
                     "properties": {"session": SESSION, "draft": {"type": "object"}}},
     "_meta": {"ui": {"visibility": ["app"]}}},
]


class Server:
    def __init__(self, out=sys.stdout):
        self.out = out
        self.ui = False  # does the client render MCP App views

    # ------------------------------------------------------------ plumbing
    def send(self, msg: dict) -> None:
        self.out.write(json.dumps(msg, ensure_ascii=False) + "\n")
        self.out.flush()

    def handle(self, msg: dict) -> None:
        method, mid = msg.get("method"), msg.get("id")
        if method is None or mid is None:  # a notification, or a response we never asked for
            return
        try:
            fn = {"initialize": self.initialize, "ping": lambda p: {}, "tools/list": self.tools_list,
                  "tools/call": self.tools_call, "resources/list": self.resources_list,
                  "resources/read": self.resources_read, "resources/templates/list": lambda p: {"resourceTemplates": []},
                  "prompts/list": lambda p: {"prompts": []}}.get(method)
            if fn is None:
                return self.send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}})
            self.send({"jsonrpc": "2.0", "id": mid, "result": fn(msg.get("params") or {})})
        except Exception as e:  # never let one request take the server down
            traceback.print_exc(file=sys.stderr)
            self.send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32603, "message": str(e)}})

    def initialize(self, params: dict) -> dict:
        ext = ((params.get("capabilities") or {}).get("extensions") or {}).get(UI_EXT) or {}
        # Only where the review can be shown, the desktop app; never in a terminal, where the prep skill opens windows.
        self.ui = MIME in (ext.get("mimeTypes") or []) and store.surface() != "terminal"
        info = params.get("clientInfo") or {}
        log(f"initialize from {info.get('name')} {info.get('version')} (protocol {params.get('protocolVersion')}); "
            f"views: {'yes' if self.ui else 'no'}; extensions: {sorted(((params.get('capabilities') or {}).get('extensions') or {}))}")
        if not self.ui:
            return {"protocolVersion": params.get("protocolVersion") or "2025-06-18", "capabilities": {"tools": {}},
                    "serverInfo": {"name": "prep", "title": "Prep", "version": VERSION},
                    "instructions": "Prep's MCP tools are for the Claude desktop app only. In a terminal, use the prep skill (/prep)."}
        return {"protocolVersion": params.get("protocolVersion") or "2025-06-18",
                "capabilities": {"tools": {}, "resources": {}},
                "serverInfo": {"name": "prep", "title": "Prep", "version": VERSION},
                "instructions": "Prep reviews designed documents part by part. Call prep_review with a file path; "
                                "after the person sends from the view, call prep_requests, rework with prep_rework, "
                                "show the next round with prep_review, and finish with prep_assemble."}

    def tools_list(self, params: dict) -> dict:
        return {"tools": TOOLS if self.ui else []}

    def resources_list(self, params: dict) -> dict:
        return {"resources": [{"uri": VIEW, "name": "prep review", "mimeType": MIME,
                               "description": "The document in its own design, with every part's id"}]}

    def resources_read(self, params: dict) -> dict:
        if params.get("uri") != VIEW:
            raise PrepError(f"no resource {params.get('uri')}")
        return {"contents": [{"uri": VIEW, "mimeType": MIME, "text": shell(), "_meta": {"ui": {"prefersBorder": False}}}]}

    def tools_call(self, params: dict) -> dict:
        name, args = params.get("name"), params.get("arguments") or {}
        log(f"tools/call {name}")
        fn = getattr(self, "t_" + str(name), None) if str(name).startswith("prep_") else None
        if fn is None:
            return error(f"unknown tool {name}")
        try:
            return fn(args)
        except PrepError as e:
            return error(str(e))

    # ------------------------------------------------------------ tools
    def t_prep_review(self, a: dict) -> dict:
        if a.get("session"):
            sess = load(a["session"])
            if sess["page"]["requests"]:
                return error("comments from the last round are still waiting for a rework; call prep_requests")
        elif a.get("file"):
            src = Path(a["file"]).expanduser().resolve()
            if not src.exists():
                return error(f"no file at {src}")
            html_file = page.html_source(src)
            if html_file is not None:
                sess = store.load_session(page.create_session(src, html_file.resolve(), a.get("title"))["session"])
            else:  # an email, Markdown, Word or a PDF without its HTML: shown as a clean page
                res = extract.extract(src)
                if res.get("needs"):
                    return error("no text could be read from this PDF here; use the prep skill in Claude Code")
                sess = textpage.create_session(res["text"], res["format"], res["kind"], a.get("title") or src.stem,
                                               str(src), res["method"])
                if a.get("sections"):
                    text = store.load_source(sess["id"])
                    textpage.set_segments(sess, text, textpage.cut(text, a["sections"], markdown=res["format"] == "markdown"))
                    store.save_session(sess)
        else:
            return error("give file (to start) or session (for the next round)")
        if sess.get("state") == "new":
            sess["state"] = "asking"
            store.save_session(sess)
        src = page.load(sess["id"])
        data = page.question(sess, src)
        data.update(token="", after_answer="message", expires_at=0)
        shown = page.inline_images(src, Path(sess["html_file"]).parent) if sess.get("html_file") else src  # the view loads no files
        html, _ = page.render(shown, data, script=False)
        p = sess["page"]
        lines = [f"Showing “{sess['title']}” for review: round {p['round']}, {len(data['elements'])} parts "
                 f"[prep session {sess['id']}]."]
        if not self.ui:
            lines.append("This client can't show the review view; use the prep skill in Claude Code instead.")
        else:
            lines.append("The person marks it in the view and sends from there; their message names the session. "
                         "Then call prep_requests. Don't describe the page in the chat; they are looking at it.")
        lines.append("Parts: " + "; ".join(f"{e['id']} {e['kind']}" + (f" “{page.preview(e['text'], 40)}”" if e["text"] else "")
                                           for e in page.outline(sess, src) if e["depth"] <= 1))
        return {"content": [{"type": "text", "text": "\n".join(lines)}],
                "structuredContent": {"html": html.decode("utf-8"), "data": data}}

    def t_prep_requests(self, a: dict) -> dict:
        sess = load(a.get("session"))
        p, sid = sess["page"], sess["id"]
        src = page.load(sid)
        comments = page.asks(p["requests"], src)
        note_req = next((r for r in p["requests"] if r["id"] == page.NOTE), None)
        note = note_req and note_req["text"]
        res = {"session": sid, "round": p["round"], "off": p["off"], "comments": comments}
        if note_req and note_req.get("files"):
            res["note_files"] = note_req["files"]
        removed = page.just_removed(sess)
        if removed:
            res["removed"] = removed
        if note:
            res["note"] = note
            res["outline"] = page.outline(sess, src)
        if comments or note:
            nxt = ("For each part in comments, call prep_rework once with its new HTML that answers all its asks (each "
                   "about its quoted words, or the whole part when the quote is empty; keep its tag, classes and markup; "
                   "change only what is asked), or none=true with a reply. An ask with `with` is one comment on several "
                   "parts: rework them together, and merge or reorder them by reworking the element around them without "
                   "the ids of the parts it merges or moves. Close a note with el='note', none=true. "
                   + ("Parts were also turned off (removed): if a part that stays leans on them (a total, a count, a "
                      "reference), call prep_suggest for it instead of changing it. " if removed else "")
                   + "Then call prep_review with the session to show the next round.")
        elif sess.get("state") == "abandoned":
            nxt = "The person left without changes: nothing to rework or write. Say so in one line."
        elif sess.get("state") == "marked" and removed:
            nxt = ("The person finished, and turned parts off (removed). Before writing, check whether a part that stays "
                   "leans on them: a total, a count, a reference. If one does, call prep_suggest, then prep_review with the "
                   "session; if none does, call prep_assemble.")
        elif sess.get("state") == "marked":
            nxt = "Nothing to rework: the person finished. Call prep_assemble."
        else:
            nxt = "No review has been sent yet."
        res["next"] = nxt
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=1)}], "structuredContent": res}

    def t_prep_rework(self, a: dict) -> dict:
        sess = load(a.get("session"))
        new = None if a.get("none") else a.get("html")
        if new is None and not a.get("none"):
            return error("give html, or none=true with a reply")
        res = page.rework(sess, a["el"], new, a.get("reply"))
        store.save_session(sess)
        res["next"] = ("All comments are answered: call prep_review with the session to show the next round."
                       if not res["left"] else f"Still waiting: {', '.join(res['left'])}.")
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "structuredContent": res}

    def t_prep_suggest(self, a: dict) -> dict:
        sess = load(a.get("session"))
        res = page.suggest(sess, a.get("suggestions"))
        store.save_session(sess)
        res["next"] = "Call prep_review with the session: the next round shows the suggestions."
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False)}], "structuredContent": res}

    def t_prep_assemble(self, a: dict) -> dict:
        sess = load(a.get("session"))
        res = page.assemble_session(sess, out=a.get("out"))
        store.save_session(sess)
        return {"content": [{"type": "text", "text": json.dumps(res, ensure_ascii=False, indent=1)}], "structuredContent": res}

    def t_prep_submit(self, a: dict) -> dict:
        sess = load(a.get("session"))
        if not isinstance(a.get("answer"), dict):
            return error("answer must be an object")
        res = page.apply_answer(sess, a["answer"])
        store.save_session(sess)
        what = {"finish": "finished", "abandon": "left without changes"}.get(res["action"]) or f"{len(res['comments'])} part(s) to rework"
        return {"content": [{"type": "text", "text": f"Round {res['round']} recorded: {what}, {len(res['off'])} part(s) off."}],
                "structuredContent": {k: res[k] for k in ("action", "round", "off")}}

    def t_prep_draft(self, a: dict) -> dict:
        sess = load(a.get("session"))
        if isinstance(a.get("draft"), dict):
            page.save_draft(sess["id"], sess["page"]["round"], a["draft"])
        return {"content": [{"type": "text", "text": "kept"}]}


def log(text: str) -> None:
    """Claude Desktop keeps a server's stderr in ~/Library/Logs/Claude/mcp-server-<name>.log."""
    print(f"prep: {text}", file=sys.stderr, flush=True)


def load(sid) -> dict:
    sess = store.load_session(store.resolve_session(sid))
    if sess.get("mode") == "bundle":
        raise PrepError("a prep of several documents opens in the terminal (/prep) for now; review its documents one by one here")
    if sess.get("mode") != "page":
        raise PrepError("this session was not started as a page review")
    return sess


def error(text: str) -> dict:
    return {"content": [{"type": "text", "text": f"error: {text}"}], "isError": True}


def shell() -> str:
    """The view: a small shell that mounts the document from the tool result and runs page.js."""
    js = lambda name: (UI / name).read_text(encoding="utf-8").replace("</script", "<\\/script")  # noqa: E731
    return (UI / "app.html").read_text(encoding="utf-8").replace("__PREP_BRIDGE__", js("app-bridge.js")).replace("__PREP_PAGE__", js("page.js"))


def main() -> int:
    store.ensure_home()
    server = Server()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            server.send({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        for m in msg if isinstance(msg, list) else [msg]:
            if isinstance(m, dict):
                server.handle(m)
    return 0


if __name__ == "__main__":
    sys.exit(main())
