"""The prep window, shared: one window for every page review, whichever Claude session asks.

The first `prep.py ask` of a page review starts this host in the background (`prep.py host`), and the host
opens the window. Every later ask, from this session or another one, adds its documents to the same window
and waits there for its own answer. Send in the window sends every document that is ready, and each session
gets only its own documents; Leave without changes stops the document it was pressed in (with its prep).
The window stays open between rounds: a document whose session is reworking it says so, and reloads when its
next round is asked; a finished one leaves the strip. The host goes away when the window is closed and no
session is waiting.
"""

from __future__ import annotations

import fcntl
import hmac
import http.client
import json
import os
import secrets
import select
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import browser, bundle, page, places, store, sync, trash
from .store import PrepError

UI = Path(__file__).resolve().parents[2] / "ui"
ALIVE = 3.0          # a window that asked for its state within this many seconds is open
REOPEN_GRACE = 2.0   # a reload fires pagehide too; wait this long before calling the window closed
AUTO_LOOK = 5  # seconds between checks of whether a synced document's autosync is due
IDLE_EXIT = 120.0    # no window and nobody waiting for this long: the host goes away
PROTOCOL = 3         # what `ask` and the host say to each other; a host speaking another one is left to finish alone
THUMB_CSP = "default-src 'none'; style-src 'self' 'unsafe-inline' https:; img-src 'self' data: https:; font-src 'self' data: https:"
ASSET_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; sandbox"
# what a document may bring along from its own folder
ASSETS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp",
          ".avif": "image/avif", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".css": "text/css; charset=utf-8",
          ".woff": "font/woff", ".woff2": "font/woff2", ".ttf": "font/ttf", ".otf": "font/otf"}


def _same(given: str, token: str) -> bool:
    return hmac.compare_digest(given.encode("utf-8", "surrogateescape"), token.encode("utf-8"))


def preferred_port() -> int:
    """One port per user for the background host, so the window keeps its address across restarts, and with it what
    the browser remembers for it: the permission to notify, and which way the strip was left."""
    return 47100 + (os.getuid() % 800 if hasattr(os, "getuid") else 0)


def host_file() -> Path:
    return store.home() / "host.json"


def project_of(file: str, cwd: str = "") -> dict:
    """Which project a document belongs to, for the strip's groups: the git repository its file is in, else its folder;
    for pasted text, the folder Claude asked from. Never the home folder itself, even when it is a repository."""
    start = Path(file).expanduser().parent if file else Path(cwd) if cwd else None
    if start is None:
        return {"project": "Pasted text", "project_path": ""}
    home = Path.home()
    root = start
    for a in (start, *start.parents):
        if a == home or a in home.parents:
            break
        if (a / ".git").exists():
            root = a
            break
    p = str(root)
    shown = "~" + p[len(str(home)):] if p == str(home) or p.startswith(str(home) + os.sep) else p
    return {"project": root.name or p, "project_path": shown}


class Waiter:
    """A session waiting in `ask`: a page review, or a prep of several documents waiting for any one of them."""

    def __init__(self, sid: str, keys: List[str], timeout: Optional[float]):
        self.sid, self.keys = sid, keys
        self.deadline = time.monotonic() + timeout if timeout else float("inf")  # no limit: as long as the window is open
        self.event = threading.Event()
        self.reason = "answered"  # or "sync": one of its documents is due a sync (connect, Sync now, autosync)


class Host:
    def __init__(self, opener: Callable[..., dict] = browser.open_window, choice: str = "auto", after_answer: str = "close",
                 port: int = 0):
        self.opener, self.choice, self.after_answer = opener, choice, after_answer
        self.token, self.secret = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        self.lock = threading.RLock()
        self.docs: Dict[str, dict] = {}        # document session id -> what the strip shows, in order
        self.waiters: Dict[str, Waiter] = {}   # session -> its `ask`, until one of its documents is sent or left
        self.version = 0
        self.last_poll = 0.0
        self.closed_at: Optional[float] = None
        self.method: Optional[str] = None
        self.touched = time.monotonic()
        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", port), _handler(self))
        except OSError:  # that port is taken: any free one will do
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?t={self.token}"

    def start(self) -> "Host":
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()
        return self

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    # ------------------------------------------------------------ the window
    def window_open(self) -> bool:
        recent = time.monotonic() - self.last_poll < ALIVE
        closed = self.closed_at is not None and time.monotonic() - self.closed_at > REOPEN_GRACE and self.closed_at >= self.last_poll
        return recent and not closed

    def _changed(self) -> None:
        self.version += 1
        self.touched = time.monotonic()

    @staticmethod
    def _sig(key: str) -> list:
        """When the document or its session last changed; drafts are kept apart, so marks in progress don't count."""
        return [f.stat().st_mtime_ns if f.exists() else 0 for f in (store.session_path(key), page.path(key))]

    def _register(self, key: str, owner: str, n: int, of: int, prep: str, cwd: str = "") -> None:
        old, sig = self.docs.get(key), self._sig(key)
        if old and old["status"] == "ready" and old["sig"] == sig:  # still in review and unchanged: leave its page alone
            old.update(owner=owner, away=False, syncing=False)
            return
        s = store.load_session(key)
        t = page.tally(s)
        entry = {"key": key, "owner": owner, "n": n, "of": of, "prep": prep, "title": s["title"], "what": bundle.what(s),
                 "parts": len(page.elements(page.load(key))), "off": t["off"], "changed": t["changed"], "round": t["round"],
                 "suggest": len(s["page"].get("suggestions") or []), "file": s.get("html_file") or s.get("source_file") or "",
                 "rev": (old or {}).get("rev", 0) + 1, "sig": sig, "status": "ready", "away": False, "draft": page.draft_counts(s),
                 "kind": page.kind_of(s),
                 **project_of(s.get("source_file") or s.get("html_file") or "", cwd)}
        # the same file again, from a new prep, while its old card waits on Claude: it takes that card's place
        stale = None if old or not entry["file"] else next(
            (k for k, d in self.docs.items() if d.get("file") == entry["file"] and d["owner"] != owner and (d["status"] != "ready" or d.get("away"))), None)
        if stale:
            self.docs = {(key if k == stale else k): (entry if k == stale else d) for k, d in self.docs.items()}
        else:
            self.docs[key] = entry

    # ------------------------------------------------------------ a session asks
    def ask(self, sid: str, timeout: Optional[float], alive: Optional[Callable[[], bool]] = None, cwd: str = "") -> dict:
        """Puts the session's documents in the window (opening it if needed) and waits until one of them is sent or
        left, the window is closed, the time runs out (with a limit), or the asking process goes away (`alive`).
        The answers themselves wait in the documents' sessions, for `ask` to hand over."""
        sess = store.load_session(sid)
        several = bundle.is_bundle(sess)
        order = list(sess["docs"]) if several else [sid]
        keys = bundle.open_docs(sess) if several else [sid]
        w = Waiter(sid, keys, timeout)
        with self.lock:
            if any(store.load_session(k)["page"].get("undelivered") for k in order):  # sent before this ask came
                return {"status": "answered", "browser": self.method}
            self.waiters[sid] = w
            for key in keys:
                self._register(key, sid, order.index(key) + 1, len(order), sess["title"] if several else "", cwd)
            self._changed()
            need = not self.window_open()
            due = [k for k in keys if sync.pending(k)]  # asked for while the session was away: do it first
        if due:
            w.reason = "sync"
            return self._end(w, "sync")
        if need:
            opened = self.opener(self.url, self.choice, size=browser.PAGE_SIZE)
            self.method = opened.get("method")
            if not opened.get("ok"):
                return self._end(w, "no-browser")
            self.last_poll = time.monotonic()  # give the new window time to load before calling it closed
            self.closed_at = None
        looked = time.monotonic()
        while True:
            if w.event.wait(0.2):
                return self._end(w, w.reason)
            if time.monotonic() - looked > AUTO_LOOK:  # autosync: a look for new comments every few minutes, while the window is open
                looked = time.monotonic()
                with self.lock:
                    ready = [k for k in w.keys if self.docs.get(k, {}).get("status") == "ready"] if self.window_open() else []
                for k in ready:
                    if sync.auto_due(k) and sync.want(k, "auto"):
                        w.reason = "sync"
                if w.reason == "sync":
                    return self._end(w, "sync")
            with self.lock:
                gone = self.closed_at is not None and time.monotonic() - self.closed_at > REOPEN_GRACE and self.closed_at >= self.last_poll
            if gone:
                return self._end(w, "dismissed")
            if time.monotonic() > w.deadline:
                return self._end(w, "timeout")
            if alive is not None and not alive():  # `prep.py ask` was stopped
                return self._end(w, "gone")

    def _end(self, w: Waiter, status: str) -> dict:
        due = [k for k in w.keys if sync.pending(k)] if status == "sync" else []
        with self.lock:
            if self.waiters.get(w.sid) is w:
                self.waiters.pop(w.sid)
                for d in self.docs.values():  # still open for review; what's sent now waits for the session's next ask
                    if d["owner"] == w.sid:
                        d["away"] = True
                        d["syncing"] = d["key"] in due  # away, but busy with its sync: the window says so
                self._changed()
            if w.event.is_set() and w.reason != "sync":
                status = "answered"
        res = {"status": status, "browser": self.method}
        if status == "sync":
            res["sync"] = due
        return res

    # ------------------------------------------------------------ the window answers, one document at a time
    def send(self, key: str, ans: Optional[dict]) -> dict:
        """Send, pressed in one document: its answer goes to its session, and only that document leaves review.
        From its card in the strip, without its page open, the answer is what its draft keeps (`ans` None)."""
        with self.lock:
            entry = self.docs.get(key)
            if not entry or entry["status"] != "ready":
                raise PrepError("this document isn't open for review: Claude is still working on it")
            sess = store.load_session(key)
            a = dict(page.draft_answer(sess) if ans is None else ans, action="page")
            if a.get("off") is None:
                a["off"] = sess["page"]["off"]
            self._settle(entry, sess, page.apply_answer(sess, a))
            return {"ok": True, "sent": [entry["title"]], "away": entry.get("away", False)}

    def finish(self, key: str, ans: Optional[dict], extra: Optional[dict] = None) -> dict:
        """Finish now, from the strip: the document as it is, with the parts that are off left out and no comment sent;
        its session writes the result, and takes it where `extra` says (then, next)."""
        with self.lock:
            sess = store.load_session(key) if key in self.docs else None
            base = (page.draft_answer(sess) if ans is None else ans) if sess else {}
            return self.send(key, dict(base, **(extra or {}), comments=[], note="", note_files=[], finish=True))

    def sync_action(self, key: str, obj: dict) -> dict:
        """Connect, Sync now, settings, disconnect, or what the person did with a comment from there. A connection or a
        Sync now wakes the document's session, which does the trip; the rest is prep's own."""
        self._shown(key)
        act = obj.get("action")
        wake = False
        if act == "connect":
            sync.connect(key, str(obj.get("place") or ""), str(obj.get("mode") or "new"), str(obj.get("url") or ""), obj.get("auto") is not False)
            wake = True
        elif act == "now":
            wake = sync.want(key, "now")
        elif act == "disconnect":
            sync.disconnect(key)
        elif act == "settings":
            sync.settings(key, **{k: obj.get(k) for k in ("auto", "replies", "final")})
        elif act == "comment":
            sync.act(key, str(obj.get("id") or ""), str(obj.get("what") or ""), str(obj.get("text") or ""))
        else:
            raise PrepError("unknown sync action")
        away = False
        if wake:
            with self.lock:
                owner = self.docs.get(key, {}).get("owner")
                w = self.waiters.get(owner)
                if w is not None and key in w.keys:
                    w.reason = "sync"
                    w.event.set()
                else:
                    away = True  # it happens when its session asks again
        return {"ok": True, "sync": sync.summary(key), "away": away}

    def files(self, key: str) -> dict:
        """What a discard that deletes the document would remove: its own files, and prep's review of it."""
        s = self._shown(key)
        return {"files": page.own_files(s), "round": s["page"]["round"], **page.draft_counts(s), "trash": trash.available()}

    def discard(self, key: str, delete: bool) -> dict:
        """Discard, from the strip: the document leaves review, as with Leave without changes. With `delete`, its own
        files go to the Trash too, and prep forgets its review once its session has read this."""
        with self.lock:
            entry = self.docs.get(key)
            if not entry or entry["status"] != "ready":
                raise PrepError("this document isn't open for review")
            sess = store.load_session(key)
            moved, kept = [], []
            if delete:
                if not trash.available():
                    raise PrepError("this system has no Trash prep can use: discard it, and delete its files yourself")
                moved, kept = trash.move([Path(f["path"]) for f in page.own_files(sess)])
            res = page.apply_answer(sess, {"action": "abandon"})
            if delete:
                res.update(deleted=True, trashed=moved, **({"not_trashed": kept} if kept else {}))
            self._settle(entry, sess, res)
            return {"ok": True, "left": entry["title"], "trashed": moved, "not_trashed": kept}

    def pdf(self, items: List[dict]):
        """Each document as it stands, without the parts that are off, printed to a PDF: one file, or a .zip of several."""
        got = []
        for it in items:
            key = str(it.get("doc") or "")
            s = self._shown(key)
            off = it.get("off") if isinstance(it.get("off"), list) else None
            name = Path(s.get("source_file") or s.get("html_file") or s["title"]).stem or "document"
            got.append((name, page.pdf_now(s, off)))
        if not got:
            raise PrepError("no document to print")
        if len(got) == 1:
            return got[0][1], f"{got[0][0]}.pdf", "application/pdf"
        import io
        import zipfile
        buf, used = io.BytesIO(), set()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, data in got:
                n, k = f"{name}.pdf", 1
                while n in used:
                    k += 1
                    n = f"{name} {k}.pdf"
                used.add(n)
                z.writestr(n, data)
        return buf.getvalue(), "prep documents.zip", "application/zip"

    def leave(self, key: str) -> dict:
        """Leave without changes, pressed in one document: that document stops, nothing is written for it."""
        with self.lock:
            entry = self.docs.get(key)
            if not entry or entry["status"] != "ready":
                raise PrepError("this document isn't open for review")
            sess = store.load_session(key)
            self._settle(entry, sess, page.apply_answer(sess, {"action": "abandon"}))
            return {"ok": True, "left": entry["title"]}

    def _settle(self, entry: dict, sess: dict, res: dict) -> None:
        sess["page"]["undelivered"] = res  # for the session's `ask`: now, if it waits, or whenever it asks next
        store.save_session(sess)
        if res["action"] == "rework":  # what Claude has to do, so the window can show how far it got
            els = {e["id"]: e for e in page.elements(page.load(entry["key"]))}
            ids = dict.fromkeys(r["id"] for r in sess["page"]["requests"])
            entry["todo"] = [{"id": i, "label": "your note on the whole document" if i == page.NOTE
                              else f'{els[i]["kind"]}: {page.preview(els[i]["text"], 48)}' if i in els else i} for i in ids]
        if res["action"] == "abandon" or (res["action"] == "finish" and not res.get("removed")):
            self.docs.pop(entry["key"], None)  # done in the window
        else:  # Claude reworks it, or checks what a removal breaks; its next round reloads it here
            entry["status"] = "checking" if res["action"] == "finish" else "working"
        self._changed()
        w = self.waiters.get(entry["owner"])
        if w is not None:
            w.event.set()

    def legacy(self, ans: dict) -> dict:
        """An answer shaped for one review ({"action": "page" | "bundle" | "abandon", …}), when one session waits."""
        with self.lock:
            ready = [w for w in self.waiters.values() if any(self.docs.get(k, {}).get("status") == "ready" for k in w.keys)]
            if len(ready) != 1:
                raise PrepError("say which document this answer is for")
            w = ready[0]
            keys = [k for k in w.keys if self.docs.get(k, {}).get("status") == "ready"]
            if ans.get("action") == "abandon":
                for k in keys:
                    self.leave(k)
            elif ans.get("action") == "bundle":  # {"docs": {n: answer}}: the documents it names
                order, given = store.load_session(w.sid)["docs"], ans.get("docs") or {}
                for k in keys:
                    a = given.get(str(order.index(k) + 1))
                    if isinstance(a, dict):
                        self.send(k, a)
            else:
                for k in keys:
                    self.send(k, ans)
            return {"ok": True}

    def done(self, sids) -> None:
        """The result is written: these documents leave the window, unless they are back in review."""
        ids = set(sids)
        with self.lock:
            gone = [k for k, d in self.docs.items() if (k in ids or d["owner"] in ids) and d["status"] != "ready"]
            for k in gone:
                self.docs.pop(k)
            if gone:
                self._changed()

    @staticmethod
    def _progress(d: dict, todo) -> Optional[dict]:
        """How far Claude got with a document it is reworking: each part done, with its reply."""
        if d["status"] != "working" or not todo:
            return None
        try:
            p = store.load_session(d["key"])["page"]
        except (PrepError, OSError, ValueError):
            return None
        left = {r["id"] for r in p["requests"]}
        items = []
        for t in todo:
            done = t["id"] not in left
            reply = ((p["changed"].get(t["id"]) or {}).get("reply") or p["replies"].get(t["id"])) if done else None
            items.append(dict(t, done=done, **({"reply": reply} if reply else {})))
        return {"done": sum(x["done"] for x in items), "total": len(items), "items": items}

    def state(self) -> dict:
        with self.lock:
            self.last_poll = time.monotonic()
            self.closed_at = None
            docs = [({k: v for k, v in d.items() if k not in ("sig", "todo")}, d.get("todo")) for d in self.docs.values()]
        for d, todo in docs:  # read each time, so the window follows Claude part by part
            d["progress"] = self._progress(d, todo)
            d["sync"] = sync.summary(d["key"])  # and the synced copy: its state, and the comments from there
            if d["sync"]:
                d["remote"] = sync.remote(d["key"])
        # what this host can do from the strip; a window served by an older host shows no quick actions
        return {"version": self.version, "docs": [d for d, _ in docs], "features": ["send", "finish", "discard", "pdf", "deliver", "sync"] + (["trash"] if trash.available() else []),
                "places": places.load(), "catalog": places.PLACES,  # the connections Claude reported; where a finished document can go
                "sync_places": sync.PLACES}

    def attach(self, key: str, name: str, ctype: str, data: bytes) -> dict:
        with self.lock:
            if self.docs.get(key, {}).get("status") != "ready":
                raise PrepError("this document isn't open for review")
        return page.save_attachment(key, name, ctype, data)

    def attached(self, key: str, aid: str):
        self._shown(key)
        f, meta = page.attachment_path(key, aid), page.attachments(key).get(aid)
        if not f or not f.is_file():
            raise PrepError("no such file")
        return f.read_bytes(), meta

    def _shown(self, key: str) -> dict:
        with self.lock:
            if key not in self.docs:
                raise PrepError("no such document in this window")
        return store.load_session(key)

    def doc_page(self, key: str):
        s = self._shown(key)
        src = page.load(key)
        d = page.question(s, src)
        d.update(token=self.token, after_answer="message", expires_at=0, embedded=True, doc=key, sync=True)
        body, nonce = page.render(src, d)
        return body, page.csp(nonce)

    def thumb(self, key: str):
        s = self._shown(key)
        src = page.load(key)
        return page.render(src, page.question(s, src), script=False)[0], THUMB_CSP

    def asset(self, key: str, rel: str):
        """A file the document links to (an image, font or stylesheet), from its own folder and never above it."""
        s = self._shown(key)
        origin = s.get("html_file") or s.get("source_file")
        if not origin:
            raise PrepError("this document has no folder")
        base = Path(origin).parent.resolve()
        f = (base / rel).resolve()
        try:
            f.relative_to(base)
        except ValueError:
            raise PrepError("not beside the document") from None
        ctype = ASSETS.get(f.suffix.lower())
        if not ctype or not f.is_file():
            raise PrepError("not found")
        return f.read_bytes(), ctype

    def shell(self):
        nonce = secrets.token_urlsafe(16)
        undo = store.load_config().get("send_undo", 5)  # read each time: the next window opened has the new setting
        raw = json.dumps({"token": self.token, "after_answer": self.after_answer, "undo": undo if isinstance(undo, int) else 5})
        body = (UI / "host.html").read_text(encoding="utf-8").replace("__PREP_DATA__", raw).replace("__PREP_NONCE__", nonce)
        csp = (f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; img-src 'self' data:; "
               "frame-src 'self'; connect-src 'self'; worker-src blob:; base-uri 'none'; form-action 'none'")  # the poll's clock is a worker
        return body.encode("utf-8"), csp

    def idle(self) -> bool:
        with self.lock:
            return not self.waiters and not self.window_open() and time.monotonic() - self.touched > IDLE_EXIT


def _handler(h: Host):
    class Handler(BaseHTTPRequestHandler):
        server_version = "prep"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes = b"", ctype: str = "application/json; charset=utf-8", csp: str = "",
                  extra: Optional[dict] = None) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if csp:
                self.send_header("Content-Security-Policy", csp)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj: dict) -> None:
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > 2_000_000:
                raise ValueError("too large")
            return self.rfile.read(n)

        def do_GET(self):
            if self.headers.get("Host", "") not in h.hosts:
                return self._send(403)
            url = urlsplit(self.path)
            if url.path == "/favicon.ico":
                return self._send(204)
            if url.path == "/cli/ping":
                ok = _same(self.headers.get("X-Prep-Secret", ""), h.secret)
                return self._json(200 if ok else 403, {"ok": ok})
            try:
                if url.path.startswith("/p/"):
                    # a document and its own files: /p/<token>/<doc>/<file>. The token sits in the path so the
                    # document's relative links (logo.png, style.css) come back to this handler, under its folder.
                    tok, _, rest = url.path[3:].partition("/")
                    key, _, rel = rest.partition("/")
                    if not _same(tok, h.token):
                        return self._send(403)
                    if rel:
                        body, ctype = h.asset(unquote(key), unquote(rel))
                        return self._send(200, body, ctype, ASSET_CSP)
                    body, csp = h.thumb(unquote(key)) if "thumb" in parse_qs(url.query) else h.doc_page(unquote(key))
                    return self._send(200, body, "text/html; charset=utf-8", csp)
                if url.path.startswith("/a/"):  # a file attached to a comment: /a/<token>/<doc>/<id>
                    tok, key, aid = (url.path[3:].split("/") + ["", ""])[:3]
                    if not _same(tok, h.token):
                        return self._send(403)
                    data, meta = h.attached(unquote(key), aid)
                    if meta["type"] in page.IMAGE_TYPES:
                        return self._send(200, data, meta["type"], ASSET_CSP)
                    name = quote(meta["name"])
                    return self._send(200, data, "application/octet-stream", ASSET_CSP,
                                      {"Content-Disposition": f"attachment; filename*=UTF-8''{name}"})
                if not _same(parse_qs(url.query).get("t", [""])[0], h.token):
                    return self._send(403, b"This link is not valid.", "text/plain; charset=utf-8")
                if url.path == "/":
                    body, csp = h.shell()
                    return self._send(200, body, "text/html; charset=utf-8", csp)
                if url.path == "/state":
                    return self._json(200, h.state())
                if url.path == "/files":  # what a discard that deletes a document would remove
                    return self._json(200, h.files((parse_qs(url.query).get("doc") or [""])[0]))
            except PrepError as e:
                return self._send(404, str(e).encode("utf-8"), "text/plain; charset=utf-8")
            return self._send(404)

        def do_POST(self):
            if self.headers.get("Host", "") not in h.hosts:
                return self._send(403)
            url = urlsplit(self.path)
            if url.path == "/attach":  # a file for a comment; its bytes are the body, its name in X-Prep-Name
                if not _same(self.headers.get("X-Prep-Token", ""), h.token):
                    return self._send(403)
                n = int(self.headers.get("Content-Length") or 0)
                if n > page.ATTACH_MAX:
                    return self._json(413, {"error": "That file is too big: 25 MB at most."})
                data = self.rfile.read(n)
                try:
                    return self._json(200, h.attach((parse_qs(url.query).get("doc") or [""])[0], unquote(self.headers.get("X-Prep-Name", "")),
                                                    self.headers.get("Content-Type", ""), data))
                except PrepError as e:
                    return self._json(400, {"error": str(e)})
            try:
                body = self._body()
            except ValueError:
                return self._send(413)
            if url.path == "/cli/ask":  # a session asking, from `prep.py ask` in another process
                if not _same(self.headers.get("X-Prep-Secret", ""), h.secret):
                    return self._send(403)
                try:
                    req = json.loads(body or b"{}")
                    limit = req.get("timeout")
                    return self._json(200, h.ask(req["session"], None if limit is None else float(limit),
                                                 alive=lambda: _connected(self.connection), cwd=str(req.get("cwd") or "")))
                except (ValueError, KeyError, PrepError) as e:
                    return self._json(400, {"error": str(e)})
            if url.path == "/cli/done":  # `prep.py assemble` wrote the result
                if not _same(self.headers.get("X-Prep-Secret", ""), h.secret):
                    return self._send(403)
                try:
                    h.done(json.loads(body or b"{}").get("sessions") or [])
                except ValueError:
                    return self._send(400)
                return self._json(200, {"ok": True})
            if url.path == "/closed":  # sendBeacon can't set headers; the token is the body
                if not _same(body.decode("utf-8", "ignore").strip(), h.token):
                    return self._send(403)
                with h.lock:
                    h.closed_at = time.monotonic()
                return self._send(204)
            if not _same(self.headers.get("X-Prep-Token", ""), h.token):
                return self._send(403)
            try:
                obj = json.loads(body or b"{}")
                if not isinstance(obj, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"error": "The answer was not readable."})
            try:
                if url.path == "/draft":
                    key = (parse_qs(url.query).get("doc") or [""])[0]
                    with h.lock:
                        if key not in h.docs or h.docs[key]["status"] != "ready":
                            return self._send(204)  # already sent (or gone): nothing left to keep
                    s = store.load_session(key)
                    page.save_draft(key, s["page"]["round"], obj)
                    with h.lock:  # what its card shows when its page isn't open in this window
                        if key in h.docs:
                            h.docs[key]["draft"] = page.draft_counts(s)
                    return self._send(204)
                if url.path == "/sync":  # connect, Sync now, settings, or a comment from the synced copy
                    return self._json(200, h.sync_action((parse_qs(url.query).get("doc") or [""])[0] or str(obj.get("doc") or ""), obj))
                if url.path == "/pdf":
                    data, name, ctype = h.pdf([x for x in obj.get("docs") or [] if isinstance(x, dict)])
                    return self._send(200, data, ctype, extra={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})
                if url.path == "/answer":
                    act = obj.get("action")
                    if act == "send" and obj.get("doc"):  # Send, in one document (from its card: its draft)
                        return self._json(200, h.send(str(obj["doc"]), obj.get("answer")))
                    if act == "send":  # several named at once
                        sent = []
                        for k, a in (obj.get("docs") or {}).items():
                            sent += h.send(str(k), a)["sent"]
                        return self._json(200, {"ok": True, "sent": sent})
                    if act == "leave":
                        return self._json(200, h.leave(str(obj.get("doc") or "")))
                    if act == "finish":  # Finish now, from a card in the strip
                        return self._json(200, h.finish(str(obj.get("doc") or ""), obj.get("answer"),
                                                        {k: obj[k] for k in ("then", "next") if k in obj}))
                    if act == "discard":  # out of review; with delete, its files go to the Trash
                        return self._json(200, h.discard(str(obj.get("doc") or ""), bool(obj.get("delete"))))
                    return self._json(200, h.legacy(obj))
            except PrepError as e:
                return self._json(400, {"error": str(e)})
            return self._send(404)

    return Handler


# ---------------------------------------------------------------- reaching the host

_inproc: Dict[str, Host] = {}


def local(opener, cfg) -> Host:
    """A host inside this process (tests, or an opener other than the browser)."""
    key = str(store.home())
    h = _inproc.get(key)
    if h is None or h.opener is not opener:
        h = Host(opener, cfg["browser"], cfg["after_answer"]).start()
        _inproc[key] = h
    return h


def serve() -> int:
    """`prep.py host`: the shared window's server, until it is idle."""
    cfg = store.load_config()
    h = Host(browser.open_window, cfg["browser"], cfg["after_answer"], port=preferred_port()).start()
    f = host_file()
    store.write_json(f, {"port": h.port, "secret": h.secret, "pid": os.getpid(), "protocol": PROTOCOL})
    os.chmod(f, 0o600)
    try:
        while not h.idle():
            time.sleep(2)
    finally:
        mine = store.read_json(f) or {}
        if mine.get("pid") == os.getpid():
            f.unlink(missing_ok=True)
        h.server.shutdown()
    return 0


def _connected(sock) -> bool:
    """Whether the asking process still holds its connection: it sends nothing more, so readable means closed."""
    try:
        readable, _, _ = select.select([sock], [], [], 0)
        return not readable or sock.recv(1, socket.MSG_PEEK) != b""
    except OSError:
        return False


def _call(info: dict, path: str, body: Optional[dict] = None, timeout: Optional[float] = 3):
    req = urllib.request.Request(f"http://127.0.0.1:{info['port']}{path}", method="POST" if body is not None else "GET",
                                 data=json.dumps(body).encode("utf-8") if body is not None else None,
                                 headers={"X-Prep-Secret": info["secret"], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def _running() -> Optional[dict]:
    info = store.read_json(host_file())
    if not info or info.get("protocol") != PROTOCOL:  # none, or one started by an older prep: start our own
        return None
    try:
        return info if _call(info, "/cli/ping").get("ok") else None
    except (OSError, ValueError, urllib.error.URLError):
        return None


def release(sids) -> None:
    """The result is written: these documents leave the shared window, when one is open. Best effort."""
    h = _inproc.get(str(store.home()))
    if h is not None:
        h.done(sids)
        return
    info = _running()
    if info:
        try:
            _call(info, "/cli/done", {"sessions": list(sids)})
        except (OSError, ValueError, urllib.error.URLError):
            pass


def remote_ask(sid: str, timeout: Optional[float]) -> dict:
    """Asks through the shared host, starting it when none is running."""
    with open(store.home() / "host.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # two sessions asking at once start one host, not two
        info = _running()
        if info is None:
            script = Path(__file__).resolve().parents[1] / "prep.py"
            with open(store.home() / "host.log", "ab") as log:
                subprocess.Popen([sys.executable, str(script), "host"], stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                                 start_new_session=True, env=os.environ.copy())
            for _ in range(60):
                time.sleep(0.1)
                info = _running()
                if info:
                    break
            if info is None:
                raise PrepError(f"the prep window host didn't start; see {store.home() / 'host.log'}")
    try:
        return _call(info, "/cli/ask", {"session": sid, "timeout": timeout, "cwd": os.getcwd()}, timeout=None if timeout is None else timeout + 30)
    except urllib.error.HTTPError as e:
        with e:
            raise PrepError(json.loads(e.read() or b"{}").get("error", "the prep window host refused it")) from None
    except (OSError, http.client.HTTPException) as e:
        raise PrepError(f"lost the connection to the prep window ({e}); see {store.home() / 'host.log'}") from None
