"""The segment tree: cutting a text into segments, recording decisions, and
putting the kept and changed parts back together.

A segment's text is always a slice of its parent's text (the source text for
top-level segments). Segments are cut at "starts_with" anchors, so each one
runs to where the next begins and nothing between them can get lost.
"""

from __future__ import annotations

import difflib
import re
from typing import Iterator, List, Optional, Tuple

from .store import PrepError

STATUSES = ("pending", "keep", "drop", "split", "split-requested", "modify-requested", "proposed", "modified")

# English and Hungarian abbreviations a full stop does not end a sentence after
ABBR = {
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "inc", "ltd", "co", "corp", "no",
    "fig", "approx", "dept", "est", "ref", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
    "sept", "oct", "nov", "dec",
    "pl", "stb", "ill", "kb", "ifj", "id", "özv", "ún", "vö", "ld", "kft", "bt", "zrt", "nyrt", "tel",
    "sz", "hrsz", "cca", "ford", "szerk", "uo",
}
_END = re.compile(r"([.!?…]+)([\"'”’»)\]]*)(\s+)")
# Markdown block markers: they belong to the block, never to a sentence or a gap's whitespace
_MARKER = re.compile(r"^[ \t]*(#{1,6}[ \t]+|[-*+][ \t]+|\d{1,3}[.)][ \t]+|>[ \t]?)+")
_GAP_MARK = re.compile(r"(#{1,6}[ \t]+|[-*+][ \t]+|\d{1,3}[.)][ \t]+|>[ \t]?|\|[ \t]*)+$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
_OPENERS = "\"'“„‘«([-–—•*"
_TOK = re.compile(r"\s+|\w+|[^\w\s]")


def words(text: str) -> int:
    return len(re.findall(r"\w+", text))


def preview(text: str, n: int = 80) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= n else flat[: n - 1].rstrip() + "…"


def new_segment(seg_id: str, title: str, brief: str, start: int, end: int,
                origin: str = "plan", status: str = "pending") -> dict:
    return {"id": seg_id, "title": title, "brief": brief, "start": start, "end": end,
            "status": status, "origin": origin, "request": None, "proposal": None,
            "final": None, "children": []}


# ---------------------------------------------------------------- cutting

def _anchor_re(anchor: str):
    parts = anchor.split()
    if not parts:
        raise PrepError("a segment has an empty starts_with")
    return re.compile(r"\s+".join(re.escape(p) for p in parts))


def _block_start(text: str, s: int, top: bool, where: str) -> int:
    """Keep Markdown intact: a cut snaps back over the line's block markers
    (`## `, `- `, `1. `, `> `, `| `); a top-level cut must start a line and may
    not fall between the rows of a table; no cut may fall inside a table row."""
    line_start = text.rfind("\n", 0, s) + 1
    line_end = text.find("\n", s)
    line = text[line_start: line_end if line_end >= 0 else len(text)]
    if s != line_start and re.fullmatch(r"[ \t]*(#{1,6}[ \t]+|[-*+][ \t]+|\d{1,3}[.)][ \t]+|>[ \t]?|\|[ \t]*|\*{1,2})*",
                                        text[line_start:s]):
        s = line_start
    if line.lstrip().startswith("|") and s != line_start:
        raise PrepError(f"{where}: cuts through a table row; start it at the beginning of a row")
    if top and s != line_start:
        raise PrepError(f"{where}: starts in the middle of a line; to keep the formatting, start segments where "
                        "a heading, paragraph, list item or table begins")
    if top and line.lstrip().startswith("|") and line_start > 0:
        prev_line = text[text.rfind("\n", 0, line_start - 1) + 1: line_start - 1]
        if prev_line.lstrip().startswith("|"):
            raise PrepError(f"{where}: cuts a table in two; keep the whole table in one segment "
                            "(split it into rows later with Drop partly)")
    return s


def cut(text: str, plan, prefix: str = "", markdown: bool = False) -> List[dict]:
    """Cut `text` by a plan: [{title, brief, starts_with}, ...] in document
    order. starts_with is the segment's first few words, verbatim; runs of
    whitespace match any whitespace. In Markdown, cuts follow the blocks."""
    entries = plan.get("segments") if isinstance(plan, dict) else plan
    if not isinstance(entries, list) or not entries:
        raise PrepError('the plan must be a JSON list of {"title", "brief", "starts_with"}')
    starts: List[int] = []
    pos = 0
    for i, e in enumerate(entries, 1):
        if not isinstance(e, dict) or not isinstance(e.get("starts_with"), str) or not e.get("title"):
            raise PrepError(f"segment {i} needs a title and a starts_with")
        rx = _anchor_re(e["starts_with"])
        m = rx.search(text, pos)
        if not m:
            if rx.search(text):
                raise PrepError(f"segment {i} ({e['title']}): its starts_with only appears before segment "
                                f"{i - 1}'s start; list segments in document order, or give a longer starts_with")
            raise PrepError(f"segment {i} ({e['title']}): starts_with {e['starts_with']!r} is not in the text; "
                            "copy the segment's first words verbatim")
        start = m.start()
        if markdown:
            start = _block_start(text, start, top=not prefix, where=f"segment {i} ({e['title']})")
            if starts and start <= starts[-1]:
                raise PrepError(f"segment {i} ({e['title']}) starts on the same line as segment {i - 1}")
        starts.append(start)
        pos = m.end()
    lead = text[: starts[0]]
    if lead.strip():
        raise PrepError(f"text before the first segment would be lost: {preview(lead)!r}; "
                        "start the first segment at the very beginning")
    segs = []
    for i, (e, s) in enumerate(zip(entries, starts)):
        stop = starts[i + 1] if i + 1 < len(starts) else len(text)
        end = s + len(text[s:stop].rstrip())
        segs.append(new_segment(f"{prefix}{i + 1}", str(e["title"]).strip(), str(e.get("brief") or "").strip(), s, end))
    return segs


def sentences(text: str) -> List[List[int]]:
    """[start, end] spans of the sentences in `text`; a line break always
    ends one, so bullets and headings stay separate."""
    spans: List[List[int]] = []

    def add(s: int, e: int) -> None:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            spans.append([s, e])

    for m in re.finditer(r"[^\n]+", text):
        ls, line = m.start(), m.group()
        if _TABLE_SEP.match(line):
            continue
        if line.lstrip().startswith("|"):
            add(ls, ls + len(line))
            continue
        mk = _MARKER.match(line)
        cur = mk.end() if mk else 0
        for b in _END.finditer(line):
            nxt = line[b.end(): b.end() + 1]
            if not nxt or not (nxt.isupper() or nxt.isdigit() or nxt in _OPENERS):
                continue
            head = line[cur: b.start()].strip()
            if not head or head.isdigit():  # "1. Intro" list numbers
                continue
            if b.group(1) == ".":
                w = re.search(r"(\w+)$", line[: b.start()])
                w = w.group(1) if w else ""
                if w.lower() in ABBR or (len(w) == 1 and w.isalpha()):
                    continue
            add(ls + cur, ls + b.end())
            cur = b.end()
        add(ls + cur, ls + len(line))
    return spans


def _tiny(s: str) -> bool:
    return not s.strip() or (len(_TOK.findall(s)) <= 3 and len(s.strip()) <= 3)


def word_diff(a: str, b: str) -> List[List[str]]:
    """[[op, text], ...] with op in eq/del/ins; eq+del rebuilds a, eq+ins b.
    A tiny unchanged run between two changes (a space, "a") joins them, so a
    rewritten phrase reads as one deletion and one insertion, not confetti."""
    ta, tb = _TOK.findall(a), _TOK.findall(b)
    groups = [["eq" if tag == "equal" else "chg", "".join(ta[i1:i2]), "".join(tb[j1:j2])]
              for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes()]
    merged: List[List[str]] = []
    for i, g in enumerate(groups):
        if (g[0] == "eq" and 0 < i < len(groups) - 1 and groups[i - 1][0] == groups[i + 1][0] == "chg"
                and _tiny(g[1])):
            g = ["chg", g[1], g[2]]
        if merged and merged[-1][0] == g[0] == "chg":
            merged[-1][1] += g[1]
            merged[-1][2] += g[2]
        else:
            merged.append(list(g))
    ops: List[List[str]] = []
    for kind, old, new in merged:
        if kind == "eq":
            ops.append(["eq", old])
            continue
        if old:
            ops.append(["del", old])
        if new:
            ops.append(["ins", new])
    return ops


# ---------------------------------------------------------------- the tree

def walk(segs: List[dict], parent_text: str, path: Tuple[dict, ...] = ()) -> Iterator[Tuple[dict, str, Tuple[dict, ...]]]:
    """Depth-first, parents before children: (segment, its text, ancestors)."""
    for seg in segs:
        text = parent_text[seg["start"]: seg["end"]]
        yield seg, text, path
        if seg["status"] == "split":
            yield from walk(seg["children"], text, path + (seg,))


def find(sess: dict, source: str, seg_id: str) -> Tuple[dict, str, Tuple[dict, ...]]:
    for seg, text, path in walk(sess["segments"], source):
        if seg["id"] == seg_id:
            return seg, text, path
    raise PrepError(f"no segment {seg_id!r} in this session")


def locate(sess: dict, seg_id: str) -> Tuple[int, int]:
    """A segment's [start, end) in the source text."""
    def rec(segs, base):
        for seg in segs:
            start = base + seg["start"]
            if seg["id"] == seg_id:
                return start, base + seg["end"]
            if seg["children"]:
                hit = rec(seg["children"], start)
                if hit:
                    return hit
        return None
    hit = rec(sess["segments"], 0)
    if hit is None:
        raise PrepError(f"no segment {seg_id!r} in this session")
    return hit


def reset(seg: dict) -> None:
    seg.update(status="pending", request=None, proposal=None, final=None, children=[])


def resolved(seg: dict) -> bool:
    if seg["status"] == "split":
        return bool(seg["children"]) and all(resolved(c) for c in seg["children"])
    return seg["status"] in ("keep", "drop", "modified")


def next_target(sess: dict, source: str):
    """The first segment that needs the user or Claude, with what it needs:
    ask, review, needs-proposal or needs-split. None when all are decided."""
    kinds = {"pending": "ask", "proposed": "review",
             "modify-requested": "needs-proposal", "split-requested": "needs-split"}
    for seg, text, path in walk(sess["segments"], source):
        if seg["status"] in kinds:
            return seg, text, path, kinds[seg["status"]]
    return None


def _answered_before(sess: dict, source: str, seg_id: str) -> Optional[dict]:
    """The last segment the user answered before `seg_id`, for Back.
    Sentence children were never asked, so their parent counts instead."""
    last = None
    for seg, _, _ in walk(sess["segments"], source):
        if seg["id"] == seg_id:
            return last
        if seg["origin"] != "sentences" and seg["status"] in ("keep", "drop", "modified", "split"):
            last = seg
    return last


def question(sess: dict, source: str, seg: dict, text: str, path: Tuple[dict, ...], kind: str) -> dict:
    top = sess["segments"]
    head = path[0] if path else seg
    siblings = path[-1]["children"] if path else top
    q = {
        "session": sess["id"], "doc_title": sess["title"], "seg": seg["id"], "title": seg["title"],
        "brief": seg["brief"], "mode": kind, "text": text, "words": words(text),
        "position": {"index": top.index(head) + 1, "total": len(top)},
        "sub": {"index": siblings.index(seg) + 1, "total": len(siblings)} if path else None,
        "path": [{"id": p["id"], "title": p["title"]} for p in path],
        "can_go_back": _answered_before(sess, source, seg["id"]) is not None,
    }
    if kind == "ask":
        q["sentences"] = sentences(text)
    elif kind == "review":
        q["proposal"] = seg["proposal"]
        q["diff"] = word_diff(text, seg["proposal"])
        req = seg.get("request") or {}
        q["request"] = {"on": req.get("on"), "instruction": req.get("instruction"), "edits": req.get("edits") or []}
    return q


def set_children(sess: dict, source: str, seg_id: str, plan) -> List[dict]:
    seg, text, _ = find(sess, source, seg_id)
    if seg["status"] not in ("pending", "split-requested"):
        raise PrepError(f"segment {seg_id} is {seg['status']}; only a pending segment can be split")
    children = cut(text, plan, prefix=f"{seg_id}.", markdown=sess.get("format") == "markdown")
    if len(children) < 2:
        raise PrepError("a split needs at least two pieces")
    seg.update(status="split", children=children)
    return children


# ---------------------------------------------------------------- answers

def _edits(raw, base: str) -> List[dict]:
    out = []
    for e in raw or []:
        try:
            s, t = int(e["start"]), int(e["end"])
        except (KeyError, TypeError, ValueError):
            raise PrepError("each selection needs a start and an end") from None
        instruction = str(e.get("instruction") or "").strip()
        if not 0 <= s < t <= len(base):
            raise PrepError(f"selection {s}-{t} is outside the text")
        if not instruction:
            raise PrepError("each selection needs an instruction")
        if e.get("text") is not None and e["text"] != base[s:t]:
            raise PrepError("a selection no longer matches the text; select it again")
        out.append({"start": s, "end": t, "text": base[s:t], "instruction": instruction})
    out.sort(key=lambda x: x["start"])
    for a, b in zip(out, out[1:]):
        if b["start"] < a["end"]:
            raise PrepError("two selections overlap; merge them into one")
    return out


def apply_answer(sess: dict, source: str, seg_id: str, ans: dict) -> dict:
    """Record one answer from the question window (or the chat fallback) and
    return what Claude needs to know about it."""
    seg, text, _ = find(sess, source, seg_id)
    action = ans.get("action")
    st = seg["status"]
    allowed = {"pending": ("keep", "drop", "partial", "split", "modify", "back"),
               "proposed": ("accept", "original", "drop", "modify", "back")}.get(st, ())
    if action not in allowed:
        if not allowed:
            raise PrepError(f"segment {seg_id} is {st}; there is nothing to answer")
        raise PrepError(f"{action!r} is not an answer here; use one of {', '.join(allowed)}")
    res = {"seg": seg_id, "title": seg["title"], "action": action}

    if action in ("keep", "original"):
        seg["status"] = "keep"
    elif action == "drop":
        seg["status"] = "drop"
    elif action == "accept":
        seg.update(status="modified", final=seg["proposal"])
    elif action == "split":
        seg["status"] = "split-requested"
        res["text"] = text
    elif action == "partial":
        spans = sentences(text)
        try:
            drop = sorted({int(i) for i in ans.get("drop") or []})
        except (TypeError, ValueError):
            raise PrepError("drop must be a list of sentence numbers") from None
        if any(not 0 <= i < len(spans) for i in drop):
            raise PrepError("a struck sentence is out of range")
        if not drop:
            seg["status"] = "keep"
        elif len(drop) == len(spans):
            seg["status"] = "drop"
        else:
            seg["children"] = [new_segment(f"{seg_id}.{i + 1}", f"Sentence {i + 1}", "", s, e, origin="sentences",
                                           status="drop" if i in drop else "keep")
                               for i, (s, e) in enumerate(spans)]
            seg["status"] = "split"
        res["dropped"] = [text[spans[i][0]: spans[i][1]] for i in drop]
        res["kept_sentences"] = len(spans) - len(drop)
    elif action == "modify":
        on = "proposal" if st == "proposed" else "original"
        base = seg["proposal"] if on == "proposal" else text
        instruction = str(ans.get("instruction") or "").strip() or None
        edits = _edits(ans.get("edits"), base)
        if not instruction and not edits:
            raise PrepError("say how it should change, or select the parts to change")
        seg["request"] = {"on": on, "text": base, "instruction": instruction, "edits": edits}
        seg["status"] = "modify-requested"
        res["request"] = seg["request"]
    elif action == "back":
        prev = _answered_before(sess, source, seg_id)
        if prev is None:
            raise PrepError("there is nothing to go back to")
        reset(prev)
        res["reset"] = prev["id"]
    return res


def decide(sess: dict, source: str, seg_id: str, action: str, instruction: Optional[str] = None) -> dict:
    """The chat fallback's answers, in the same words as the window's."""
    seg, _, _ = find(sess, source, seg_id)
    if action == "reset":
        reset(seg)
        return {"seg": seg_id, "action": "reset"}
    if action == "keep" and seg["status"] == "proposed":
        action = "original"
    return apply_answer(sess, source, seg_id, {"action": action, "instruction": instruction})


def _outside_unchanged(base: str, edits: List[dict], new: str) -> bool:
    pattern, prev = "", 0
    for e in edits:
        pattern += re.escape(base[prev: e["start"]]) + "(.*?)"
        prev = e["end"]
    pattern += re.escape(base[prev:])
    return re.fullmatch(pattern, new, re.S) is not None


def propose(sess: dict, source: str, seg_id: str, new_text: str) -> dict:
    seg, _, _ = find(sess, source, seg_id)
    if seg["status"] not in ("modify-requested", "proposed"):
        raise PrepError(f"segment {seg_id} is {seg['status']}; nobody asked to modify it")
    req = seg["request"] or {}
    new_text = new_text.strip()
    if not new_text:
        raise PrepError("the proposal is empty; to remove the segment, drop it instead")
    warnings = []
    if req.get("edits") and not req.get("instruction") and not _outside_unchanged(req["text"], req["edits"], new_text):
        warnings.append("text outside the selected parts changed; only the selections were meant to change")
    if new_text == req.get("text"):
        warnings.append("the proposal is identical to the text it was meant to change")
    seg.update(status="proposed", proposal=new_text)
    diff = word_diff(req.get("text") or "", new_text)
    return {"seg": seg_id, "status": "proposed", "warnings": warnings,
            "words_removed": sum(words(t) for op, t in diff if op == "del"),
            "words_added": sum(words(t) for op, t in diff if op == "ins")}


# ---------------------------------------------------------------- assembly

def render(seg: dict, text: str) -> Optional[str]:
    st = seg["status"]
    if st == "drop":
        return None
    if st == "modified":
        return seg["final"]
    if st == "split":
        return join(seg["children"], text)
    return text  # keep, or not decided yet


def _split_gap(gap: str) -> Tuple[str, str]:
    """(whitespace, marker): the Markdown marker that opens the next piece's block."""
    tail = gap.rfind("\n") + 1
    m = _GAP_MARK.search(gap, tail)
    return (gap[: m.start()], gap[m.start():]) if m else (gap, "")


def join(children: List[dict], text: str) -> Optional[str]:
    """Kept pieces in order. Each one keeps its own block marker (`- `, `## `).
    Across a dropped run it takes the stronger of the two separators around
    the run (the one with more line breaks), so paragraphs and blocks never
    merge and a dropped run takes its own separators and markers with it."""
    if not children:
        return text
    out: List[str] = []
    pending: Optional[str] = None  # whitespace after the last kept piece, while a dropped run lasts
    prev_end = 0
    for c in children:
        ws, mark = _split_gap(text[prev_end: c["start"]])
        prev_end = c["end"]
        piece = render(c, text[c["start"]: c["end"]])
        if piece is None:
            if pending is None:
                pending = ws
            continue
        if pending is not None and (not out or pending.count("\n") >= ws.count("\n")):
            ws = pending  # before the first kept piece, the document's own leading whitespace
        out.append(ws + mark + piece)
        pending = None
    if not out:
        return None
    return "".join(out) + text[children[-1]["end"]:]


def assemble(sess: dict, source: str) -> str:
    return join(sess["segments"], source) or ""


def tally(sess: dict, source: str) -> dict:
    t = {"keep": 0, "drop": 0, "modified": 0, "partly": 0, "undecided": 0}
    for seg, _, _ in walk(sess["segments"], source):
        st = seg["status"]
        if st == "split":
            t["partly"] += 1
        elif st in t:
            t[st] += 1
        else:
            t["undecided"] += 1
    t["top_done"] = sum(1 for s in sess["segments"] if resolved(s))
    t["top_total"] = len(sess["segments"])
    return t


def outline(sess: dict, source: str) -> List[dict]:
    return [{"id": seg["id"], "title": seg["title"], "status": seg["status"], "depth": len(path),
             "words": words(text), "starts": preview(text, 50)}
            for seg, text, path in walk(sess["segments"], source)]


def changes_md(sess: dict, source: str) -> str:
    t = tally(sess, source)
    dropped, modified, partly, undecided = [], [], [], []
    for seg, text, path in walk(sess["segments"], source):
        if seg["origin"] == "sentences":
            continue
        label = f"**{seg['id']} · {seg['title']}**"
        st = seg["status"]
        if st == "drop":
            dropped.append(f"- {label}" + (f": {seg['brief']}" if seg["brief"] else "") + f"\n  > {preview(text, 300)}")
        elif st == "modified":
            req = seg.get("request") or {}
            how = req.get("instruction") or "; ".join(f"“{preview(e['text'], 40)}” → {e['instruction']}"
                                                      for e in req.get("edits") or [])
            modified.append(f"- {label}: {how}\n  - before: {preview(text, 300)}\n  - after: {preview(seg['final'], 300)}")
        elif st == "split":
            kids = seg["children"]
            gone = [c for c in kids if c["status"] == "drop"]
            line = f"- {label}: {len(gone)} of {len(kids)} parts dropped"
            if kids and kids[0]["origin"] == "sentences":
                line += "".join(f"\n  > {preview(text[c['start']:c['end']], 200)}" for c in gone)
            partly.append(line)
        elif st != "keep":
            undecided.append(f"- {label} ({st})")
    lines = [f"# Changes: {sess['title']}", "",
             f"Kept {t['keep']} · Dropped {t['drop']} · Modified {t['modified']} · Partly dropped {t['partly']}"
             + (f" · Undecided {t['undecided']}" if t["undecided"] else ""), ""]
    for head, items in (("Dropped", dropped), ("Modified", modified), ("Partly dropped", partly),
                        ("Undecided (kept as is)", undecided)):
        if items:
            lines += [f"## {head}", "", *items, ""]
    return "\n".join(lines)
