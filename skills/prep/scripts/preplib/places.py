"""Where a finished document can go, and which of those places this Claude can reach.

prep holds no passwords: only Claude knows its connections (Gmail, Claude Docs, Google Drive, …), so it tells prep
with `prep.py places` before it asks. The window offers what fits the document's kind and what Claude can reach;
Claude does the delivering after it writes the result (references/deliver.md).
"""

from __future__ import annotations

import re
import time
from typing import Dict, List, Optional

from . import store
from .store import PrepError

STATES = ("on", "signin", "none")  # connected; there, but needs a sign-in first; not there
# each place: the connection it needs (None: this Mac), the kinds it fits, and which of its fields the window may send
PLACES: Dict[str, dict] = {
    "gmail-reply": {"via": "gmail", "kinds": ["email"], "fields": ["reply_all"]},
    "gmail-draft": {"via": "gmail", "kinds": ["email"], "fields": ["to"]},
    "gmail-file": {"via": "gmail", "kinds": ["document", "presentation", "spreadsheet", "page"], "fields": ["to"]},
    "copy": {"via": None, "kinds": ["email"], "fields": []},
    "claude-doc": {"via": "claude-docs", "kinds": ["document"], "fields": []},
    "claude-slides": {"via": "claude-docs", "kinds": ["presentation"], "fields": []},
    "claude-sheet": {"via": "claude-docs", "kinds": ["spreadsheet"], "fields": []},
    "page": {"via": "artifacts", "kinds": ["page", "presentation"], "fields": []},
    "vercel": {"via": "vercel", "kinds": ["page"], "fields": ["project"]},
    "gdoc": {"via": "drive", "kinds": ["document"], "fields": ["folder"]},
    "gslides": {"via": "drive", "kinds": ["presentation"], "fields": ["folder"]},
    "gsheet": {"via": "drive", "kinds": ["spreadsheet"], "fields": ["folder"]},
    "drive-pdf": {"via": "drive", "kinds": ["page", "document", "presentation"], "fields": ["folder"]},
    "confluence": {"via": "atlassian", "kinds": ["document"], "fields": ["space"]},
    "pdf": {"via": None, "kinds": ["document"], "fields": []},
    "pptx": {"via": None, "kinds": ["presentation"], "fields": []},
    "xlsx": {"via": None, "kinds": ["spreadsheet"], "fields": []},
}
KEY = re.compile(r"^[a-z0-9][a-z0-9-]{0,29}$")


def _path():
    return store.home() / "places.json"


def save(obj) -> dict:
    """The connections Claude has now: {"gmail": "on", "drive": "signin", …}."""
    if not isinstance(obj, dict):
        raise PrepError('give the connections as a JSON object, like {"gmail": "on", "drive": "signin"}')
    bad = [k for k, v in obj.items() if not KEY.match(str(k)) or v not in STATES]
    if bad:
        raise PrepError(f"unknown name or state for {', '.join(map(str, bad))}: names are lowercase words, states are on, signin or none")
    data = {"updated": int(time.time()), "places": {str(k): v for k, v in obj.items()}}
    store.write_json(_path(), data)
    return data


def load() -> dict:
    return (store.read_json(_path()) or {}).get("places") or {}


def deliver(ans: dict) -> Optional[dict]:
    """Where the person asked a finished document to go, from the window: known places with their few fields, and the
    next steps in their own words. None when they asked for nothing more than the file beside the original."""
    then: List[dict] = []
    for t in ans.get("then") or []:
        if not isinstance(t, dict) or t.get("place") not in PLACES or any(x["place"] == t["place"] for x in then):
            continue
        spec, item = PLACES[t["place"]], {"place": t["place"]}
        if PLACES[t["place"]]["via"] == "gmail":
            item["send"] = t.get("send") is True  # sent at once only when they said so; a draft otherwise
        for f in spec["fields"]:
            v = t.get(f)
            if f == "reply_all":
                item[f] = v is True
            elif isinstance(v, str) and v.strip():
                item[f] = v.strip()[:300]
        then.append(item)
    nxt = str(ans.get("next") or "").strip()[:2000]
    if not then and not nxt:
        return None
    return {"then": then, **({"next": nxt} if nxt else {})}
