"""Open a URL in a NEW browser window.

Chromium browsers get an app window (--app: no tabs, no address bar), which
reads like a small desktop dialog. Safari and Firefox get a new window. The
result names the method, so Claude can say when only a tab was possible.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Optional

MAC_APPS = {
    "chrome": "Google Chrome",
    "brave": "Brave Browser",
    "edge": "Microsoft Edge",
    "chromium": "Chromium",
}
LINUX_BINS = {
    "chrome": ("google-chrome", "google-chrome-stable"),
    "brave": ("brave-browser", "brave"),
    "edge": ("microsoft-edge", "microsoft-edge-stable"),
    "chromium": ("chromium", "chromium-browser"),
}
WINDOW_SIZE = "960,860"
PAGE_SIZE = "1360,940"  # a whole page with the panel beside it


def _mac_app(name: str) -> Optional[str]:
    for base in (Path("/Applications"), Path.home() / "Applications"):
        if (base / f"{name}.app").exists():
            return name
    return None


def _run(argv) -> bool:
    try:
        return subprocess.run(argv, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _spawn(argv) -> bool:
    try:
        subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except OSError:
        return False


def open_window(url: str, choice: str = "auto", size: str = WINDOW_SIZE) -> dict:
    if os.environ.get("PREP_NO_BROWSER"):
        return {"ok": True, "method": "none", "url": url}
    if os.environ.get("PREP_OPEN_CMD"):  # automation: a command that opens the URL itself, e.g. a headless driver
        argv = [a.replace("{url}", url) for a in shlex.split(os.environ["PREP_OPEN_CMD"])]
        return {"ok": _spawn(argv), "method": "command"}
    if sys.platform == "darwin":
        return _open_mac(url, choice, size)
    if sys.platform.startswith("linux"):
        for key in ([choice] if choice in LINUX_BINS else list(LINUX_BINS) if choice == "auto" else []):
            for binary in LINUX_BINS[key]:
                path = shutil.which(binary)
                if path and _spawn([path, f"--app={url}", f"--window-size={size}"]):
                    return {"ok": True, "method": f"{key} app window"}
        if choice == "firefox" and shutil.which("firefox") and _spawn(["firefox", "-new-window", url]):
            return {"ok": True, "method": "firefox new window"}
    return {"ok": bool(webbrowser.open_new(url)), "method": "default browser (new window if it allows)"}


def _open_mac(url: str, choice: str, size: str = WINDOW_SIZE) -> dict:
    keys = list(MAC_APPS) if choice == "auto" else [choice] if choice in MAC_APPS else []
    for key in keys:
        app = _mac_app(MAC_APPS[key])
        if app and _run(["open", "-na", app, "--args", f"--app={url}", f"--window-size={size}"]):
            return {"ok": True, "method": f"{key} app window"}
    if choice == "safari" or (choice == "auto" and _mac_app("Safari")):
        # the URL is our own 127.0.0.1 address with a url-safe token
        script = ('tell application "Safari"\n'
                  f'  make new document with properties {{URL:"{url}"}}\n'
                  '  activate\nend tell')
        if _run(["osascript", "-e", script]):
            return {"ok": True, "method": "safari new window"}
    if choice == "firefox" and _mac_app("Firefox") and _run(["open", "-na", "Firefox", "--args", "-new-window", url]):
        return {"ok": True, "method": "firefox new window"}
    return {"ok": _run(["open", url]), "method": "default browser (may open a tab)"}
