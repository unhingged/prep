"""One question, one window.

`prep.py ask` starts a throwaway HTTP server on 127.0.0.1, opens the
question page in a new window, takes exactly one answer, writes it to the
session and stops. It blocks meanwhile, so Claude continues the moment the
user clicks. Closing the window unanswered returns 'dismissed'; no answer
within the timeout returns 'timeout'.
"""

from __future__ import annotations

import contextlib
import os
import hmac
import json
import secrets
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlsplit

from . import browser, bundle, host, page, pdf_layout, segments, store, sync
from .store import PrepError

try:
    import fcntl
except ImportError:  # Windows: one ask at a time is then up to the caller
    fcntl = None

PAGE = Path(__file__).resolve().parents[2] / "ui" / "question.html"
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'")
REOPEN_GRACE = 1.5  # a reload fires pagehide too; wait this long for the new GET

NEXT = {
    "modify": "rewrite as asked (references/modify.md), then `prep.py propose --session S --seg ID` with the new text on stdin",
    "split": "cut this segment into pieces (references/segmenting.md), then `prep.py split --session S --seg ID` with the plan on stdin",
    "needs-proposal": "this segment is waiting for your rewrite: `prep.py propose --session S --seg ID`",
    "needs-split": "this segment is waiting for your split plan: `prep.py split --session S --seg ID`",
    "dismissed": "the window was closed unanswered; ask the user: reopen, continue in chat, or pause",
    "timeout": "no answer in time; ask the user: reopen, continue in chat, or pause",
    "no-browser": "no window could be opened; continue with the chat fallback (references/chat.md)",
    "rework": "rework each part in comments once, answering all its asks (references/page.md): `prep.py rework --session S "
              "--el ID` with its new HTML on stdin (or `--batch`), or `--none --reply …` to leave it; then `prep.py ask "
              "--session S` shows the next round",
    "finish": "nothing left to rework; run `prep.py assemble --session S`",
    "abandon": "the user left without changes: say so in one line and stop; nothing is assembled. It stays listed "
               "as stopped: `/prep resume` can reopen it, `/prep forget` deletes it",
    "sync": "a document asks for a sync with its copy elsewhere (connect it, Sync now, a new round, autosync): for each one in docs, "
            "`prep.py sync --session <its session>`, do what it says with your connections (references/sync.md), record it with "
            "`prep.py synced`, then `prep.py ask --session S` again. Say nothing in the chat unless something failed",
    "deliver": "then take the written result where deliver says, place by place, and do its next steps (references/deliver.md); "
               "say in one line what went where, with links",
    "deleted": "the user discarded this document and deleted it: its own files are in the Trash (trashed) and prep's "
               "review of it is gone. Say so in one line, naming the files, and stop; don't write or recreate them",
    "needs-rework": "these comments are waiting for your rework (references/page.md): `prep.py rework --session S --el ID`",
    "docs": "each document in docs was sent on its own: act on each by its action, on that document's own session. "
            "rework: `prep.py rework --session <its session> --el ID` (references/page.md). finish: if it has removed, "
            "check what leans on it first ('What a removal breaks', `prep.py suggest --session <its session>`); "
            "otherwise write it now with `prep.py assemble --session <its session>`. abandon: nothing to do (with deleted, "
            "the user also deleted it: its files are in the Trash, trashed, and its review is gone; say so in one line). A finish "
            "with deliver: after writing it, take it where deliver says (references/deliver.md). Then "
            "`prep.py ask --session S` again: it waits for the next document the user sends (open lists those still "
            "in review) and returns done when none is left",
    "done-docs": "every document of this prep is finished or left. If to_write lists any, write each with "
                 "`prep.py assemble --session <its session>`; then say in one line what was written",
    "check": "Parts were turned off (see removed): first check whether a part that stays leans on them, like a total, a "
             "count or a reference (references/page.md, 'What a removal breaks'). Don't change those yourself: "
             "`prep.py suggest --session S` with a suggestion for each, before the next `ask`.",
    "finish-check": "parts were turned off (see removed). Before assembling, check whether a part that stays leans on them, "
                    "like a total, a count or a reference (references/page.md, 'What a removal breaks'). If one does, "
                    "`prep.py suggest --session S` with a suggestion for each, then `prep.py ask --session S` again; "
                    "if none does, run `prep.py assemble --session S`",
    "needs-rework-docs": "comments are waiting for your rework, per document: `prep.py rework --session <its session> --el ID`",
}
PAGE_NO_BROWSER = ("no window could be opened, and page mode needs one; start again with "
                   "`prep.py new --file F --segments` to go through it section by section in chat")


@contextlib.contextmanager
def _ask_lock(sid: str):
    if fcntl is None:
        yield
        return
    path = store.session_dir(sid) / "ask.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise PrepError("an `ask` is already waiting for this prep's answer (perhaps in the background): don't ask "
                            "again; it returns when the user sends, closes the window or the time runs out") from None
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


class _Question:
    """What the handler threads share with the waiting main thread."""

    def __init__(self, token: str, apply: Callable[[dict], dict], csp: str = CSP):
        self.token, self.apply, self.csp = token, apply, csp
        self.page = b""
        self.hosts: set = set()
        self.lock = threading.Lock()
        self.answered = threading.Event()
        self.result: Optional[dict] = None
        self.closed_at: Optional[float] = None
        self.finished = False
        self.images: dict = {}  # served path -> file
        self.pages: dict = {}  # more pages than "/": path -> (body, csp), or a function returning that
        self.draft: Optional[Callable[[dict, dict], None]] = None  # page mode keeps unsent marks in the session


def _handler(q: _Question):
    class Handler(BaseHTTPRequestHandler):
        server_version = "prep"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes = b"", ctype: str = "application/json; charset=utf-8", csp: str = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if ctype.startswith("text/html"):
                self.send_header("Content-Security-Policy", csp or q.csp)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj: dict) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _host_ok(self) -> bool:
            # a fixed Host keeps DNS-rebinding pages from reaching the server
            return self.headers.get("Host", "") in q.hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403)
            url = urlsplit(self.path)
            if url.path == "/favicon.ico":
                return self._send(204)
            if not hmac.compare_digest(parse_qs(url.query).get("t", [""])[0], q.token):
                return self._send(403, b"This link is not valid.", "text/plain; charset=utf-8")
            if url.path in q.images:
                try:
                    return self._send(200, q.images[url.path].read_bytes(), "image/png")
                except OSError:
                    return self._send(404)
            if url.path in q.pages:
                entry = q.pages[url.path]
                try:
                    body, csp = entry() if callable(entry) else entry
                except PrepError as e:
                    return self._send(500, str(e).encode("utf-8"), "text/plain; charset=utf-8")
                if url.path == "/":
                    q.closed_at = None
                return self._send(200, body, "text/html; charset=utf-8", csp)
            if url.path != "/":
                return self._send(404)
            q.closed_at = None
            self._send(200, q.page, "text/html; charset=utf-8")

        def do_POST(self):
            if not self._host_ok():
                return self._send(403)
            length = int(self.headers.get("Content-Length") or 0)
            if length > 1_000_000:
                return self._send(413)
            body = self.rfile.read(length)
            url = urlsplit(self.path)
            path = url.path
            if path == "/closed":  # sendBeacon can't set headers; the token is the body
                if not hmac.compare_digest(body.decode("utf-8", "ignore").strip(), q.token):
                    return self._send(403)
                q.closed_at = time.monotonic()
                return self._send(204)
            if path not in ("/answer", "/draft"):
                return self._send(404)
            if not hmac.compare_digest(self.headers.get("X-Prep-Token", ""), q.token):
                return self._send(403)
            if path == "/draft":
                if q.draft is None:
                    return self._send(404)
                try:
                    obj = json.loads(body or b"{}")
                    with q.lock:
                        if not q.finished and q.result is None and isinstance(obj, dict):
                            q.draft(obj, parse_qs(url.query))
                except (ValueError, PrepError):
                    return self._send(400)
                return self._send(204)
            with q.lock:
                if q.finished or q.result is not None:
                    return self._json(409, {"error": "This question is closed. Continue in the agent."})
                try:
                    ans = json.loads(body or b"{}")
                    if not isinstance(ans, dict):
                        raise ValueError
                except ValueError:
                    return self._json(400, {"error": "The answer was not readable."})
                try:
                    res = q.apply(ans)
                except PrepError as e:
                    return self._json(400, {"error": str(e)})
                q.result = res
            self._json(200, {"ok": True})
            q.answered.set()

    return Handler


def _page(data: dict, template: Path = PAGE) -> bytes:
    raw = json.dumps(data, ensure_ascii=False)
    # safe inside <script type="application/json">
    raw = raw.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return template.read_text(encoding="utf-8").replace("__PREP_DATA__", raw).encode("utf-8")


def _images(sess: dict, seg_id: str, token: str, q: _Question) -> dict:
    """Snapshots of the segment as it looks in the PDF, and the figures its
    Markdown shows; each served at its own path behind the token."""
    d = store.session_dir(sess["id"])
    out = {"snaps": [], "figures": {}}
    figures = d / "figures"
    if figures.exists():
        for f in figures.glob("*.png"):
            path = f"/fig/{f.name}"
            q.images[path] = f
            out["figures"][f.name] = f"{path}?t={token}"
    layout = store.read_json(d / "layout.json")
    pdf = Path(sess["source_file"]) if sess.get("source_file") else None
    if sess.get("kind") != "pdf" or not layout or pdf is None or not pdf.exists():
        return out
    start, end = segments.locate(sess, seg_id)
    regions = pdf_layout.regions(layout, start, end)
    jobs, files = [], []
    for r in regions:
        name = "p{page}-{x:.0f}-{y:.0f}-{w:.0f}-{h:.0f}.png".format(**r)
        f = d / "snaps" / name
        files.append((f, r["page"]))
        if not f.exists():
            jobs.append(dict(r, scale=2, out=str(f)))
    if jobs:
        (d / "snaps").mkdir(parents=True, exist_ok=True)
        pdf_layout.render(pdf, jobs)
    for n, (f, page) in enumerate(files):
        if f.exists():
            path = f"/snap/{n}.png"
            q.images[path] = f
            out["snaps"].append({"url": f"{path}?t={token}", "page": page + 1})
    return out


def _waiting(seg: dict, text: str, kind: str) -> dict:
    out = {"status": kind, "seg": seg["id"], "title": seg["title"], "next": NEXT[kind]}
    if kind == "needs-proposal":
        out["request"] = seg["request"]
    else:
        out["text"] = text
    return out


def _serve(q: _Question, cfg: dict, timeout: Optional[float], opener, **open_kw) -> tuple:
    """Serves q's page in a new window until it is answered, closed or timed out."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(q))
    server.daemon_threads = True
    port = server.server_address[1]
    q.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    url = f"http://127.0.0.1:{port}/?t={q.token}"
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
    try:
        opened = opener(url, cfg["browser"], **open_kw)
        status = _wait(q, timeout) if opened.get("ok") else "no-browser"
    finally:
        with q.lock:
            q.finished = True
        server.shutdown()
        server.server_close()
    return status, opened


def ask(sid: str, seg_id: Optional[str] = None, timeout=None,
        opener: Callable[..., dict] = browser.open_window) -> dict:
    """Waits for the answer: with no limit (None) as long as the window is open, else that many seconds."""
    cfg = store.load_config()
    timeout = store.wait_limit(cfg["timeout"] if timeout is None else timeout)
    with _ask_lock(sid):
        sess = store.load_session(sid)
        if sess.get("mode") == "page":
            return _ask_page(sess, cfg, timeout, opener)
        if bundle.is_bundle(sess):
            return _ask_page(sess, cfg, timeout, opener)
        source = store.load_source(sid)
        if not sess["segments"]:
            raise PrepError("this session has no segments yet; run `prep.py segment` first")
        if seg_id:
            seg, text, path = segments.find(sess, source, seg_id)
            kind = {"pending": "ask", "proposed": "review", "modify-requested": "needs-proposal",
                    "split-requested": "needs-split"}.get(seg["status"])
            if kind is None:
                raise PrepError(f"segment {seg_id} is already decided ({seg['status']}); "
                                f"`prep.py decide --seg {seg_id} --action reset` reopens it")
        else:
            target = segments.next_target(sess, source)
            if target is None:
                return {"status": "done", "tally": segments.tally(sess, source),
                        "next": "everything is decided; run `prep.py assemble --session S`"}
            seg, text, path, kind = target
        if kind in ("needs-proposal", "needs-split"):
            return _waiting(seg, text, kind)

        if sess.get("state") != "asking":
            sess["state"] = "asking"
            store.save_session(sess)

        def apply(ans: dict) -> dict:
            fresh = store.load_session(sid)
            res = segments.apply_answer(fresh, store.load_source(sid), seg["id"], ans)
            store.save_session(fresh)
            return res

        q = _Question(secrets.token_urlsafe(24), apply)
        data = segments.question(sess, source, seg, text, path, kind)
        data.update(token=q.token, after_answer=cfg["after_answer"], expires_at=int((time.time() + timeout) * 1000) if timeout else 0,
                    format=sess.get("format", "text"), **_images(sess, seg["id"], q.token, q))
        q.page = _page(data)
        status, opened = _serve(q, cfg, timeout, opener)

    out = {"status": status, "seg": seg["id"], "title": seg["title"], "mode": kind,
           "browser": opened.get("method")}
    if status == "answered":
        out.update(q.result)
        sess = store.load_session(sid)
        t = segments.tally(sess, source)
        out["progress"] = f"{t['top_done']}/{t['top_total']} top-level segments decided"
        out["next"] = NEXT.get(q.result["action"], "run `prep.py ask --session S` for the next question")
    else:
        out["next"] = NEXT[status]
    return out


def _ask_page(sess: dict, cfg: dict, timeout: Optional[float], opener) -> dict:
    """A page review (or a prep of several documents) in the shared prep window: its documents join whatever is
    already open there, from any session. Each document is sent on its own; this returns as soon as one of its own
    is, handing over every answer its documents have waiting (also ones sent while no `ask` was waiting)."""
    sid, several = sess["id"], bundle.is_bundle(sess)
    got, used = _answers(sess), None
    if not got:
        if several:
            waiting = bundle.pending(sess)
            if waiting:
                return {"status": "needs-rework", "mode": "bundle", "round": bundle.round_of(sess), "docs": waiting,
                        "next": NEXT["needs-rework-docs"]}
            if not bundle.open_docs(sess):  # every document is finished or left
                kids = bundle.children(sess)
                to_write = [c["id"] for c in kids if c.get("state") == "marked"]
                if not to_write:
                    sess["state"] = "abandoned" if all(c.get("state") == "abandoned" for c in kids) else "done"
                    store.save_session(sess)
                return {"status": "done", "mode": "bundle", "round": bundle.round_of(sess), "to_write": to_write,
                        "next": NEXT["done-docs"]}
        else:
            waiting = page.pending(sess)
            if waiting:
                src = page.load(sid)
                return {"status": "needs-rework", "round": sess["page"]["round"], "next": NEXT["needs-rework"],
                        "requests": [dict(r, html=page.outer(src, r["id"])) if r["id"] != page.NOTE else r for r in waiting]}
        if sess.get("state") in ("new", None):
            sess["state"] = "asking"
            store.save_session(sess)
        if opener is browser.open_window and not os.environ.get("PREP_NO_BROWSER"):
            r = host.remote_ask(sid, timeout)   # the window host in the background, shared by every session
        else:
            r = host.local(opener, cfg).ask(sid, timeout, cwd=os.getcwd())
        used = r.get("browser")
        got = _answers(store.load_session(sid)) if r["status"] in ("answered", "sync") else []
        if r["status"] == "sync" and not got:  # an answer waiting goes first; the sync, then
            docs = []
            for k in r.get("sync") or []:
                data, c = sync.load(k), store.load_session(k)
                docs.append({"session": k, "title": c["title"], "why": data.get("due"),
                             "place": (data.get("link") or data.get("request") or {}).get("place")})
            return {"status": "sync", "mode": "bundle" if several else "page", "browser": used, "docs": docs, "next": NEXT["sync"]}
        if not got:
            status = "dismissed" if r["status"] == "answered" else r["status"]
            fresh = store.load_session(sid)
            return {"status": status, "mode": "bundle" if several else "page", "browser": used,
                    "round": bundle.round_of(fresh) if several else fresh["page"]["round"],
                    "next": PAGE_NO_BROWSER if status == "no-browser" else NEXT[status]}
    fresh = store.load_session(sid)
    if not several:
        res = got[0][1]
        out = {"status": "answered", "mode": "page", "round": fresh["page"]["round"], "browser": used, **res}
        check = bool(res.get("removed"))
        out["next"] = NEXT["finish-check"] if res["action"] == "finish" and check else NEXT[res["action"]]
        if res["action"] == "rework" and check:
            out["next"] += ". " + NEXT["check"]
        if res.get("deliver"):
            out["next"] += ". " + NEXT["deliver"]
        if res.get("deleted"):  # read now: prep forgets the review, as the person asked
            out["next"] = NEXT["deleted"]
            _forget([sid])
        return out
    docs = [bundle.entry(fresh, k, res) for k, res in got]
    gone = [k for k, res in got if res.get("deleted")]
    if gone:
        _forget(gone)
        fresh["docs"] = [k for k in fresh["docs"] if k not in gone]
        if not fresh["docs"]:  # nothing left in the prep: it goes too
            _forget([sid])
            return {"status": "answered", "mode": "bundle", "browser": used, "action": "abandon", "docs": docs, "open": [],
                    "next": NEXT["deleted"]}
    acts = {d["action"] for d in docs}
    action = "rework" if "rework" in acts else "finish" if "finish" in acts else "abandon"
    reviewing = [store.load_session(k) for k in bundle.open_docs(fresh)]
    fresh["state"] = "rework" if action == "rework" else "reviewing"
    store.save_session(fresh)
    return {"status": "answered", "mode": "bundle", "round": bundle.round_of(fresh), "browser": used, "action": action,
            "docs": docs, "open": [c["title"] for c in reviewing if c.get("state") != "rework"], "next": NEXT["docs"]}


def _forget(sids) -> None:
    """Deletes these sessions' data: a review the person deleted from the window, once its answer has been read."""
    for k in sids:
        shutil.rmtree(store.session_dir(k), ignore_errors=True)


def _answers(sess: dict) -> list:
    """Answers its documents have waiting: [(document session, answer)], in the prep's order."""
    kids = bundle.children(sess) if bundle.is_bundle(sess) else [sess]
    out = []
    for c in kids:
        res = page.take_answer(c)
        if res is not None:
            out.append((c["id"], res))
    return out


def _wait(q: _Question, timeout: Optional[float]) -> str:
    deadline = time.monotonic() + timeout if timeout else float("inf")
    while True:
        if q.answered.wait(0.1):
            return "answered"
        if q.closed_at is not None and time.monotonic() - q.closed_at > REOPEN_GRACE:
            with q.lock:
                if q.result is None:
                    q.finished = True
                    return "dismissed"
        if time.monotonic() > deadline:
            with q.lock:
                if q.result is None:
                    q.finished = True
                    return "timeout"
