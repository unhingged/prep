"""Write the prepped text in the input's own format.

A Markdown session always gets <name>.prepped.md (figures copied beside it),
plus the input's format: PDF in, a re-typeset PDF out (headless Chrome prints
the styled HTML); Word in, a real .docx out (docx.py); HTML in, HTML out.
A plain-text session gets <name>.prepped.txt. A page session (a designed
HTML document) gets its own HTML back without the parts that are off, beside
the HTML it came from, and a PDF printed from it when the input was a PDF or
the HTML has a print stylesheet.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

from . import docx, markdown, store
from .store import PrepError

FIGURE = re.compile(r"(!\[[^\]]*\]\()figures/([^)\s]+)(\))")
CHROMES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
]


def chrome() -> Optional[str]:
    for path in CHROMES + [str(Path.home() / p.lstrip("/")) for p in CHROMES]:
        if Path(path).exists():
            return path
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge"):
        if shutil.which(name):
            return shutil.which(name)
    return None


def _html(sess: dict, md: str, image_dir: Path, absolute: bool) -> str:
    def src(path: str) -> str:
        if path.startswith("figures/"):
            p = image_dir / path[len("figures/"):]
            return p.as_uri() if absolute else f"{image_dir.name}/{p.name}"
        return path
    return markdown.document(md, sess["title"], image_src=src)


def print_pdf(html_path: Path, out: Path, profile: Path) -> Optional[str]:
    """Print an HTML file to PDF with headless Chrome. None on success, else why not."""
    exe = chrome()
    if exe is None:
        return "no Chrome, Chromium, Brave or Edge to print the PDF with"
    out.unlink(missing_ok=True)
    try:
        subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                        "--print-to-pdf-no-header", "--generate-pdf-document-outline", f"--user-data-dir={profile}",
                        f"--print-to-pdf={out}", html_path.as_uri()], capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"printing the PDF failed: {e}"
    return None if out.exists() and out.stat().st_size > 0 else "printing the PDF failed"


def _base(sess: dict) -> Optional[Path]:
    """<dir>/<stem>.prepped, reused on later runs, never clobbering others' files."""
    if sess.get("output_base"):
        return Path(sess["output_base"])
    if not sess.get("source_file"):
        return None
    src = Path(sess["source_file"])
    for n in range(1, 100):
        base = src.with_name(f"{src.stem}.prepped" + (f"-{n}" if n > 1 else ""))
        if not any(base.parent.glob(base.name + ".*")) and not base.with_name(base.name + "-figures").exists():
            return base
    raise PrepError(f"too many files named like {src.stem}.prepped")


def write(sess: dict, text: str, out: Optional[str] = None, copy: bool = True) -> dict:
    """Writes the session's own files and the copies; returns what it wrote."""
    d = store.session_dir(sess["id"])
    md = sess.get("format") == "markdown"
    figures = d / "figures"
    written: List[str] = []
    notes: List[str] = []
    store.write_text(d / "output.md", text)
    if md:
        html_path = d / "output.html"
        store.write_text(html_path, _html(sess, text, figures, absolute=True))

    targets: List[Path] = []
    if out:
        targets = [Path(out).expanduser().resolve()]
    elif copy and _base(sess) is not None:
        base = _base(sess)
        sess["output_base"] = str(base)
        if not md:
            targets = [base.with_name(base.name + ".txt")]
        else:
            targets = [base.with_name(base.name + ".md")]
            extra = {"pdf": ".pdf", "docx": ".docx", "html": ".html"}.get(sess.get("kind"))
            if extra:
                targets.append(base.with_name(base.name + extra))
    source = Path(sess["source_file"]).resolve() if sess.get("source_file") else None
    for target in targets:
        if source is not None and target == source:
            raise PrepError("refusing to overwrite the original file")
        ext = target.suffix.lower()
        if ext == ".pdf" and md:
            why = print_pdf(d / "output.html", target, d / ".chrome")
        elif ext == ".docx" and md:
            docx.write(text, target, lambda src: figures / src[len("figures/"):] if src.startswith("figures/") else None)
            why = None
        elif ext in (".html", ".htm") and md:
            fig_dir = _copy_figures(figures, text, target)
            store.write_text(target, _html(sess, text, fig_dir or figures, absolute=fig_dir is None))
            why = None
        elif ext in (".md", ".markdown") and md:
            fig_dir = _copy_figures(figures, text, target)
            body = FIGURE.sub(lambda m: f"{m.group(1)}{fig_dir.name}/{m.group(2)}{m.group(3)}", text) if fig_dir else text
            store.write_text(target, body)
            why = None
        else:
            store.write_text(target, text)
            why = None
        if why:
            notes.append(f"{target.name}: {why}")
        else:
            written.append(str(target))
    return {"output": str(d / "output.md"), "files": written, "notes": notes}


RELATIVE = re.compile(r"<(?:img|link|script|source|video|audio|iframe|embed|object)\b[^>]*\s(?:src|href|data)\s*=\s*"
                      r"[\"']?(?![\"'])(?![a-z][\w+.-]*:|//|#)|url\(\s*[\"']?(?![\"'])(?![a-z][\w+.-]*:|//|#)", re.I)


def write_page(sess: dict, html: str, out: Optional[str] = None, copy: bool = True) -> dict:
    """A page session's result: the HTML beside its source (so relative links and
    images still resolve), and the PDF printed from that copy."""
    d = store.session_dir(sess["id"])
    store.write_text(d / "output.html", html)
    written: List[str] = []
    notes: List[str] = []
    source = Path(sess["source_file"]).resolve()
    html_src = Path(sess["html_file"]).resolve()
    wants_pdf = sess.get("kind") == "pdf" or re.search(r"@page\b", html) is not None
    if out:
        target = Path(out).expanduser().resolve()
        html_out = target.with_suffix(".html") if target.suffix.lower() == ".pdf" else target
        pdf_out = target if target.suffix.lower() == ".pdf" else None
        if html_out.parent != html_src.parent and RELATIVE.search(html):
            # elsewhere the page's images and stylesheets need a pointer back to its folder
            html = re.sub(r"(<head\b[^>]*>)", lambda m: m.group(1) + f'<base href="{html_src.parent.as_uri()}/">',
                          html, count=1, flags=re.I)
    elif copy:
        base = _base(sess)
        sess["output_base"] = str(base)
        html_out = html_src.with_name(base.name + ".html")
        pdf_out = base.with_name(base.name + ".pdf") if wants_pdf else None
    else:
        return {"output": str(d / "output.html"), "files": [], "notes": []}
    for target in (html_out, pdf_out):
        if target is not None and target in (source, html_src):
            raise PrepError("refusing to overwrite the original file")
    store.write_text(html_out, html)
    written.append(str(html_out))
    if pdf_out is not None:
        why = print_pdf(html_out, pdf_out, d / ".chrome")
        if why:
            notes.append(f"{pdf_out.name}: {why}")
        else:
            written.append(str(pdf_out))
    return {"output": str(d / "output.html"), "files": written, "notes": notes}


def _copy_figures(figures: Path, text: str, target: Path) -> Optional[Path]:
    names = [m.group(2) for m in FIGURE.finditer(text)]
    if not names or not figures.exists():
        return None
    dest = target.with_name(target.stem + "-figures")
    dest.mkdir(parents=True, exist_ok=True)
    for name in names:
        if (figures / name).exists():
            shutil.copy2(figures / name, dest / name)
    return dest
