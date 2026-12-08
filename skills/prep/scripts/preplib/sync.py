"""Keeping a document in step with a copy where others work on it (Google Docs, Sheets, Slides, a PDF in Drive, or a
Claude Doc), and bringing the comments people leave there into the review.

prep holds no passwords: Claude makes every trip, through its connections. prep keeps the link and the settings, says
what to send and when (`plan`), records what came back (`record`), and places each comment on the words, the part, the
row or the slide it is about. The state lives in its own file beside the session (sync.json), so a pull never reloads
the page someone is working in.
"""

from __future__ import annotations

import csv
import hashlib
import html as htmllib
import io
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

from . import google, look, page, store
from .store import PrepError

INTERVAL = 300  # autosync: seconds between looks for new comments while the window is open
# where a document can be kept in sync: the connection it needs, the kinds it fits, the files prep prepares for it.
# Google's copies look like the page: "gdoc" is the HTML Drive turns into a Doc that looks like it, "look" what the page
# looks like, from which `prep.py match` makes the requests that build a Sheet or a deck, or set what a Doc got wrong.
PLACES: Dict[str, dict] = {
    "gdocs": {"name": "Google Docs", "via": "drive", "kinds": ["document", "page"], "files": ["gdoc", "text"]},
    "gsheets": {"name": "Google Sheets", "via": "drive", "kinds": ["spreadsheet"], "files": ["look", "csv"]},
    "gslides": {"name": "Google Slides", "via": "drive", "kinds": ["presentation"], "files": ["look", "slides"]},
    "drive-pdf": {"name": "PDF in Google Drive", "via": "drive", "kinds": ["page", "presentation", "document"], "files": ["pdf"]},
    "claude-doc": {"name": "Claude Doc", "via": "claude-docs", "kinds": ["document", "page"], "files": ["html", "text"]},
    "claude-sheet": {"name": "Claude Sheet", "via": "claude-docs", "kinds": ["spreadsheet"], "files": ["csv"]},
    "claude-slides": {"name": "Claude Slides", "via": "claude-docs", "kinds": ["presentation"], "files": ["slides", "html"]},
}
_QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"', "„": '"',
                         "–": "-", "—": "-", " ": " "})  # one character for one: offsets stay right


def _path(sid: str) -> Path:
    return store.session_dir(sid) / "sync.json"


def load(sid: str) -> dict:
    data = store.read_json(_path(sid)) or {}
    for k, v in (("link", None), ("request", None), ("auto", True), ("replies", True), ("final", True), ("pushed", {}),
                 ("comments", {}), ("outbox", []), ("cursor", None), ("due", None), ("checked_at", None), ("pushed_at", None),
                 ("pushed_round", None), ("error", None), ("planned", False), ("planned_at", None), ("look", None)):
        data.setdefault(k, v)
    return data


def save(sid: str, data: dict) -> None:
    store.write_json(_path(sid), data)


def linked(data: dict) -> bool:
    return bool(data.get("link") or data.get("request"))


# ---------------------------------------------------------------- what the person does in the window
def connect(sid: str, place: str, mode: str = "new", url: str = "", auto: bool = True) -> dict:
    """Asks for the document to be kept in sync with `place`: a new copy made from this version, or one that exists."""
    if place not in PLACES:
        raise PrepError(f"unknown place {place!r}")
    url = (url or "").strip()
    if mode == "link" and not re.match(r"^https?://\S+$", url):
        raise PrepError("give the link of the file to keep in sync")
    data = load(sid)
    data.update(request={"place": place, "mode": "link" if mode == "link" else "new", **({"url": url} if mode == "link" else {})},
                auto=bool(auto), due="connect", planned=False, error=None)
    save(sid, data)
    return data


def disconnect(sid: str) -> None:
    """Stops keeping it in sync. The copy there stays; prep forgets the link and the comments it brought in."""
    _path(sid).unlink(missing_ok=True)


def settings(sid: str, **kw) -> dict:
    data = load(sid)
    for k in ("auto", "replies", "final"):
        if isinstance(kw.get(k), bool):
            data[k] = kw[k]
    save(sid, data)
    return data


def want(sid: str, why: str) -> bool:
    """A sync is due (now, a new round, the final version, autosync). False when the document isn't synced."""
    data = load(sid)
    if not linked(data):
        return False
    if data.get("due") not in ("connect",):  # a connection waiting keeps its reason
        data["due"] = why
    data["planned"] = False
    save(sid, data)
    return True


def pending(sid: str) -> bool:
    """A sync is due and Claude hasn't started it yet. One it started (`plan`) and never recorded doesn't come back by
    itself, so a failed trip can't loop; Sync now asks for it again."""
    data = load(sid)
    return bool(data.get("due")) and not data.get("planned")


def auto_due(sid: str, now: Optional[float] = None) -> bool:
    """Autosync's turn: linked, autosync on, and the last look was INTERVAL seconds ago."""
    data = load(sid)
    if not data.get("link") or not data.get("auto"):
        return False
    last = max(data.get("checked_at") or 0, data.get("planned_at") or 0)
    return (now or time.time()) - last >= INTERVAL


def act(sid: str, cid: str, what: str, text: str = "") -> dict:
    """What the person did with a comment from there: seen, dismissed, asked Claude to do it, or replied."""
    data = load(sid)
    c = data["comments"].get(cid)
    if c is None:
        raise PrepError("no such comment")
    if what == "reply":
        text = text.strip()[:4000]
        if not text:
            raise PrepError("the reply says nothing")
        data["outbox"].append({"comment": cid, "text": text, "by": "you", "at": int(time.time())})
        c.setdefault("replies", []).append({"author": "You (from prep)", "text": text, "pending": True})
    elif what in ("seen", "dismissed", "asked"):
        c["state"] = what if what != "seen" or c.get("state") == "new" else c.get("state")
    else:
        raise PrepError(f"unknown action {what!r}")
    save(sid, data)
    return c


def queue_reply(sid: str, cid: str, text: str) -> None:
    """Claude's answer on their thread, when it changed the part for their comment and replies are on."""
    data = load(sid)
    if cid in data["comments"] and data.get("replies"):
        data["outbox"].append({"comment": cid, "text": text.strip()[:4000], "by": "claude", "at": int(time.time())})
        save(sid, data)


# ---------------------------------------------------------------- what the window shows
def summary(sid: str) -> Optional[dict]:
    data = load(sid)
    if not linked(data):
        return None
    link, req = data.get("link") or {}, data.get("request") or {}
    place = link.get("place") or req.get("place")
    live = [c for c in data["comments"].values() if c.get("state") not in ("dismissed", "resolved")]
    try:
        rnd = store.load_session(sid)["page"]["round"]
    except PrepError:
        rnd = None
    state = ("error" if data.get("error") else "connecting" if not link else "due" if data.get("due")
             else "behind" if rnd and data.get("pushed_round") and rnd > data["pushed_round"] else "ok")
    return {"place": place, "name": (PLACES.get(place) or {}).get("name", place), "via": (PLACES.get(place) or {}).get("via"),
            "url": link.get("url") or req.get("url") or "", "title": link.get("name") or "", "state": state, "error": data.get("error"),
            "auto": data["auto"], "replies": data["replies"], "final": data["final"], "pushed_round": data.get("pushed_round"),
            "checked_at": data.get("checked_at"), "due": data.get("due"),
            "new": sum(1 for c in live if c.get("state") == "new"), "open": len(live),
            "unplaced": sum(1 for c in live if c.get("placed") in ("none", "document")), "outbox": len(data["outbox"]),
            "look": data.get("look")}


def remote(sid: str) -> List[dict]:
    """The comments from there, as the page shows them: the open ones, with where they sit."""
    data = load(sid)
    keep = ("id", "author", "at", "text", "quote", "replies", "part", "start", "end", "placed", "state")
    return [{k: c.get(k) for k in keep} for c in sorted(data["comments"].values(), key=lambda c: c.get("at") or "")
            if c.get("state") not in ("dismissed", "resolved")]


# ---------------------------------------------------------------- the text of each part, for files and for placing comments
def _raw(fragment: str) -> str:
    """A part's text as the page's textContent has it: tags out, entities read, spacing kept (offsets match the page)."""
    return htmllib.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?is)<(script|style)\b.*?</\1\s*>", "", fragment)))


def leaves(src: str) -> Dict[str, str]:
    els = page.elements(src)
    parents = {e.get("parent") for e in els}
    return {e["id"]: _raw(page.outer(src, e["id"])) for e in els if e["id"] not in parents}


def _rows(src: str) -> List[str]:
    return [e["id"] for e in page.elements(src) if e["kind"] == "row"]


def _slides(src: str) -> List[str]:
    els = page.elements(src)
    marked = [e["id"] for e in els if re.search(r"\b(slide|reveal|deck-page)\b", e.get("cls") or "")]
    return marked or [e["id"] for e in els if not e.get("parent")]


# ---------------------------------------------------------------- what to send there
def _current(sess: dict) -> str:
    return page.without(page.load(sess["id"]), sess["page"]["off"])


def plan(sess: dict) -> dict:
    """What Claude does for this sync: where, why, whether a new version goes, the files ready for it, the replies to post,
    and from where to look for comments."""
    sid = sess["id"]
    data = load(sid)
    if not linked(data):
        raise PrepError("this document isn't synced with anything: connect it in the window first")
    link, req = data.get("link"), data.get("request")
    place = (link or req)["place"]
    spec = PLACES[place]
    rnd = sess["page"]["round"]
    push = bool(req) or data.get("due") in ("final", "now", "round") or data.get("pushed_round") != rnd
    d = store.session_dir(sid) / "sync"
    d.mkdir(parents=True, exist_ok=True)
    files, changes, seen = {}, None, None
    if push:
        src = _current(sess)
        changes = _changes(data, leaves(src)) if link else None
        origin = sess.get("html_file") or sess.get("source_file")
        clean = page.strip_ids(re.sub(r"(?is)<script\b.*?</script\s*>", "", src))
        if origin:
            clean = page.inline_images(clean, Path(origin).parent)
        kinds = list(spec["files"])
        if {"gdoc", "look"} & set(kinds):
            lk = look.capture(sess, src)
            if lk is None:  # no Chrome to measure it in: the content goes, its look can't
                kinds = ["html" if k == "gdoc" else k for k in kinds if k != "look"]
                seen = {"measured": False, "why": "no Chrome, Chromium, Brave or Edge to measure the page's look in"}
            else:
                files["look"] = str(d / "look.json")
                seen = _seen(place, lk, sess)
                if place == "gslides":
                    sigs = _slide_sigs(lk)
                    last = ((data.get("pushed") or {}).get(str(data.get("pushed_round"))) or {}).get("slides") if link else None
                    data["planned_slides"] = sigs
                    data["deck_changed"] = None if not last else [n for n, s in enumerate(sigs, 1) if n > len(last) or last[n - 1] != s]
                    seen["slides"] = {"all": len(sigs), "changed": data["deck_changed"]}
        for kind in kinds:
            f = None
            if kind == "gdoc":
                f = d / "document.gdoc.html"
                html, _ = google.docs_html(lk, sess["title"])
                store.write_text(f, html)
            elif kind == "html":
                f = d / "document.html"
                store.write_text(f, clean)
            elif kind == "text":
                f = d / ("document.md" if sess.get("format") == "markdown" else "document.txt")
                text = _text(sess, src)
                store.write_text(f, text)
            elif kind == "csv":
                f = d / "table.csv"
                store.write_text(f, _csv(src))
            elif kind == "slides":
                f = d / "slides.json"
                store.write_text(f, json.dumps(_outline(src), ensure_ascii=False, indent=1))
            elif kind == "pdf":
                f = d / "document.pdf"
                f.write_bytes(page.pdf_now(sess, sess["page"]["off"]))
            if f:
                files[kind] = str(f)
    if seen and seen.get("measured"):  # what the window says about the copy's look, once it's there
        data["look_planned"] = {"fonts": seen.get("fonts") or [], "left": seen.get("left") or [],
                                "missing": [m["name"] for m in (seen.get("images") or {}).get("missing") or []]}
    data.update(planned=True, planned_at=int(time.time()))
    save(sid, data)
    return {"session": sid, "title": sess["title"], "kind": page.kind_of(sess), "place": place, "name": spec["name"], "via": spec["via"],
            "why": data.get("due") or "look", "link": link, "connect": req, "push": push, "round": rnd, "files": files,
            **({"changes": changes} if changes is not None else {}), **({"look": seen} if seen else {}),
            "outbox": [dict(o, n=i) for i, o in enumerate(data["outbox"])],
            "since": data.get("checked_at"), "cursor": data.get("cursor"), "comments_known": len(data["comments"])}


def _seen(place: str, lk: dict, sess: dict) -> dict:
    """What to tell the person about the copy's look, once: fonts Google draws in place of the page's, images that can't
    go, slides that sit on a page of another shape."""
    if place == "gdocs":
        _, note = google.docs_html(lk, sess["title"])
        note.pop("page", None)
        loose = note.pop("loose", 0)
        left = [f"{loose} thing(s) laid over the page (a badge, a label) aren't in the copy: a Doc has no place for them"] if loose else []
        return {"measured": True, **note, "left": left}
    try:
        res = google.sheet_match(lk, {}) if place == "gsheets" else google.deck_match(lk, {})
    except PrepError as e:
        return {"measured": True, "problem": str(e)}
    return {"measured": True, "fonts": res["fonts"], "left": res["left"]}


def _slide_sigs(lk: dict) -> List[str]:
    """One fingerprint per slide, of everything on it and its look: a slide whose fingerprint changed is rebuilt."""
    def plain(o):
        if isinstance(o, dict):
            return {k: plain(v) for k, v in o.items() if k not in ("data", "bytes", "box", "part")}
        return [plain(v) for v in o] if isinstance(o, list) else o
    return [hashlib.sha1(json.dumps(plain(s), sort_keys=True).encode("utf-8")).hexdigest()[:16] for s in lk.get("slides") or []]


def _changes(data: dict, cur: Dict[str, str]):
    """The parts that changed since the last version sent there, so Claude can edit the copy in place and keep the anchors
    of the comments on everything else. None when nothing was sent yet; "many" when rewriting it whole is simpler."""
    vers = data.get("pushed") or {}
    if not vers:
        return None
    last = vers[max(vers, key=int)].get("parts") or {}
    flat = lambda s: " ".join(s.split())  # noqa: E731
    out, prev = [], None
    for pid, text in cur.items():
        if pid not in last:
            out.append({"part": pid, "added": flat(text), "follows": flat(cur[prev])[-80:] if prev else ""})  # the end of the part before it
        elif flat(last[pid]) != flat(text):
            out.append({"part": pid, "before": flat(last[pid]), "now": flat(text)})
        prev = pid
    out += [{"part": pid, "removed": flat(text)} for pid, text in last.items() if pid not in cur]
    return out if len(out) <= 200 else "many"


def _text(sess: dict, src: str) -> str:
    if sess.get("textpage"):
        from . import textpage
        try:
            return textpage.rebuild(sess)
        except (PrepError, OSError, ValueError):
            pass
    return "\n\n".join(page.text_of(page.outer(src, i)) for i in leaves(src))


def _csv(src: str) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    for rid in _rows(src):
        cells = re.findall(r"(?is)<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", page.outer(src, rid))
        w.writerow([page.text_of(c) for c in cells])
    return buf.getvalue()


def _outline(src: str) -> List[dict]:
    els = page.elements(src)
    parent = {e["id"]: e.get("parent") for e in els}
    texts = leaves(src)
    out = []
    for s in _slides(src):
        inside = [i for i in texts if i == s or _within(parent, i, s)]
        heads = [i for i in inside if next(e for e in els if e["id"] == i)["kind"] == "heading"]
        title = " ".join(texts[heads[0]].split()) if heads else ""
        out.append({"slide": len(out) + 1, "part": s, "title": title,
                    "body": [" ".join(texts[i].split()) for i in inside if i not in heads[:1] and texts[i].strip()]})
    return out


def _within(parent: dict, i: str, s: str) -> bool:
    p = parent.get(i)
    while p:
        if p == s:
            return True
        p = parent.get(p)
    return False


# ---------------------------------------------------------------- what came back
def record(sess: dict, got: dict) -> dict:
    """After Claude's trip: what it sent (a round there, its link), the comments it read, the replies it posted."""
    sid = sess["id"]
    data = load(sid)
    if not linked(data):
        raise PrepError("this document isn't synced with anything")
    now = int(time.time())
    res: dict = {"session": sid}
    if got.get("error"):
        data["error"] = str(got["error"])[:500]
    pushed = got.get("pushed")
    if isinstance(pushed, dict):
        dest = (data.get("request") or data.get("link") or {})["place"]
        old = data.get("link") or {}
        data["link"] = {"place": dest, "url": str(pushed.get("url") or old.get("url") or ""), "id": str(pushed.get("id") or old.get("id") or ""),
                        "name": str(pushed.get("name") or old.get("name") or sess["title"])}
        data["request"] = None
        rnd = int(pushed.get("round") or sess["page"]["round"])
        data["pushed_round"], data["pushed_at"] = rnd, now
        data["pushed"][str(rnd)] = {"at": now, "parts": leaves(_current(sess)),
                                    **({"slides": data["planned_slides"]} if data.get("planned_slides") else {})}
        data["planned_slides"], data["deck_changed"] = None, None
        if data.get("look_planned"):
            data["look"] = data.pop("look_planned")
        for k in sorted(data["pushed"], key=int)[:-5]:  # the last five versions sent are enough to place comments on
            data["pushed"].pop(k)
        data["error"] = None if not got.get("error") else data["error"]
        res["pushed"] = rnd
    replied = got.get("replied") or []
    if replied:
        gone = {int(x) for x in replied if isinstance(x, int) or str(x).isdigit()}
        for i, o in enumerate(data["outbox"]):
            if i in gone:
                for r in (data["comments"].get(o["comment"]) or {}).get("replies", []):
                    if r.get("pending") and r.get("text") == o["text"]:
                        r.pop("pending", None)
        data["outbox"] = [o for i, o in enumerate(data["outbox"]) if i not in gone]
        res["replied"] = len(gone)
    comments = got.get("comments")
    if isinstance(comments, list):
        src = page.load(sid)
        cur = leaves(src)
        seen = set()
        new = updated = 0
        for c in comments:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            cid = str(c["id"])[:200]
            seen.add(cid)
            old = data["comments"].get(cid)
            rec = {"id": cid, "author": str(c.get("author") or "Someone")[:120], "at": str(c.get("at") or "")[:40],
                   "text": str(c.get("text") or "")[:4000], "quote": str(c.get("quote") or "")[:2000],
                   "replies": [{"author": str(r.get("author") or "")[:120], "text": str(r.get("text") or "")[:4000]}
                               for r in (c.get("replies") or []) if isinstance(r, dict)][:50],
                   "where": c.get("where") if isinstance(c.get("where"), dict) else {}}
            if c.get("resolved"):
                rec["state"] = "resolved"
            elif old and old.get("state") in ("dismissed", "asked", "seen"):
                rec["state"] = old["state"]
            else:
                rec["state"] = "new" if not old else old.get("state", "new")
            if old and old.get("text") == rec["text"] and old.get("quote") == rec["quote"] and old.get("part"):
                rec.update({k: old.get(k) for k in ("part", "start", "end", "placed")})
            else:
                rec.update(place(rec, src, cur, data))
            pending = [r for r in (old or {}).get("replies", []) if r.get("pending")]
            rec["replies"] += [r for r in pending if not any(x["text"] == r["text"] for x in rec["replies"])]
            new += not old
            updated += bool(old) and old.get("text") != rec["text"]
            data["comments"][cid] = rec
        removed = 0
        if got.get("full"):  # every open comment was listed: the others were deleted there
            for cid in [k for k in data["comments"] if k not in seen]:
                data["comments"].pop(cid)
                removed += 1
        res.update(new=new, updated=updated, removed=removed,
                   unplaced=sum(1 for c in data["comments"].values() if c.get("placed") == "none" and c.get("state") not in ("dismissed", "resolved")))
    if got.get("cursor") is not None:
        data["cursor"] = str(got["cursor"])[:200]
    data["checked_at"], data["due"], data["planned"] = now, None, False
    save(sid, data)
    res["sync"] = summary(sid)
    return res


# ---------------------------------------------------------------- where a comment lands
def _pattern(quote: str):
    words = quote.translate(_QUOTES).split()
    return re.compile(r"\s+".join(re.escape(w) for w in words), re.I) if words else None


def _words(s: str) -> set:
    return set(re.findall(r"\w+", s.lower()))


def _seen_version(data: dict, at: str) -> Dict[str, str]:
    """The text of the version the commenter was reading: the last one sent before their comment, else the last one sent."""
    vers = sorted(((int(k), v) for k, v in (data.get("pushed") or {}).items()), key=lambda x: x[0])
    if not vers:
        return {}
    pick = vers[-1][1]
    try:
        from datetime import datetime
        t = datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() if at else None
    except ValueError:
        t = None
    if t is not None:
        older = [v for _, v in vers if v.get("at", 0) <= t]
        pick = older[-1] if older else vers[0][1]  # before every version we know of: the oldest is the nearest
    return pick.get("parts") or {}


def place(c: dict, src: str, cur: Dict[str, str], data: dict) -> dict:
    """Where a comment from there sits in the document as it is now: on its words (start/end in the part's text), on a whole
    part, a row or a slide, on the whole document, or nowhere."""
    q, where = (c.get("quote") or "").strip(), c.get("where") or {}
    if q:
        pat = _pattern(q)
        seen = _seen_version(data, c.get("at") or "")
        for texts in ([seen, cur] if seen else [cur]):
            hits = [(pid, m) for pid, t in texts.items() for m in pat.finditer(t.translate(_QUOTES))]
            if not hits:
                continue
            nth = where.get("nth")
            pid, m = hits[int(nth) - 1] if isinstance(nth, int) and 0 < nth <= len(hits) else hits[0]
            how = "exact" if len(hits) == 1 or isinstance(nth, int) else "guess"
            if pid in cur:
                m2 = pat.search(cur[pid].translate(_QUOTES))
                if m2:
                    return {"part": pid, "start": m2.start(), "end": m2.end(), "placed": how}
                return {"part": pid, "start": None, "end": None, "placed": "changed"}  # their words changed since
            break
        qw = _words(q)
        best = max(((len(qw & _words(t)) / max(len(qw | _words(t)), 1), pid) for pid, t in cur.items()), default=(0, None))
        best2 = max(((len(qw & _words(t)) / max(len(qw), 1), pid) for pid, t in cur.items()), default=(0, None))
        if best2[0] >= 0.6:
            return {"part": best2[1], "start": None, "end": None, "placed": "similar"}
        if best[0] >= 0.5:
            return {"part": best[1], "start": None, "end": None, "placed": "similar"}
        return {"part": None, "start": None, "end": None, "placed": "none"}
    row = where.get("row")
    if isinstance(where.get("cell"), str):
        m = re.match(r"^[A-Za-z]+(\d+)$", where["cell"].strip())
        row = int(m.group(1)) if m else row
    if isinstance(row, int) and row > 0:
        rows = _rows(src)
        if row <= len(rows):
            return {"part": rows[row - 1], "start": None, "end": None, "placed": "row"}
    slide = where.get("slide")
    if isinstance(slide, int) and slide > 0:
        slides = _slides(src)
        if slide <= len(slides):
            return {"part": slides[slide - 1], "start": None, "end": None, "placed": "slide"}
    return {"part": None, "start": None, "end": None, "placed": "document"}
