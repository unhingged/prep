"""Paths, config and persistence for prep sessions.

All user data lives in $PREP_HOME (default ~/.config/prep), never in the
skill repo. Each session is one folder: the extracted source text, the
segment tree, and at the end the assembled output and change log.
"""

from __future__ import annotations

import copy
import datetime as _dt
import json
import os
import re
import secrets
import tempfile
import unicodedata
from pathlib import Path
from typing import Any, List, Optional

SID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")

BROWSERS = ("auto", "chrome", "brave", "edge", "chromium", "safari", "firefox", "default")
AFTER_ANSWER = ("close", "message")

DEFAULT_CONFIG: dict = {
    "version": 2,
    # auto: a Chromium app window (no tabs, no address bar) when one is
    # installed, otherwise a new window of the default browser
    "browser": "auto",
    # close: close the window after an answer, falling back to the "continue
    # in the agent" message when the browser refuses. message: never close.
    "after_answer": "close",
    # how long `ask` waits for an answer: "none" waits as long as the window is open (`ask` runs in the
    # background and Claude is called back when it ends), or a number of seconds
    "timeout": "none",
    # seconds a Send waits in the window, with an Undo, before it goes to Claude (0: at once)
    "send_undo": 5,
}


def wait_limit(value) -> Optional[float]:
    """The configured wait in seconds, or None: no limit, as long as the window is open."""
    if value is None or str(value).strip().lower() in ("none", "off", "never", "0", ""):
        return None
    return float(value)


class PrepError(Exception):
    """A user-facing error with a readable message."""


def home() -> Path:
    raw = os.environ.get("PREP_HOME") or str(Path.home() / ".config" / "prep")
    return Path(raw).expanduser()


def now_ts() -> float:
    if os.environ.get("PREP_NOW"):
        return float(os.environ["PREP_NOW"])
    return _dt.datetime.now().timestamp()


# ---------------------------------------------------------------- paths

def config_path() -> Path:
    return home() / "config.json"


def sessions_dir() -> Path:
    return home() / "sessions"


def session_dir(sid: str) -> Path:
    if not SID_RE.match(sid or ""):
        raise PrepError(f"invalid session id {sid!r}")
    return sessions_dir() / sid


def session_path(sid: str) -> Path:
    return session_dir(sid) / "session.json"


def source_path(sid: str) -> Path:
    return session_dir(sid) / "source.txt"


# ---------------------------------------------------------------- json io

def read_json(path: Path, default: Any = None) -> Any:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return copy.deepcopy(default)


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)
    os.replace(tmp, path)


# ---------------------------------------------------------------- config

def ensure_home() -> Path:
    h = home()
    sessions_dir().mkdir(parents=True, exist_ok=True)
    if not config_path().exists():
        save_config(copy.deepcopy(DEFAULT_CONFIG))
    return h


def _saved_config() -> dict:
    saved = read_json(config_path(), {}) or {}
    if saved.get("version", 1) < 2:
        if saved.get("timeout") == 540:  # the old default, there only to stay under Bash's 600 s ceiling
            saved["timeout"] = "none"
        saved["version"] = 2
    return saved


def load_config() -> dict:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    cfg.update(_saved_config())
    if os.environ.get("PREP_BROWSER"):
        cfg["browser"] = os.environ["PREP_BROWSER"]
    return cfg


def save_config(cfg: dict) -> None:
    write_json(config_path(), cfg)


def set_config(name: str, value: Any) -> dict:
    if name not in DEFAULT_CONFIG or name == "version":
        raise PrepError(f"unknown setting {name!r}; settings: browser, after_answer, timeout, send_undo")
    if name == "browser" and value not in BROWSERS:
        raise PrepError(f"browser must be one of {', '.join(BROWSERS)}")
    if name == "after_answer" and value not in AFTER_ANSWER:
        raise PrepError("after_answer must be close or message")
    if name == "timeout":
        value = str(value).strip().lower()
        if value in ("none", "off", "never", "0"):
            value = "none"
        else:
            try:
                value = int(float(value))
            except ValueError:
                raise PrepError("timeout is a number of seconds, or none") from None
            if not 30 <= value <= 86400:
                raise PrepError("timeout is between 30 seconds and a day (86400), or none")
    if name == "send_undo":
        try:
            value = int(float(value))
        except ValueError:
            raise PrepError("send_undo is a number of seconds") from None
        if not 0 <= value <= 30:
            raise PrepError("send_undo is between 0 and 30 seconds")
    cfg = _saved_config()
    cfg[name] = value
    save_config(cfg)
    return load_config()


# ---------------------------------------------------------------- sessions

def slugify(text: str, n: int = 32) -> str:
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-")
    return slug[:n].rstrip("-") or "text"


def new_session_id(title: str) -> str:
    day = _dt.datetime.fromtimestamp(now_ts()).strftime("%Y%m%d")
    return f"{day}-{slugify(title)}-{secrets.token_hex(2)}"


def load_session(sid: str) -> dict:
    sess = read_json(session_path(sid))
    if sess is None:
        raise PrepError(f"no session {sid!r}; run `prep.py list` to see them")
    return sess


def save_session(sess: dict) -> None:
    sess["updated"] = now_ts()
    write_json(session_path(sess["id"]), sess)


def load_source(sid: str) -> str:
    try:
        return source_path(sid).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise PrepError(f"session {sid!r} has no source text") from None


def list_sessions() -> List[dict]:
    rows = []
    if sessions_dir().exists():
        for p in sessions_dir().glob("*/session.json"):
            sess = read_json(p)
            if sess:
                rows.append(sess)
    rows.sort(key=lambda s: s.get("updated", 0), reverse=True)
    return rows


def find_sessions(term: str) -> List[dict]:
    """Sessions by id, id prefix, or words from the title (all of them, any case), most recent first."""
    rows = list_sessions()
    exact = [r for r in rows if r["id"] == term]
    if exact:
        return exact
    prefix = [r for r in rows if r["id"].startswith(term)]
    if prefix:
        return prefix
    words = term.lower().split()
    return [r for r in rows if words and all(w in f"{r.get('title', '')} {r['id']}".lower() for w in words)]


def resolve_session(sid: Optional[str]) -> str:
    """The given id (or an id prefix or title words that match one session); "last" is the most recently
    touched session; nothing is the most recently touched unfinished one."""
    if sid == "last":
        rows = list_sessions()
        if not rows:
            raise PrepError("no sessions yet; start one with `prep.py new`")
        return rows[0].get("bundle") or rows[0]["id"]  # a document of a prep continues as its prep
    if sid and sid != "latest":
        try:
            if session_path(sid).exists():
                return sid
        except PrepError:  # not shaped like an id: words from a title
            pass
        hits = find_sessions(sid)
        if len(hits) == 1:
            return hits[0]["id"]
        if not hits:
            raise PrepError(f"no session matches {sid!r}; run `prep.py list` to see them")
        raise PrepError(f"{len(hits)} sessions match {sid!r}: " + "; ".join(f"{h['id']} ({h.get('title')})" for h in hits[:5])
                        + "; give the id")
    for sess in list_sessions():
        if sess.get("state") not in ("done", "abandoned"):
            return sess.get("bundle") or sess["id"]
    raise PrepError("no open session; start one with `prep.py new`, or reopen one with `/prep resume`")


def ago(ts: Optional[float]) -> str:
    """How long ago, the way a picker says it."""
    if not ts:
        return "unknown"
    d = max(0.0, now_ts() - ts)
    if d < 60:
        return "just now"
    if d < 3600:
        return f"{int(d // 60)} min ago"
    if d < 86400:
        return f"{int(d // 3600)} h ago"
    if d < 2 * 86400:
        return "yesterday"
    if d < 7 * 86400:
        return f"{int(d // 86400)} days ago"
    return _dt.datetime.fromtimestamp(ts).strftime("%-d %b %Y")


def surface() -> str:
    """Where this runs: "terminal" for the Claude Code CLI, "desktop" for the Claude desktop app."""
    entry = os.environ.get("CLAUDE_CODE_ENTRYPOINT", "")
    if entry == "cli":
        return "terminal"
    if "desktop" in entry:
        return "desktop"
    return entry or "unknown"
