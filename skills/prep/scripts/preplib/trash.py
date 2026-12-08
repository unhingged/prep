"""Moving a document's files to the Trash, where they can be put back: macOS, and the freedesktop Trash on Linux.

A discard that deletes a document never removes its files outright; on a system without a Trash prep can use, it
refuses before anything is touched.
"""

from __future__ import annotations

import datetime
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple
from urllib.parse import quote

# Foundation's own trash, through JavaScript for Automation: Finder's Put Back works, and no Finder automation is asked for
_JXA = ('function run(argv) { ObjC.import("Foundation"); const fm = $.NSFileManager.defaultManager; '
        'return argv.map((p) => fm.trashItemAtURLResultingItemURLError($.NSURL.fileURLWithPath(p), null, null) ? "ok" : "no").join("\\n"); }')


def available() -> bool:
    return sys.platform == "darwin" or sys.platform.startswith("linux")


def move(paths: List[Path]) -> Tuple[List[str], List[str]]:
    """Moves each file to the Trash: (moved, not moved)."""
    paths = [p for p in paths if p.exists()]
    if not paths:
        return [], []
    if sys.platform == "darwin":
        try:
            r = subprocess.run(["osascript", "-l", "JavaScript", "-e", _JXA, *map(str, paths)], capture_output=True, text=True, timeout=60)
            oks = r.stdout.split()
        except (OSError, subprocess.TimeoutExpired):
            oks = []
        moved = [str(p) for p, ok in zip(paths, oks) if ok == "ok" and not p.exists()]
    elif sys.platform.startswith("linux"):
        moved = [str(p) for p in paths if _freedesktop(p)]
    else:
        moved = []
    return moved, [str(p) for p in paths if str(p) not in moved]


def _freedesktop(p: Path) -> bool:
    """The freedesktop.org Trash: the file under files/, and where it came from under info/."""
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "Trash"
    files, info = base / "files", base / "info"
    try:
        files.mkdir(parents=True, exist_ok=True)
        info.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    name, n = p.name, 1
    while (files / name).exists() or (info / f"{name}.trashinfo").exists():
        n += 1
        name = f"{p.stem}.{n}{p.suffix}"
    note = info / f"{name}.trashinfo"
    try:
        note.write_text(f"[Trash Info]\nPath={quote(str(p.resolve()))}\nDeletionDate={datetime.datetime.now():%Y-%m-%dT%H:%M:%S}\n", encoding="utf-8")
        shutil.move(str(p), str(files / name))
        return True
    except OSError:
        note.unlink(missing_ok=True)
        return False
