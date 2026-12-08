#!/usr/bin/env python3
"""Prep command line. The SKILL.md router calls these subcommands; every
machine-facing command prints JSON, `status` prints a short summary."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from preplib import bundle, extract, google, host, look, officecomments, output, page, pdf_layout, places, segments, store, sync, textpage, window  # noqa: E402

INLINE_OUTPUT = 6000  # assemble returns the text itself up to this many characters
MATCH_INLINE = 40000  # match prints its requests up to this many bytes; more stay in their file


def out(obj) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2))


def read_text_arg(args) -> str:
    if getattr(args, "file", None):
        return Path(args.file).expanduser().read_text(encoding="utf-8")
    if getattr(args, "text", None):
        return args.text
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise store.PrepError("give --file, --text, or pipe text on stdin")


def read_plan(args):
    raw = read_text_arg(args)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise store.PrepError(f"the plan is not valid JSON: {e}") from None


def load(sid_arg):
    sid = store.resolve_session(sid_arg)
    sess = store.load_session(sid)
    if sess.get("mode") == "page":
        raise store.PrepError("this is a page session: use ask, rework, show and assemble")
    return sess, store.load_source(sid)


def what(s: dict) -> str:
    """What kind of review a session is, for the picker."""
    if bundle.is_bundle(s):
        return f"{len(s['docs'])} documents"
    if s.get("mode") != "page":
        return "section by section"
    if not s.get("textpage"):
        return "designed page"
    try:
        return "email" if 'class="subj"' in page.load(s["id"]) else "document"
    except store.PrepError:
        return "document"


def progress(s: dict) -> str:
    if bundle.is_bundle(s):
        t = bundle.tally(s)
        if s.get("state") == "done":
            return f"finished in round {t['round']}, {t['off']} off, {t['changed']} changed"
        if s.get("state") == "abandoned":
            return f"stopped in round {t['round']}, nothing written"
        if t["open_requests"]:
            return f"round {t['round']}, {t['open_requests']} comment(s) waiting for Claude"
        return f"round {t['round']}, {t['off']} off, {t['changed']} changed"
    if s.get("mode") == "page":
        t = page.tally(s)
        if s.get("state") == "done":
            return f"finished in round {t['round']}, {t['off']} off, {t['changed']} changed"
        if s.get("state") == "abandoned":
            return f"stopped in round {t['round']}, nothing written"
        if t["open_requests"]:
            return f"round {t['round']}, {t['open_requests']} comment(s) waiting for Claude"
        return f"page, round {t['round']}, {t['off']} off, {t['changed']} changed"
    if not s["segments"]:
        return "not segmented yet"
    t = segments.tally(s, store.load_source(s["id"]))
    return f"{t['top_done']}/{t['top_total']} decided"


# ---------------------------------------------------------------- commands

def cmd_status(a):
    store.ensure_home()
    cfg = store.load_config()
    rows = [s for s in store.list_sessions() if not s.get("bundle")]  # a prep's own documents show as the prep
    open_rows = [s for s in rows if s.get("state") not in ("done", "abandoned")]
    if a.compact:
        line = (f"prep: where={store.surface()} · {len(open_rows)} open session(s) · browser={cfg['browser']} · "
                f"after_answer={cfg['after_answer']}")
        if open_rows:
            s = open_rows[0]
            line += f" · latest: {s['id']} “{s['title']}” ({progress(s)})"
        elif rows:
            s = rows[0]
            line += f" · last: {s['id']} “{s['title']}” ({progress(s)}, {store.ago(s.get('updated'))})"
        print(line)
        return
    print(f"prep · data in {store.home()}")
    limit = store.wait_limit(cfg["timeout"])
    print(f"browser={cfg['browser']} · after_answer={cfg['after_answer']} · timeout={'none' if limit is None else f'{limit:.0f}s'}")
    if not rows:
        print("No sessions yet. Run /prep <file or text>.")
    for s in rows[:10]:
        print(f"  {s['id']:<44} {s.get('state', 'new'):<9} {progress(s):<34} {segments.preview(s['title'], 40)}")


def page_from_file(path: str, title=None) -> dict:
    """A page session for one file; its summary, or {"needs": "read-tool"} for a PDF no extractor could read."""
    src = Path(path).expanduser().resolve()
    html_file = page.html_source(src)
    if html_file is not None:
        return page.create_session(src, html_file.resolve(), title)
    res = extract.extract(src)
    if res.get("needs"):
        return {**res, "file": str(src)}
    if not res["text"].strip():
        raise store.PrepError(f"{src.name}: the text is empty")
    return text_page(res, res["text"], title or src.stem, str(src))


def new_bundle(a) -> None:
    """Several files in one prep, like Preview's sidebar."""
    docs = []
    for f in a.file:
        res = page_from_file(f)
        if res.get("needs"):
            raise store.PrepError(f"{Path(f).name}: no text could be read; start it on its own (`prep.py new --file`), "
                                  "then add it with `prep.py add`")
        docs.append(res)
    title = a.title or " + ".join(d["title"] for d in docs)[:60]
    sess = bundle.create(title, [d["session"] for d in docs])
    out({"session": sess["id"], "title": title, "mode": "bundle", "docs": [
        {"doc": n, "session": d["session"], "title": d["title"], "mode": "page", "format": d.get("format", "html"),
         "elements": d["elements"], **({"source": d["source"]} if d.get("source") else {})} for n, d in enumerate(docs, 1)],
        "next": "optional: cut each text document into sections (`prep.py segment --session <its session>`); "
                "then `prep.py ask --session S` shows them all in one window"})


def cmd_add(a):
    """Adds a document to a prep; a single-document prep becomes a prep of several."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if sess.get("bundle"):
        sess = store.load_session(sess["bundle"])
    res = page_from_file(a.file, a.title)
    if res.get("needs"):
        raise store.PrepError("no text could be read from this file")
    if not bundle.is_bundle(sess):
        if sess.get("mode") != "page":
            raise store.PrepError("only page reviews can hold several documents; move it to the page first (`prep.py page`)")
        sess = bundle.create(sess["title"], [sess["id"]])
    bundle.add(sess, res["session"])
    store.save_session(sess)
    out({"session": sess["id"], "mode": "bundle", "added": {"session": res["session"], "title": res["title"]},
         "docs": [{"doc": n, "session": c["id"], "title": c["title"]} for n, c in enumerate(bundle.children(sess), 1)]})


def new_page(a, src: Path, html_file: Path) -> None:
    """A designed HTML document (or the HTML a PDF was built from): review it as a page."""
    out(page.create_session(src, html_file, a.title))


def new_text_page(a, res: dict, text: str, title: str, source_file) -> None:
    out(text_page(res, text, title, source_file))


def text_page(res: dict, text: str, title: str, source_file) -> dict:
    """Any other document reviewed as a page: an email looks like an email, the rest like a clean document."""
    def prepare(d: Path) -> None:
        if res.get("figures") and source_file:
            jobs = [{"page": f["page"], "x": f["rect"][0], "y": f["rect"][1], "w": f["rect"][2], "h": f["rect"][3],
                     "scale": 2, "out": str(d / "figures" / f["name"])} for f in res["figures"]]
            (d / "figures").mkdir(parents=True, exist_ok=True)
            pdf_layout.render(Path(source_file), jobs)
    sess = textpage.create_session(text, res["format"], res["kind"], title, source_file, res["method"], prepare)
    src = page.load(sess["id"])
    return {"session": sess["id"], "title": title, "mode": "page", "format": res["format"], "source": str(store.source_path(sess["id"])),
            "elements": len(page.elements(src)), "words": segments.words(text),
            "next": "optional: cut it into sections (references/segmenting.md) with `prep.py segment`; then `prep.py ask`"}


def cmd_page(a):
    """Moves a section-by-section session to the page, keeping its sections."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if sess.get("mode") == "page":
        raise store.PrepError("this session is already a page")
    textpage.from_segments(sess, force=a.force)
    store.save_session(sess)
    out({"session": sid, "mode": "page", "elements": len(page.elements(page.load(sid))), "sections": len(sess["segments"])})


def cmd_new(a):
    store.ensure_home()
    if a.file and len(a.file) > 1:
        if a.segments:
            raise store.PrepError("several documents need the page; drop --segments")
        return new_bundle(a)
    a.file = a.file[0] if a.file else None
    if a.file and not a.segments:
        src = Path(a.file).expanduser().resolve()
        html_file = page.html_source(src)
        if html_file is not None:
            return new_page(a, src, html_file.resolve())
    res = {"method": "stdin", "format": "markdown" if a.markdown else "text", "kind": "md" if a.markdown else "txt"}
    source_file = None
    if a.file:
        res = extract.extract(Path(a.file))
        if res.get("needs"):
            out({**res, "file": str(Path(a.file).expanduser().resolve())})
            return
        text = res["text"]
        source_file = str(Path(a.file).expanduser().resolve())
    else:
        text = extract.normalize(read_text_arg(a))
        if a.source_file:
            source_file = str(Path(a.source_file).expanduser().resolve())
            res["method"] = "read-tool"
            res["kind"] = {".pdf": "pdf", ".docx": "docx", ".html": "html", ".htm": "html",
                           ".md": "md"}.get(Path(source_file).suffix.lower(), res["kind"])
    if not text.strip():
        raise store.PrepError("the text is empty")
    title = a.title or (Path(source_file).stem if source_file else segments.preview(text, 40))
    if not a.segments:
        return new_text_page(a, res, text, title, source_file)
    sid = store.new_session_id(title)
    d = store.session_dir(sid)
    store.write_text(store.source_path(sid), text)
    figures = 0
    if res.get("layout"):
        store.write_json(d / "layout.json", res["layout"])
    if res.get("figures") and source_file:
        jobs = [{"page": f["page"], "x": f["rect"][0], "y": f["rect"][1], "w": f["rect"][2], "h": f["rect"][3],
                 "scale": 2, "out": str(d / "figures" / f["name"])} for f in res["figures"]]
        (d / "figures").mkdir(parents=True, exist_ok=True)
        figures = len(pdf_layout.render(Path(source_file), jobs))
    sess = {"id": sid, "title": title, "source_file": source_file, "method": res["method"],
            "format": res["format"], "kind": res["kind"], "created": store.now_ts(), "state": "new",
            "segments": [], "output_base": None}
    store.save_session(sess)
    out({"session": sid, "title": title, "source": str(store.source_path(sid)), "method": res["method"],
         "format": res["format"], "figures": figures, "words": segments.words(text), "chars": len(text)})


def cmd_segment(a):
    sid = store.resolve_session(a.session)
    raw = store.load_session(sid)
    if raw.get("textpage"):
        text = store.load_source(sid)
        segs = textpage.cut(text, read_plan(a), markdown=raw.get("format") == "markdown")
        textpage.set_segments(raw, text, segs)
        store.save_session(raw)
        out({"session": sid, "mode": "page", "sections": [{"id": s["id"], "title": s["title"],
             "starts": segments.preview(text[s["start"]:s["end"]], 60)} for s in segs],
             "elements": len(page.elements(page.load(sid)))})
        return
    sess, source = load(a.session)
    if any(s["status"] != "pending" for s in sess["segments"]) and not a.force:
        raise store.PrepError("this session already has decisions; pass --force to cut it again and lose them")
    sess["segments"] = segments.cut(source, read_plan(a), markdown=sess.get("format") == "markdown")
    sess["state"] = "segmented"
    store.save_session(sess)
    out({"session": sess["id"], "segments": [
        {"id": s["id"], "title": s["title"], "words": segments.words(source[s["start"]:s["end"]]),
         "starts": segments.preview(source[s["start"]:s["end"]], 60)} for s in sess["segments"]]})


def cmd_split(a):
    sess, source = load(a.session)
    kids = segments.set_children(sess, source, a.seg, read_plan(a))
    _, text, _ = segments.find(sess, source, a.seg)
    store.save_session(sess)
    out({"seg": a.seg, "children": [{"id": c["id"], "title": c["title"],
                                     "starts": segments.preview(text[c["start"]:c["end"]], 60)} for c in kids]})


def cmd_rework(a):
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if sess.get("mode") != "page":
        raise store.PrepError("rework is for page sessions; segments use propose")
    if a.batch:
        items = read_plan(a)
        if not isinstance(items, list) or not items:
            raise store.PrepError('the batch must be a JSON list of {"el", "html"} or {"el", "none": true, "reply"}')
        done = []
        for item in items:
            try:
                res = page.rework(sess, str(item["el"]), None if item.get("none") else item.get("html"), item.get("reply"))
            except (store.PrepError, KeyError) as e:
                store.save_session(sess)
                raise store.PrepError(f"{item.get('el')}: {e} (the ones before it are saved: {', '.join(done) or 'none'})") from None
            done.append(str(item["el"]))
        store.save_session(sess)
        res = {"reworked": done, "left": res["left"], **({"sync": res["sync"]} if res.get("sync") else {})}
        if not res["left"]:
            res["next"] = "all comments are answered; run `prep.py ask --session S` to show the next round"
            if res.get("sync"):
                res["next"] = f"all comments are answered; first send the new round to the synced copy (`prep.py sync --session {sid}`, references/sync.md), then `prep.py ask --session S`"
        out(res)
        return
    if not a.el:
        raise store.PrepError("give --el ID, or --batch with a list on stdin")
    new = None if a.none else read_text_arg(a)
    res = page.rework(sess, a.el, new, a.reply)
    store.save_session(sess)
    if not res["left"]:
        res["next"] = "all comments are answered; run `prep.py ask --session S` to show the next round"
        if res.get("sync"):
            res["next"] = f"all comments are answered; first send the new round to the synced copy (`prep.py sync --session {sid}`, references/sync.md), then `prep.py ask --session S`"
    out(res)


def cmd_ask(a):
    sid = store.resolve_session(a.session)
    out(window.ask(sid, seg_id=a.seg, timeout=a.timeout))


def cmd_next(a):
    sess, source = load(a.session)
    if not sess["segments"]:
        raise store.PrepError("this session has no segments yet; run `prep.py segment` first")
    target = segments.next_target(sess, source)
    if target is None:
        out({"status": "done", "tally": segments.tally(sess, source)})
        return
    seg, text, path, kind = target
    q = segments.question(sess, source, seg, text, path, kind)
    q.pop("sentences", None)
    if kind == "needs-proposal":
        q["request"] = seg["request"]
    out({"status": kind, **q})


def cmd_show(a):
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if bundle.is_bundle(sess):
        out({"session": sid, "title": sess["title"], "mode": "bundle", "state": sess.get("state"), "tally": bundle.tally(sess),
             "docs": [{"doc": n, "session": c["id"], "title": c["title"], "what": bundle.what(c), "state": c.get("state"),
                       "tally": page.tally(c), "requests": c["page"]["requests"]} for n, c in enumerate(bundle.children(sess), 1)]})
        return
    if sess.get("mode") == "page":
        src = page.load(sid)
        if a.el:
            out({"el": a.el, "html": page.outer(src, a.el)})
            return
        out({"session": sid, "title": sess["title"], "mode": "page", "state": sess.get("state"),
             "tally": page.tally(sess), "requests": sess["page"]["requests"], "outline": page.outline(sess, src)})
        return
    sess, source = load(a.session)
    if a.seg:
        seg, text, path = segments.find(sess, source, a.seg)
        out({"seg": seg["id"], "title": seg["title"], "brief": seg["brief"], "status": seg["status"],
             "text": text, "request": seg["request"], "proposal": seg["proposal"], "final": seg["final"],
             "children": [c["id"] for c in seg["children"]]})
        return
    out({"session": sess["id"], "title": sess["title"], "state": sess.get("state"),
         "tally": segments.tally(sess, source) if sess["segments"] else None,
         "outline": segments.outline(sess, source)})


def cmd_decide(a):
    sess, source = load(a.session)
    res = segments.decide(sess, source, a.seg, a.action, a.instruction)
    store.save_session(sess)
    out(res)


def cmd_propose(a):
    sess, source = load(a.session)
    res = segments.propose(sess, source, a.seg, read_text_arg(a))
    store.save_session(sess)
    out(res)


def cmd_assemble(a):
    sid = store.resolve_session(a.session)
    if bundle.is_bundle(store.load_session(sid)):
        sess = store.load_session(sid)
        res = bundle.assemble(sess, copy=not a.no_copy)
        store.save_session(sess)
        host.release([sid] + sess["docs"])
        out(res)
        return
    if store.load_session(sid).get("mode") == "page":
        return assemble_page(a, sid)
    sess, source = load(a.session)
    text = segments.assemble(sess, source)
    d = store.session_dir(sess["id"])
    store.write_text(d / "changes.md", segments.changes_md(sess, source))
    res = output.write(sess, text, out=a.out, copy=not a.no_copy)
    t = segments.tally(sess, source)
    sess["state"] = "done" if t["undecided"] == 0 else sess.get("state")
    store.save_session(sess)
    res.update(changes=str(d / "changes.md"), tally=t, words_before=segments.words(source),
               words_after=segments.words(text))
    if len(text) <= INLINE_OUTPUT:
        res["text"] = text
    out(res)


def assemble_page(a, sid: str) -> None:
    sess = store.load_session(sid)
    res = page.assemble_session(sess, out=a.out, copy=not a.no_copy)
    store.save_session(sess)
    host.release([sid])
    if res.get("sync"):
        res["next"] = f"the document is synced: send the final version there too (`prep.py sync --session {sid}`, references/sync.md)"
    out(res)


def cmd_update(a):
    """A new version of the whole document, built at its source, taken into the same review."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if sess.get("mode") != "page":
        raise store.PrepError("update is for one document's page; in a prep of several, use that document's own session")
    f = Path(a.file).expanduser().resolve() if a.file else Path(sess.get("html_file") or "")
    if not f.is_file():
        raise store.PrepError(f"no file to take the new version from: {f}")
    res = page.update(sess, f.read_text(encoding="utf-8", errors="replace"), a.reply, f if a.file else None, force=a.force)
    store.save_session(sess)
    res["next"] = f"`prep.py ask --session {sess.get('bundle') or sid}` shows it again, in its own place in the window"
    out(res)


def cmd_suggest(a):
    """Claude's suggestions for parts that lean on what was turned off; the next round shows them."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if sess.get("mode") != "page":
        raise store.PrepError("suggest is for one document's page; in a prep of several, use that document's own session")
    res = page.suggest(sess, read_plan(a))
    store.save_session(sess)
    res["next"] = f"`prep.py ask --session {sess.get('bundle') or sid}` shows them in the next round"
    out(res)


def cmd_host(a):
    """The shared prep window's server; `ask` starts it in the background when it isn't running."""
    store.ensure_home()
    raise SystemExit(host.serve())


def cmd_list(a):
    """Sessions, most recent first, as a picker shows them (like Claude Code's --resume)."""
    store.ensure_home()
    rows = [s for s in (store.find_sessions(a.search) if a.search else store.list_sessions()) if not s.get("bundle")]
    for r in rows:  # a prep of several documents was last touched when any of its documents was
        if bundle.is_bundle(r):
            r["updated"] = max([r.get("updated", 0)] + [c.get("updated", 0) for c in bundle.children(r)])
    rows.sort(key=lambda r: r.get("updated", 0), reverse=True)
    label = {"done": "finished", "abandoned": "stopped"}
    out([{"session": s["id"], "title": s["title"], "what": what(s), "state": label.get(s.get("state"), "open"),
          "progress": progress(s), "updated": store.ago(s.get("updated")),
          "source": Path(s["source_file"]).name if s.get("source_file") else "pasted text"}
         for s in rows[: a.limit]])


def cmd_reopen(a):
    """A finished or stopped page goes back into review."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if bundle.is_bundle(sess):
        rnd = bundle.reopen(sess)
        store.save_session(sess)
        out({"session": sid, "reopened": True, "round": rnd,
             "next": "`prep.py ask` shows every document again; assembling again replaces the files they wrote before"})
        return
    if sess.get("mode") != "page":
        raise store.PrepError("a section-by-section session can't be reopened"
                              + (f"; its result is {sess['output_base']}.*" if sess.get("output_base") else ""))
    if sess.get("state") not in ("done", "abandoned"):
        out({"session": sid, "state": sess.get("state"), "reopened": False, "next": "it is still open: `prep.py ask`"})
        return
    p = sess["page"]
    if sess["state"] == "done" and not p["requests"]:
        p["round"] += 1  # a new round on the result; an abandoned round just goes on
    sess["state"] = "reviewing"
    store.save_session(sess)
    out({"session": sid, "reopened": True, "round": p["round"],
         "next": "`prep.py ask` shows it again; assembling again replaces the files it wrote before"})


def cmd_sync(a):
    """A sync's to-do: where, why, the files ready to send, the replies to post, and from where to look for comments."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    if sess.get("mode") != "page":
        raise store.PrepError("sync is for one document's page; in a prep of several, use that document's own session")
    res = sync.plan(sess)
    res["next"] = ("do it with your connections (references/sync.md), then record what you did: `prep.py synced --session "
                   f"{sid}` with {{\"pushed\": …, \"comments\": […], \"replied\": […]}} on stdin; then `prep.py ask` again")
    out(res)


def cmd_synced(a):
    """What a sync did: the version sent there (its link), the comments read from there, the replies posted."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    got = read_plan(a)
    if not isinstance(got, dict):
        raise store.PrepError('give a JSON object: {"pushed": {"round", "url", "id", "name"}, "comments": [...], "replied": [n, ...]}')
    res = sync.record(sess, got)
    res["next"] = f"`prep.py ask --session {sess.get('bundle') or sid}` shows them in the window"
    out(res)


def cmd_match(a):
    """The requests that make the Google copy look like the page, from a read of it as it is now (saved to a file)."""
    sid = store.resolve_session(a.session)
    sess = store.load_session(sid)
    f = Path(a.read).expanduser()
    if not f.is_file():
        raise store.PrepError(f"no file {f}: save the read of the Google file there first")
    read = google.unwrap(f.read_text(encoding="utf-8", errors="replace"))
    if not isinstance(read, dict):
        raise store.PrepError("that file doesn't hold a read of a Google Doc, Sheet or Slides deck")
    kind = google.what(read)
    lk = store.read_json(store.session_dir(sid) / "sync" / "look.json") or look.capture(sess, sync._current(sess))
    if lk is None:
        raise store.PrepError("no Chrome, Chromium, Brave or Edge to measure the page's look in")
    data = sync.load(sid)
    if kind == "docs":
        res = google.docs_match(lk, read, a.tab)
        api = "update_doc"
    elif kind == "sheets":
        res = google.sheet_match(lk, read)
        api = "update_spreadsheet"
    else:
        res = google.deck_match(lk, read, changed=data.get("deck_changed"))
        api = "update_presentation"
    res["session"] = sid
    req = store.session_dir(sid) / "sync" / "requests.json"
    store.write_text(req, json.dumps(res["requests"], ensure_ascii=False, separators=(",", ":")))
    res["requests_file"] = str(req)
    if req.stat().st_size > MATCH_INLINE:
        res["requests"] = f"{len(res['requests'])} requests, in requests_file"
    guard = ' with writeControl {"requiredRevisionId": revisionId}' if kind != "sheets" else ""
    res["next"] = ("nothing to change: it looks like the page" if not res["fixes"] else
                   f"send the requests as they are, in one {api} call{guard}; then read it again and run match once more"
                   + (" to check" if kind == "docs" else ""))
    out(res)


def cmd_comments(a):
    """The comments in a Word, Excel or PowerPoint file (a Google Docs, Sheets or Slides export too), as synced takes them."""
    f = Path(a.file).expanduser()
    if not f.is_file():
        raise store.PrepError(f"no file {f}")
    out({"comments": officecomments.read(f), "full": True})


def cmd_places(a):
    """The connections this Claude has, for where a finished document can go: a JSON object on stdin."""
    store.ensure_home()
    if a.show:
        out({"places": places.load()})
        return
    out(places.save(read_plan(a)))


def cmd_config(a):
    store.ensure_home()
    if a.action == "show":
        out(store.load_config())
    elif a.action == "get":
        out(store.load_config().get(a.name))
    elif a.action == "set":
        if a.name is None or a.value is None:
            raise store.PrepError("usage: config set <name> <value>")
        out(store.set_config(a.name, a.value))


def cmd_forget(a):
    if not a.yes:
        raise store.PrepError("forget deletes data; rerun with --yes after the user confirms")
    if a.all:
        shutil.rmtree(store.sessions_dir(), ignore_errors=True)
        out({"forgot": "all"})
        return
    if not a.session:
        raise store.PrepError("give --session ID or --all")
    d = store.session_dir(a.session)
    if not d.exists():
        raise store.PrepError(f"no session {a.session!r}")
    sess = store.read_json(d / "session.json") or {}
    for child in sess.get("docs", []) if sess.get("mode") == "bundle" else []:  # a prep's documents go with it
        shutil.rmtree(store.session_dir(child), ignore_errors=True)
    shutil.rmtree(d)
    out({"forgot": a.session})


# ---------------------------------------------------------------- parser

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="prep", description="Prep: segment a text and decide piece by piece")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status"); s.add_argument("--compact", action="store_true"); s.set_defaults(fn=cmd_status)
    s = sub.add_parser("new"); s.add_argument("--title"); s.add_argument("--text")
    s.add_argument("--file", action="append", help="the document; give it several times for a prep of several documents")
    s.add_argument("--source-file", help="the original file, when its text comes in on stdin (e.g. a PDF read with the Read tool)")
    s.add_argument("--markdown", action="store_true", help="the text on stdin is Markdown: keep and render its formatting")
    s.add_argument("--segments", action="store_true",
                   help="go section by section in separate windows instead of reviewing the whole page")
    s.set_defaults(fn=cmd_new)
    s = sub.add_parser("segment"); s.add_argument("--session"); s.add_argument("--file"); s.add_argument("--text")
    s.add_argument("--force", action="store_true"); s.set_defaults(fn=cmd_segment)
    s = sub.add_parser("page"); s.add_argument("--session"); s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_page)
    s = sub.add_parser("split"); s.add_argument("--session"); s.add_argument("--seg", required=True)
    s.add_argument("--file"); s.add_argument("--text"); s.set_defaults(fn=cmd_split)

    s = sub.add_parser("ask"); s.add_argument("--session"); s.add_argument("--seg")
    s.add_argument("--timeout", help="seconds to wait, or none: as long as the window is open (the default)")
    s.set_defaults(fn=cmd_ask)
    s = sub.add_parser("next"); s.add_argument("--session"); s.set_defaults(fn=cmd_next)
    s = sub.add_parser("show"); s.add_argument("--session"); s.add_argument("--seg"); s.add_argument("--el")
    s.set_defaults(fn=cmd_show)
    s = sub.add_parser("decide"); s.add_argument("--session"); s.add_argument("--seg", required=True)
    s.add_argument("--action", required=True, choices=["keep", "drop", "split", "modify", "accept", "original", "reset"])
    s.add_argument("--instruction"); s.set_defaults(fn=cmd_decide)
    s = sub.add_parser("propose"); s.add_argument("--session"); s.add_argument("--seg", required=True)
    s.add_argument("--file"); s.add_argument("--text"); s.set_defaults(fn=cmd_propose)
    s = sub.add_parser("rework"); s.add_argument("--session"); s.add_argument("--el")
    s.add_argument("--batch", action="store_true", help='several parts at once: a JSON list of {"el", "html", "reply"} on stdin')
    s.add_argument("--file"); s.add_argument("--text"); s.add_argument("--reply", help="a short line for the user about this change")
    s.add_argument("--none", action="store_true", help="leave the element as it is (needs --reply)")
    s.set_defaults(fn=cmd_rework)
    s = sub.add_parser("update", help="a new version of the whole document, built at its source, into the same review")
    s.add_argument("--session"); s.add_argument("--file", help="the rebuilt HTML (default: the one the page came from)")
    s.add_argument("--reply", help="one line for the user about the change"); s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_update)
    s = sub.add_parser("suggest", help='suggestions for parts that lean on what was turned off: a JSON list of {"id", "text", "because"} on stdin')
    s.add_argument("--session"); s.add_argument("--file"); s.add_argument("--text"); s.set_defaults(fn=cmd_suggest)
    s = sub.add_parser("assemble"); s.add_argument("--session"); s.add_argument("--out")
    s.add_argument("--no-copy", action="store_true", help="don't write <name>.prepped.* next to the input file")
    s.set_defaults(fn=cmd_assemble)

    s = sub.add_parser("list"); s.add_argument("--limit", type=int, default=20)
    s.add_argument("--search", help="an id, an id prefix, or words from the title"); s.set_defaults(fn=cmd_list)
    s = sub.add_parser("reopen"); s.add_argument("--session"); s.set_defaults(fn=cmd_reopen)
    s = sub.add_parser("host", help=argparse.SUPPRESS); s.set_defaults(fn=cmd_host)
    s = sub.add_parser("add"); s.add_argument("--session"); s.add_argument("--file", required=True); s.add_argument("--title")
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("sync", help="what a sync of this document has to do: files to send, replies to post")
    s.add_argument("--session"); s.set_defaults(fn=cmd_sync)
    s = sub.add_parser("synced", help="what a sync did, as JSON on stdin: pushed, comments, replied")
    s.add_argument("--session"); s.add_argument("--file"); s.add_argument("--text"); s.set_defaults(fn=cmd_synced)
    s = sub.add_parser("match", help="the requests that make the Google copy look like the page, from a read of it saved to a file")
    s.add_argument("--session"); s.add_argument("--read", required=True); s.add_argument("--tab"); s.set_defaults(fn=cmd_match)
    s = sub.add_parser("comments", help="the comments in a .docx, .xlsx or .pptx file, as synced takes them")
    s.add_argument("--file", required=True); s.set_defaults(fn=cmd_comments)
    s = sub.add_parser("places", help='the connections this Claude has, as JSON on stdin: {"gmail": "on", "drive": "signin", …}')
    s.add_argument("--show", action="store_true"); s.add_argument("--file"); s.add_argument("--text"); s.set_defaults(fn=cmd_places)
    s = sub.add_parser("config"); s.add_argument("action", choices=["show", "get", "set"])
    s.add_argument("name", nargs="?"); s.add_argument("value", nargs="?"); s.set_defaults(fn=cmd_config)
    s = sub.add_parser("forget"); s.add_argument("--session"); s.add_argument("--all", action="store_true")
    s.add_argument("--yes", action="store_true"); s.set_defaults(fn=cmd_forget)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.fn(args)
        return 0
    except store.PrepError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
