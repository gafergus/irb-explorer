"""Render a repo markdown document to PDF, images and all.

    PYTHONPATH=src .venv/bin/python scripts/render_md_pdf.py SME_ASKS.md
    PYTHONPATH=src .venv/bin/python scripts/render_md_pdf.py SME_ASKS.md -o /tmp/asks.pdf

**Why not pandoc.** Pandoc resolves image paths relative to its working
directory and then hands them to a PDF engine that resolves them again from
somewhere else, so repo-root-relative paths like `docs/ui/00-landing.png`
silently vanish and you get a document with holes in it. This script sidesteps
path resolution entirely: every image is inlined as a base64 data URI before
the page is ever rendered, so there is nothing left to resolve.

The document is styled to match the product — Newsreader for headings, IBM
Plex Sans for body, IBM Plex Mono for identifiers — because a packet that
looks like the software it describes is easier to trust than one that does not.

Prints through headless Chromium (already a dependency for UI screenshots),
which handles page breaks, running headers, and image scaling properly.
"""

from __future__ import annotations

import argparse
import base64
import mimetypes
import re
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: Fonts are read out of the frontend's node_modules and inlined, so the PDF
#: renders identically on a machine that has never seen the design system.
FONT_FILES = {
    "Newsreader": [
        ("frontend/node_modules/@fontsource/newsreader/files/newsreader-latin-400-normal.woff2", 400, "normal"),
        ("frontend/node_modules/@fontsource/newsreader/files/newsreader-latin-600-normal.woff2", 600, "normal"),
        ("frontend/node_modules/@fontsource/newsreader/files/newsreader-latin-400-italic.woff2", 400, "italic"),
    ],
    "IBM Plex Sans": [
        ("frontend/node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-400-normal.woff2", 400, "normal"),
        ("frontend/node_modules/@fontsource/ibm-plex-sans/files/ibm-plex-sans-latin-600-normal.woff2", 600, "normal"),
    ],
    "IBM Plex Mono": [
        ("frontend/node_modules/@fontsource/ibm-plex-mono/files/ibm-plex-mono-latin-400-normal.woff2", 400, "normal"),
    ],
}

_IMG_RE = re.compile(r'<img([^>]*?)src="([^"]+)"([^>]*?)>')


def _data_uri(path: Path) -> str | None:
    if not path.exists():
        return None
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def inline_images(html: str, base: Path) -> tuple[str, list[str]]:
    """Replace every local <img src> with a data URI. Returns (html, missing)."""
    missing: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        pre, src, post = match.groups()
        if src.startswith(("http://", "https://", "data:")):
            return match.group(0)
        uri = _data_uri((base / src).resolve())
        if uri is None:
            missing.append(src)
            # A visible placeholder beats a silently broken image in a packet
            # someone is about to make decisions from.
            return (
                '<span class="missing-image">[image not found: '
                f"{src}]</span>"
            )
        return f'<img{pre}src="{uri}"{post}>'

    return _IMG_RE.sub(_replace, html), missing


def font_face_css() -> str:
    blocks: list[str] = []
    for family, files in FONT_FILES.items():
        for rel, weight, style in files:
            uri = _data_uri(REPO_ROOT / rel)
            if uri is None:
                continue
            blocks.append(
                f"@font-face{{font-family:'{family}';font-weight:{weight};"
                f"font-style:{style};src:url({uri}) format('woff2');"
                "font-display:block;}"
            )
    return "\n".join(blocks)


PAGE_CSS = """
@page {
  size: A4;
  margin: 18mm 16mm 20mm 16mm;
  @bottom-center { content: counter(page); }
}
:root {
  --ink: #10151C;
  --muted: #5A6673;
  --rule: #DDE3EA;
  --primary: #17324F;
  --warning: #8A6A21;
  --danger: #A32C24;
  --success: #1F6F4A;
}
* { box-sizing: border-box; }
body {
  font-family: 'IBM Plex Sans', system-ui, sans-serif;
  font-size: 10.2pt;
  line-height: 1.55;
  color: var(--ink);
  margin: 0;
}
h1, h2, h3, h4 {
  font-family: 'Newsreader', Georgia, serif;
  color: var(--primary);
  line-height: 1.2;
  margin: 1.4em 0 0.5em;
}
h1 { font-size: 22pt; }
/* Each lettered section starts a fresh page: an SME reads one at a sitting. */
h2 { font-size: 16pt; border-bottom: 1px solid var(--rule); padding-bottom: .25em;
     page-break-before: always; }
h3 { font-size: 12.5pt; }
h4 { font-size: 10.6pt; font-family: 'IBM Plex Sans', sans-serif; font-weight: 600; }
p, li { orphans: 3; widows: 3; }
code, pre { font-family: 'IBM Plex Mono', monospace; font-size: 8.8pt; }
code { background: #F4F6F9; padding: .08em .3em; border-radius: 3px; }
pre {
  background: #F4F6F9; border: 1px solid var(--rule); border-radius: 4px;
  padding: .7em .9em; overflow-x: auto; page-break-inside: avoid;
  white-space: pre-wrap; word-break: break-word;
}
pre code { background: none; padding: 0; }
blockquote {
  border-left: 3px solid var(--primary); margin: 1em 0; padding: .2em 0 .2em 1em;
  color: var(--muted);
}
table { border-collapse: collapse; width: 100%; margin: 1em 0; font-size: 9.2pt;
        page-break-inside: avoid; }
th, td { border: 1px solid var(--rule); padding: .42em .6em; text-align: left;
         vertical-align: top; }
th { background: #F4F6F9; font-weight: 600; }
img {
  max-width: 100%; height: auto; display: block; margin: 1em auto;
  border: 1px solid var(--rule); border-radius: 4px;
  page-break-inside: avoid;
}
hr { border: 0; border-top: 1px solid var(--rule); margin: 1.6em 0; }
a { color: var(--primary); }
.missing-image {
  display: block; padding: 1em; border: 1px dashed var(--danger);
  color: var(--danger); font-size: 9pt; text-align: center; margin: 1em 0;
}
details { margin: .8em 0; }
summary { font-weight: 600; cursor: default; }
/* <details> is collapsed on screen; in print everything must be visible or the
   reader is silently missing content they were asked to review. */
details > summary { list-style: none; }
details > summary::marker { content: ""; }
.cover {
  page-break-after: always; display: flex; flex-direction: column;
  justify-content: center; min-height: 235mm;
}
.cover h1 { font-size: 34pt; margin: 0 0 .3em; }
.cover .sub { font-size: 12pt; color: var(--muted); max-width: 34em; }
.cover .meta { margin-top: 3em; font-size: 9.5pt; color: var(--muted); }
.cover .meta div { margin: .2em 0; }
.legend span { display: inline-block; margin-right: 1.2em; font-size: 9pt; }
"""


def build_html(md_path: Path, title: str) -> tuple[str, list[str]]:
    from markdown_it import MarkdownIt

    md = MarkdownIt("commonmark", {"html": True, "linkify": False}).enable("table")
    source = md_path.read_text()
    body = md.render(source)
    body, missing = inline_images(body, REPO_ROOT)

    # Force <details> open so nothing is hidden in a printed packet.
    body = body.replace("<details>", "<details open>")

    cover = f"""
    <section class="cover">
      <h1>{title}</h1>
      <p class="sub">Consolidated questions for subject-matter review —
      self-contained, with every referenced source inlined.</p>
      <div class="meta">
        <div><strong>Generated</strong> {date.today().isoformat()}</div>
        <div><strong>Source</strong> {md_path.name}</div>
        <div class="legend" style="margin-top:1.2em">
          <span><strong>OPEN</strong> — needs input</span>
          <span><strong>PARTIAL</strong> — more needed</span>
          <span><strong>RESOLVED</strong> — closed</span>
          <span>🔴 rate-limiter</span>
        </div>
      </div>
    </section>
    """

    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{title}</title><style>{font_face_css()}\n{PAGE_CSS}</style>"
        f"</head><body>{cover}{body}</body></html>",
        missing,
    )


def render(md_path: Path, out_path: Path, title: str) -> int:
    from playwright.sync_api import sync_playwright

    html, missing = build_html(md_path, title)
    tmp_html = out_path.with_suffix(".html")
    tmp_html.write_text(html)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(tmp_html.as_uri(), wait_until="networkidle")
        page.pdf(
            path=str(out_path),
            format="A4",
            print_background=True,
            margin={"top": "18mm", "bottom": "20mm", "left": "16mm", "right": "16mm"},
            display_header_footer=True,
            header_template="<div></div>",
            footer_template=(
                "<div style='width:100%;font-size:8px;color:#5A6673;"
                "padding:0 16mm;display:flex;justify-content:space-between'>"
                f"<span>{title}</span>"
                "<span class='pageNumber'></span></div>"
            ),
        )
        browser.close()

    tmp_html.unlink(missing_ok=True)
    size_mb = out_path.stat().st_size / 1_000_000
    print(f"wrote {out_path}  ({size_mb:.1f} MB)")
    if missing:
        print(f"\nWARNING — {len(missing)} image(s) not found and shown as placeholders:")
        for src in missing:
            print(f"  {src}")
        return 1
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="render_md_pdf")
    parser.add_argument("markdown", type=Path, help="markdown file, repo-relative")
    parser.add_argument("-o", "--out", type=Path, help="output PDF path")
    parser.add_argument("--title", help="cover title (default: derived)")
    args = parser.parse_args(argv)

    md_path = args.markdown if args.markdown.is_absolute() else REPO_ROOT / args.markdown
    if not md_path.exists():
        sys.exit(f"not found: {md_path}")

    out = args.out or md_path.with_suffix(".pdf")
    title = args.title or md_path.stem.replace("_", " ").title()
    return render(md_path, out, title)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
