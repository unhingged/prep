"""A headless Chrome for the window tests, driven over the DevTools protocol with the standard library only.

Chrome listens on a WebSocket; this speaks just enough of it (text frames, masked from our side) to send
commands and collect the events that arrive in between: exceptions and console errors, which the tests check.
"""

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from preplib import output

MOD = 4 if sys.platform == "darwin" else 2  # ⌘ on a Mac, Ctrl elsewhere, as the page reads it
KEYS = {"Enter": 13, "Escape": 27, "Backspace": 8, "ArrowUp": 38, "ArrowDown": 40, "ArrowLeft": 37, "ArrowRight": 39}

# the document in the frame that the shared window shows; R is the review layer's shadow root
FRAME = """(() => { const f = document.querySelector('main iframe:not([hidden])'); const d = f && f.contentDocument;
  if (!d || !d.querySelector('prep-ui')) return null; const o = f.getBoundingClientRect();
  const R = d.querySelector('prep-ui').shadowRoot; BODY })()"""


class _Socket:
    def __init__(self, url: str):
        u = urlsplit(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode("ascii"))
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            self.buf += self._more()
        head, _, self.buf = self.buf.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.decode("latin-1"))

    def _more(self) -> bytes:
        chunk = self.sock.recv(1 << 16)
        if not chunk:
            raise ConnectionError("Chrome closed the connection")
        return chunk

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            self.buf += self._more()
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, text: str) -> None:
        data, mask = text.encode("utf-8"), os.urandom(4)
        n = len(data)
        head = bytes([0x81]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n) if n < 65536
                                else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def recv(self) -> str:
        msg = b""
        while True:
            b0, b1 = self._read(2)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read(8))[0]
            data = self._read(n)
            op = b0 & 0x0F
            if op == 8:
                raise ConnectionError("Chrome closed the connection")
            if op in (0, 1, 2):
                msg += data
                if b0 & 0x80:
                    return msg.decode("utf-8")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


def available() -> bool:
    return output.chrome() is not None and not os.environ.get("PREP_SKIP_BROWSER_TESTS")


class Chrome:
    def __init__(self, width: int = 1280, height: int = 800):
        self.dir = tempfile.mkdtemp(prefix="prep-chrome-")
        args = [output.chrome(), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.dir}",
                "--no-first-run", "--no-default-browser-check", "--disable-gpu", f"--window-size={width},{height}",
                "--hide-scrollbars", "about:blank"]
        if sys.platform.startswith("linux"):
            args.insert(1, "--no-sandbox")
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file = Path(self.dir) / "DevToolsActivePort"
        for _ in range(300):
            if port_file.exists() and port_file.read_text().strip():
                break
            time.sleep(0.05)
        port = int(port_file.read_text().split()[0])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=10) as r:
            target = next(t for t in json.loads(r.read()) if t["type"] == "page")
        self.ws = _Socket(target["webSocketDebuggerUrl"])
        self.n, self.events = 0, []
        for method in ("Page.enable", "Runtime.enable", "Log.enable"):
            self.send(method)
        self.send("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)

    def close(self) -> None:
        self.ws.close()
        self.proc.kill()
        self.proc.wait(timeout=10)
        shutil.rmtree(self.dir, ignore_errors=True)

    def send(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})
            self.events.append(msg)

    def eval(self, expr: str):
        r = self.send("Runtime.evaluate", expression=expr, returnByValue=True, awaitPromise=True)
        if "exceptionDetails" in r:
            raise AssertionError(f"{expr[:120]}: {r['exceptionDetails'].get('exception', {}).get('description', r['exceptionDetails'])}")
        return r["result"].get("value")

    def frame(self, body: str):
        """Runs `body` (a function body) with the shown document `d`, its review layer `R` and its offset `o`."""
        return self.eval(FRAME.replace("BODY", body))

    def until(self, expr: str, timeout: float = 20, frame: bool = False):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            got = self.frame(expr) if frame else self.eval(expr)
            if got:
                return got
            time.sleep(0.15)
        raise AssertionError(f"timed out waiting for: {expr[:160]}")

    def before_load(self, js: str) -> None:
        """Runs `js` in every page and frame before its own scripts (to stand in for browser features)."""
        self.send("Page.addScriptToEvaluateOnNewDocument", source=js)

    def set_files(self, expr: str, paths) -> None:
        """Puts files in the <input type=file> that `expr` evaluates to, as if the person picked them."""
        self.send("DOM.enable")
        obj = self.send("Runtime.evaluate", expression=expr)["result"]["objectId"]
        self.send("DOM.setFileInputFiles", files=[str(p) for p in paths], objectId=obj)

    def navigate(self, url: str) -> None:
        self.send("Page.navigate", url=url)

    # ---------------------------------------------------------------- the person
    def click(self, x: float, y: float, modifiers: int = 0) -> None:
        for kind, extra in (("mouseMoved", {"button": "none"}), ("mousePressed", {}), ("mouseReleased", {})):
            self.send("Input.dispatchMouseEvent", type=kind, x=x, y=y, **{"button": "left", "clickCount": 1, "modifiers": modifiers, **extra})
        time.sleep(0.15)

    def drag(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x1, y=y1, button="none")
        self.send("Input.dispatchMouseEvent", type="mousePressed", x=x1, y=y1, button="left", clickCount=1)
        for t in (0.2, 0.6, 1.0):
            self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x1 + (x2 - x1) * t, y=y1 + (y2 - y1) * t, button="left")
        self.send("Input.dispatchMouseEvent", type="mouseReleased", x=x2, y=y2, button="left", clickCount=1)
        time.sleep(0.2)

    def key(self, k: str, modifiers: int = 0) -> None:
        text = k if len(k) == 1 and not modifiers else None
        vk = KEYS.get(k, ord(k.upper()[0]))
        down = {"type": "keyDown" if text else "rawKeyDown", "key": k, "windowsVirtualKeyCode": vk, "modifiers": modifiers,
                "code": f"Key{k.upper()}" if len(k) == 1 else k}
        if text:
            down["text"] = text
        self.send("Input.dispatchKeyEvent", **down)
        self.send("Input.dispatchKeyEvent", type="keyUp", key=k, windowsVirtualKeyCode=vk, modifiers=modifiers)
        time.sleep(0.12)

    def type(self, text: str) -> None:
        self.send("Input.insertText", text=text)
        time.sleep(0.1)

    # ---------------------------------------------------------------- what went wrong in the page
    def errors(self) -> list:
        """Exceptions and console errors so far. A document's own blocked scripts (CSP) don't count."""
        self.send("Runtime.evaluate", expression="0")  # collects what arrived since the last command
        out = []
        for e in self.events:
            if e.get("method") == "Runtime.exceptionThrown":
                d = e["params"]["exceptionDetails"]
                out.append(d.get("exception", {}).get("description") or d.get("text"))
            elif e.get("method") == "Log.entryAdded" and e["params"]["entry"]["level"] == "error":
                text = e["params"]["entry"]["text"]
                if "Content Security Policy" not in text:
                    out.append(text)
        return out
