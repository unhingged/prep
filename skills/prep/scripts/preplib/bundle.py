"""A prep of several documents, like Preview's sidebar: one window, each document sent on its own.

Each document is an ordinary page session (its own ids, marks, rounds, sections and output);
the bundle session only lists them, in order. `ask` on the bundle shows the documents still in
review and returns as soon as one is sent; Claude reworks or writes that document on its own
session and asks again, until none is left.
"""

from __future__ import annotations

from typing import List, Optional

from . import page, store
from .store import PrepError


def is_bundle(sess: dict) -> bool:
    return sess.get("mode") == "bundle"


def create(title: str, child_ids: List[str]) -> dict:
    sid = store.new_session_id(title)
    sess = {"id": sid, "title": title, "mode": "bundle", "docs": [], "state": "new", "created": store.now_ts(),
            "segments": [], "source_file": None, "output_base": None}
    for cid in child_ids:
        add(sess, cid)
    store.save_session(sess)
    return sess


def add(sess: dict, child_id: str) -> None:
    child = store.load_session(child_id)
    if child.get("mode") != "page":
        raise PrepError(f"{child_id} is not a page review, so it can't join a prep of several documents")
    if child.get("bundle") and child["bundle"] != sess["id"]:
        raise PrepError(f"{child_id} already belongs to {child['bundle']}")
    child["bundle"] = sess["id"]
    store.save_session(child)
    if child_id not in sess["docs"]:
        sess["docs"].append(child_id)


def children(sess: dict) -> List[dict]:
    return [store.load_session(c) for c in sess["docs"]]


def what(child: dict) -> str:
    if not child.get("textpage"):
        return "designed page"
    try:
        return "email" if 'class="subj"' in page.load(child["id"]) else "document"
    except PrepError:
        return "document"


def open_docs(sess: dict) -> List[str]:
    """The documents still in review: not written, not left, not finished and waiting to be written."""
    return [c["id"] for c in children(sess) if c.get("state") not in ("done", "abandoned", "marked")]


def entry(sess: dict, key: str, res: dict) -> dict:
    """One document's answer, as `ask` reports it for a prep of several documents."""
    c = store.load_session(key)
    out = {"doc": sess["docs"].index(key) + 1, "session": key, "title": c["title"], "action": res["action"],
           "off": res.get("off", []), "comments": res.get("comments", [])}
    for k in ("note", "outline", "removed", "suggested", "deleted", "trashed", "not_trashed", "deliver"):
        if res.get(k):
            out[k] = res[k]
    return out


def round_of(sess: dict) -> int:
    return max((c["page"]["round"] for c in children(sess)), default=1)


def tally(sess: dict) -> dict:
    t = {"docs": len(sess["docs"]), "round": 0, "off": 0, "changed": 0, "open_requests": 0}
    for c in children(sess):
        ct = page.tally(c)
        t["round"] = max(t["round"], ct["round"])
        for k in ("off", "changed", "open_requests"):
            t[k] += ct[k]
    return t


def pending(sess: dict) -> List[dict]:
    """Comments still waiting for Claude, per document."""
    out = []
    for n, c in enumerate(children(sess), 1):
        if c["page"]["requests"]:
            src = page.load(c["id"])
            out.append({"doc": n, "session": c["id"], "title": c["title"],
                        "requests": [dict(r, html=page.outer(src, r["id"])) if r["id"] != page.NOTE else r
                                     for r in c["page"]["requests"]]})
    return out


def question(sess: dict) -> dict:
    """What the sidebar shows."""
    docs = []
    for n, c in enumerate(children(sess), 1):
        t = page.tally(c)
        docs.append({"n": n, "session": c["id"], "title": c["title"], "what": what(c), "round": t["round"],
                     "parts": len(page.elements(page.load(c["id"]))), "off": t["off"], "changed": t["changed"]})
    return {"session": sess["id"], "title": sess["title"], "round": round_of(sess), "docs": docs}


def doc_session(sess: dict, n) -> dict:
    try:
        i = int(n) - 1
        if i < 0:
            raise ValueError
        return store.load_session(sess["docs"][i])
    except (ValueError, IndexError, TypeError):
        raise PrepError(f"no document {n} in this prep") from None


def apply_answer(sess: dict, ans: dict) -> dict:
    """One Send for every document. A document the user never opened keeps what it had."""
    kids = children(sess)
    if ans.get("action") == "abandon":
        for c in kids:
            page.apply_answer(c, {"action": "abandon"})
            store.save_session(c)
        sess["state"] = "abandoned"
        return {"action": "abandon", "round": round_of(sess), "docs": []}
    if ans.get("action") != "bundle":
        raise PrepError("unknown answer for a prep of several documents")
    given = ans.get("docs") or {}
    docs = []
    for n, c in enumerate(kids, 1):
        a = given.get(str(n)) or given.get(n)
        if not isinstance(a, dict):
            a = {"action": "page", "off": c["page"]["off"], "comments": [], "restore": []}
        res = page.apply_answer(c, dict(a, action="page"))
        store.save_session(c)
        entry = {"doc": n, "session": c["id"], "title": c["title"], "off": res["off"], "comments": res["comments"]}
        if res.get("note"):
            entry.update(note=res["note"], outline=res["outline"])
        for k in ("removed", "suggested"):
            if res.get(k):
                entry[k] = res[k]
        if res["off"] or res["comments"] or res.get("note") or res.get("restored") or res.get("suggested"):
            docs.append(entry)
    rework = any(d["comments"] or d.get("note") for d in docs)
    sess["state"] = "rework" if rework else "marked"
    return {"action": "rework" if rework else "finish", "round": round_of(sess), "docs": docs}


def assemble(sess: dict, copy: bool = True) -> dict:
    waiting = [c["id"] for c in children(sess) if c["page"]["requests"]]
    if waiting:
        raise PrepError(f"comments are still waiting for a rework in {', '.join(waiting)}")
    results = []
    for n, c in enumerate(children(sess), 1):
        res = page.assemble_session(c, copy=copy)
        store.save_session(c)
        results.append({"doc": n, "session": c["id"], "title": c["title"], **res})
    sess["state"] = "done"
    return {"docs": results, "files": [f for r in results for f in r["files"]]}


def reopen(sess: dict) -> int:
    for c in children(sess):
        if c.get("state") in ("done", "abandoned", "marked"):
            p = c["page"]
            if c["state"] == "done" and not p["requests"]:
                p["round"] += 1
            c["state"] = "reviewing"
            store.save_session(c)
    sess["state"] = "reviewing"
    return round_of(sess)


def summary(sess: dict, doc_n: Optional[int] = None) -> str:
    t = tally(sess)
    return f"{t['docs']} documents, round {t['round']}, {t['off']} off, {t['changed']} changed"
