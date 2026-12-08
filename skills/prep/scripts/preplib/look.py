"""The look of a page as it renders: the fonts, sizes, colors and spacing of every paragraph, the cells of its tables,
and where everything sits on its slides. Measured in headless Chrome (look.js), so that a copy made elsewhere (Google
Docs, Sheets, Slides) can look the same as the page in the window, not only say the same.

Google draws text only in Google's fonts. `font` picks, for a CSS font stack, the one the copy uses: the font the page
really shows when Google has it, else the nearest one Google has, and says what it stands in for.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import subprocess
from pathlib import Path
from typing import Iterable, Optional, Tuple

from . import page, store

LOOK_JS = Path(__file__).with_name("look.js")
WIDTH = 1280  # the window the page is measured in, in CSS pixels
COLUMN = 720  # the column a page with no width of its own is measured at: a Letter or A4 page with half-inch margins

# fonts Google Docs, Sheets and Slides draw: their own list, and the Google Fonts people use most (any Google Font works
# by name; a page that loads one from fonts.googleapis.com adds it)
GOOGLE = {f.lower(): f for f in """Arial|Calibri|Cambria|Comic Sans MS|Courier New|Georgia|Impact|Times New Roman|Trebuchet MS|Verdana|
Abril Fatface|Alegreya|Alegreya Sans|Amatic SC|Anton|Archivo|Arimo|Arvo|Assistant|Atkinson Hyperlegible|Barlow|Bebas Neue|Bitter|
Bodoni Moda|Cabin|Caladea|Carlito|Caveat|Charis SIL|Comfortaa|Cormorant|Cormorant Garamond|Courier Prime|Cousine|Crimson Pro|
Crimson Text|Dancing Script|DM Mono|DM Sans|DM Serif Display|DM Serif Text|Domine|EB Garamond|Exo 2|Figtree|Fira Code|Fira Mono|
Fira Sans|Fraunces|Geist|Geist Mono|Gelasio|Golos Text|Heebo|Hind|IBM Plex Mono|IBM Plex Sans|IBM Plex Serif|Inconsolata|Instrument Sans|
Instrument Serif|Inter|Inter Tight|JetBrains Mono|Josefin Sans|Jost|Kanit|Karla|Lato|Lexend|Libre Baskerville|Libre Franklin|Lobster|Lora|
Manrope|Marcellus|Merriweather|Merriweather Sans|Montserrat|Mukta|Mulish|Newsreader|Noto Sans|Noto Sans Mono|Noto Serif|Nunito|
Nunito Sans|Old Standard TT|Onest|Open Sans|Oswald|Outfit|Overpass|Pacifico|Playfair Display|Plus Jakarta Sans|Poppins|Prompt|
PT Mono|PT Sans|PT Serif|Public Sans|Quicksand|Raleway|Red Hat Display|Red Hat Text|Roboto|Roboto Condensed|Roboto Flex|Roboto Mono|
Roboto Serif|Roboto Slab|Rubik|Sora|Source Code Pro|Source Sans 3|Source Serif 4|Space Grotesk|Space Mono|Spectral|Tinos|
Titillium Web|Ubuntu|Ubuntu Mono|Urbanist|Varela Round|Work Sans|Zilla Slab""".replace("\n", "").split("|")}
# what a font Google doesn't have looks most like there
LIKE = {"-apple-system": "Inter", "blinkmacsystemfont": "Inter", "system-ui": "Inter", "ui-sans-serif": "Inter", "sf pro": "Inter",
        "sf pro text": "Inter", "sf pro display": "Inter", "sf ui text": "Inter", "sf ui display": "Inter", ".sf ns": "Inter",
        "segoe ui": "Inter", "segoe ui variable": "Inter", "helvetica neue": "Arial", "helvetica": "Arial", "arial nova": "Arial",
        "lucida grande": "Arial", "geneva": "Arial", "tahoma": "Verdana", "avenir": "Nunito Sans", "avenir next": "Nunito Sans",
        "futura": "Jost", "gill sans": "Lato", "optima": "Marcellus", "franklin gothic medium": "Libre Franklin",
        "times": "Times New Roman", "new york": "Source Serif 4", "ui-serif": "Source Serif 4", "iowan old style": "Source Serif 4",
        "charter": "Charis SIL", "palatino": "EB Garamond", "palatino linotype": "EB Garamond", "book antiqua": "EB Garamond",
        "garamond": "EB Garamond", "hoefler text": "EB Garamond", "baskerville": "Libre Baskerville", "didot": "Bodoni Moda",
        "bodoni 72": "Bodoni Moda", "sf mono": "Roboto Mono", "ui-monospace": "Roboto Mono", "menlo": "Roboto Mono",
        "monaco": "Roboto Mono", "consolas": "Roboto Mono", "cascadia code": "Roboto Mono", "andale mono": "Roboto Mono",
        "lucida console": "Roboto Mono", "courier": "Courier New", "sans-serif": "Arial", "serif": "Times New Roman",
        "monospace": "Roboto Mono", "cursive": "Caveat", "fantasy": "Lobster", "math": "Times New Roman"}
GENERIC = {"-apple-system", "blinkmacsystemfont", "system-ui", "ui-sans-serif", "ui-serif", "ui-monospace", "ui-rounded",
           "sans-serif", "serif", "monospace", "cursive", "fantasy", "math", "emoji"}
SAID = {"-apple-system": "the Mac system font (SF Pro)", "blinkmacsystemfont": "the Mac system font (SF Pro)",
        "system-ui": "the system font", "ui-sans-serif": "the system font", "ui-serif": "the system serif font",
        "ui-monospace": "the system monospace font", "sans-serif": "the default sans-serif font",
        "serif": "the default serif font", "monospace": "the default monospace font"}
# the height of a line of single spacing, in ems: what Google's 100% means for each font (for line spacing)
NATURAL = {"arial": 1.15, "times new roman": 1.15, "courier new": 1.13, "georgia": 1.14, "verdana": 1.22, "trebuchet ms": 1.16,
           "calibri": 1.22, "cambria": 1.17, "comic sans ms": 1.39, "inter": 1.21, "roboto": 1.17, "roboto mono": 1.32,
           "open sans": 1.36, "lato": 1.2, "montserrat": 1.22, "nunito": 1.36, "nunito sans": 1.36, "poppins": 1.5,
           "raleway": 1.17, "merriweather": 1.26, "playfair display": 1.33, "lora": 1.28, "source sans 3": 1.26,
           "source serif 4": 1.25, "source code pro": 1.26, "eb garamond": 1.3, "libre baskerville": 1.24, "noto sans": 1.36,
           "noto serif": 1.36, "pt sans": 1.29, "pt serif": 1.32, "fira sans": 1.2, "ibm plex sans": 1.3, "ibm plex mono": 1.3,
           "ibm plex serif": 1.3, "work sans": 1.17, "dm sans": 1.3, "manrope": 1.37, "jost": 1.45, "rubik": 1.18,
           "oswald": 1.48, "ubuntu": 1.15, "space grotesk": 1.28, "jetbrains mono": 1.32}


def families(stack: str) -> list:
    return [f.strip().strip("\"'") for f in (stack or "").split(",") if f.strip().strip("\"'")]


def google_fonts(src: str) -> set:
    """Families a page loads from Google Fonts: Google has them too."""
    out = set()
    for url in re.findall(r"fonts\.googleapis\.com/css2?\?[^\"')\s>]+", src):
        for fam in re.findall(r"family=([^&:;]+)", url.replace("&amp;", "&")):
            out.add(re.sub(r"\+|%20", " ", fam).strip().lower())
    return out


def font(stack: str, have: Iterable[str] = (), google: Iterable[str] = ()) -> Tuple[str, Optional[str]]:
    """The font a Google copy uses for a CSS font stack, and the font it stands in for (None when it's the same).
    The page shows the first family this machine has (`have`, measured in the page) or a generic one."""
    have = {h.lower() for h in have}
    google = {g.lower() for g in google}
    fams = families(stack) or ["sans-serif"]
    shown = next((f for f in fams if f.lower() in have or f.lower() in GENERIC), fams[-1])
    for f in fams[:fams.index(shown)]:  # one the page loads from Google Fonts, even if it didn't load here
        if f.lower() in google:
            return GOOGLE.get(f.lower(), f), None
    k = shown.lower()
    if k in GOOGLE or k in google:
        return GOOGLE.get(k, shown), None
    if k in LIKE:
        return LIKE[k], SAID.get(k, shown)
    # a font of its own (a brand font): the next one in the stack that Google has or has a look-alike for
    for f in fams[fams.index(shown) + 1:]:
        if f.lower() in GOOGLE or f.lower() in google:
            return GOOGLE.get(f.lower(), f), shown
        if f.lower() in LIKE:
            return LIKE[f.lower()], shown
    return "Arial", shown


def natural(family: str) -> float:
    return NATURAL.get(family.lower(), 1.2)


# ---------------------------------------------------------------- measuring
def capture(sess: dict, src: str) -> Optional[dict]:
    """The look of `src` (the document as it stands, ids kept) as the window shows it. None when there's no Chrome to
    measure it in. Kept beside the session and measured again only when the page changed."""
    from . import output
    exe = output.chrome()
    if exe is None:
        return None
    d = store.session_dir(sess["id"]) / "sync"
    d.mkdir(parents=True, exist_ok=True)
    origin = sess.get("html_file") or sess.get("source_file")
    pp = page.paper(src)
    if origin:
        src = page.inline_images(src, Path(origin).parent)  # data: images, so they can be read back and made smaller
    js = LOOK_JS.read_text(encoding="utf-8")
    key = hashlib.sha256((src + js + json.dumps(pp)).encode("utf-8")).hexdigest()[:24]
    cached = store.read_json(d / "look.json")
    if cached and cached.get("key") == key:
        return cached
    nonce = secrets.token_urlsafe(12)
    # its own scripts stay off, as in the window; only the measuring one runs
    head = f"""<meta http-equiv="Content-Security-Policy" content="script-src 'nonce-{nonce}'">"""
    if origin:
        head += f'<base href="{Path(origin).resolve().parent.as_uri()}/">'
    if pp:
        head += f"<style>:where(body){{background-color:#fff}}{page.paper_css(pp)}</style>"
    html = re.sub(r"(<head\b[^>]*>)", lambda m: m.group(1) + head, src, count=1, flags=re.I) if re.search(r"<head\b", src, re.I) else head + src
    tail = f'<script nonce="{nonce}">{js}</script>'
    at = html.lower().rfind("</body>")
    html = html[:at] + tail + html[at:] if at >= 0 else html + tail
    f = d / "look.html"
    store.write_text(f, html)
    width = WIDTH
    look = _measure(exe, f, d, width)
    # a page with no width of its own (a web page across the window) is measured at a document's width instead, so
    # its copy is a page people can read and print, laid out the way the page lays itself out at that width
    for _ in range(3):
        if not look or look.get("slides") or look["page"].get("sheet") or pp or look["page"]["w"] <= COLUMN + 40:
            break
        width = max(COLUMN, width - round(look["page"]["w"] - COLUMN))
        look = _measure(exe, f, d, width) or look
    if not look:
        return None
    look["key"] = key
    look["google"] = sorted(google_fonts(src))
    look["paper"] = pp
    look["width"] = width
    store.write_json(d / "look.json", look)
    return look


def _measure(exe: str, f: Path, d: Path, width: int) -> Optional[dict]:
    try:
        res = subprocess.run([exe, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                              f"--window-size={width},900", "--virtual-time-budget=8000", f"--user-data-dir={d / '.chrome'}",
                              "--dump-dom", f.as_uri()], capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = re.findall(r'<script type="application/json" id="prep-look">(\{.*?)</script>', res.stdout.decode("utf-8", "replace"), re.S)
    try:
        return json.loads(found[-1]) if found else None
    except ValueError:
        return None
