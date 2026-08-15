#!/usr/bin/env python3
"""Fetch the SME-approved OHRP guidance documents into `corpus/ohrp_guidance/`.

Operator-driven (like `scripts/refresh_corpus.py`); never runs in CI. The
committed markdown files are the pinned corpus — this script exists so an
operator can re-pin them when OHRP revises a page.

Scope: the three documents the SMEs approved in answer packet A2
(2026-06-10). UP / continuing-review guidance comes in later cycles —
do not add documents here without SME sign-off.

Behavior:
- Fetches each guidance page from hhs.gov (browser-like headers — the HHS
  CDN rejects default client user agents).
- Extracts the main content region (`main div.l-sidebar__main`), dropping
  navigation chrome, search forms, and "Content last reviewed" footers.
- Converts to markdown preserving heading structure, with frontmatter
  (section_id, citation, version, source_url, retrieved) matching the
  `corpus/cfr_45_46/` convention. Idempotent — only rewrites files when
  the body changes (modulo the volatile `retrieved`/`version` lines).
- Runs the citation validator at the end and exits non-zero on failure.
- Does NOT bump `corpus/VERSION` — per corpus/ohrp_guidance/README.md the
  version bump follows SME content review; bump it in the same commit
  that lands the refreshed text.

Run:  python scripts/fetch_ohrp_guidance.py [--date YYYY-MM-DD]
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date as _date
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, NavigableString, Tag

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

OHRP_DIR = REPO_ROOT / "corpus" / "ohrp_guidance"
BASE_URL = "https://www.hhs.gov"

# The HHS CDN returns 403 to non-browser user agents.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/137.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_DROP_TAGS = {"form", "script", "style", "noscript", "nav", "aside", "iframe"}
_ROMAN_HEADING_RE = re.compile(r"^[IVX]+\.\s")
_LETTER_HEADING_RE = re.compile(r"^[A-Z]\.\s")
_VOLATILE_FRONTMATTER_RE = re.compile(r"^(version|retrieved): .*$", re.MULTILINE)


@dataclass(slots=True, frozen=True)
class GuidanceDoc:
    section_id: str
    filename: str
    url: str
    citation: str
    # The 2008 engagement guidance marks its section headings as bold-only
    # paragraphs ("I. Background", "A. Institutions Engaged …") rather than
    # h2/h3 elements; promote those to markdown headings.
    promote_bold_headings: bool = False


# A2-approved document set (SME answer packet, 2026-06-10).
DOCS: tuple[GuidanceDoc, ...] = (
    GuidanceDoc(
        section_id="OHRP_GUIDANCE_engagement",
        filename="ohrp_engagement_of_institutions.md",
        url=(
            "https://www.hhs.gov/ohrp/regulations-and-policy/guidance/"
            "guidance-on-engagement-of-institutions/index.html"
        ),
        citation=(
            "OHRP Guidance: Engagement of Institutions in "
            "Human Subjects Research (2008)"
        ),
        promote_bold_headings=True,
    ),
    GuidanceDoc(
        section_id="OHRP_GUIDANCE_informed_consent_faq",
        filename="ohrp_informed_consent_faq.md",
        url=(
            "https://www.hhs.gov/ohrp/regulations-and-policy/guidance/"
            "faq/informed-consent/index.html"
        ),
        citation="OHRP Guidance: Informed Consent FAQs",
    ),
    GuidanceDoc(
        # SME-referenced URL for the vulnerable-populations FAQs is the FAQ
        # index page (the per-population FAQs — Children, Prisoner Research —
        # hang off it). Captured as referenced; see corpus/ohrp_guidance/README.md.
        section_id="OHRP_GUIDANCE_vulnerable_populations_faq",
        filename="ohrp_vulnerable_populations_faq.md",
        url="https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/index.html",
        citation="OHRP Guidance: Frequently Asked Questions (index)",
    ),
    GuidanceDoc(
        # Added 2026-08-15 under SME ask 1.1 — the SME named this URL directly
        # ("OHRP has an excellent FAQ that should be referenced") as the
        # authority for WHEN limited IRB review is triggered. It anchors the
        # `limited_irb_review` check, which runs for exempt submissions only.
        section_id="OHRP_GUIDANCE_limited_irb_review_faq",
        filename="ohrp_limited_irb_review_faq.md",
        url=(
            "https://www.hhs.gov/ohrp/regulations-and-policy/"
            "requests-for-comments/draft-guidance-frequently-asked-questions-"
            "limited-institutional-review-board-review-related-exemptions/"
            "index.html"
        ),
        citation=(
            "OHRP Draft Guidance: Frequently Asked Questions — Limited "
            "Institutional Review Board Review and Related Exemptions"
        ),
    ),
)


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _pad(raw: str, rendered: str) -> str:
    """Re-attach the whitespace that surrounded ``raw`` to ``rendered``."""
    if not rendered:
        return ""
    prefix = " " if raw[:1].isspace() else ""
    suffix = " " if raw[-1:].isspace() else ""
    return prefix + rendered + suffix


def _inline(el: Tag, base_url: str) -> str:
    """Render a tag's children as inline markdown."""
    parts: list[str] = []
    for child in el.children:
        if isinstance(child, NavigableString):
            parts.append(_collapse_ws(str(child)))
            continue
        if not isinstance(child, Tag) or child.name in _DROP_TAGS:
            continue
        if child.name == "br":
            parts.append("\n")
        elif child.name in {"strong", "b"}:
            raw = _inline(child, base_url)
            text = raw.strip()
            parts.append(_pad(raw, f"**{text}**" if text else ""))
        elif child.name in {"em", "i"}:
            raw = _inline(child, base_url)
            text = raw.strip()
            parts.append(_pad(raw, f"*{text}*" if text else ""))
        elif child.name == "a":
            raw = _inline(child, base_url)
            text = raw.strip()
            href = child.get("href") or ""
            if text and href and not href.startswith(("#", "javascript:")):
                parts.append(_pad(raw, f"[{text}]({urljoin(base_url, href)})"))
            else:
                parts.append(_pad(raw, text))
        else:
            parts.append(_inline(child, base_url))
    return "".join(parts)


def _li_segments(li: Tag, base_url: str, indent: int) -> list[tuple[str, object]]:
    """Split an <li> into in-order ("text", str) / ("lines", list[str]) segments."""
    segments: list[tuple[str, object]] = []
    run: list[str] = []

    def flush_run() -> None:
        text = " ".join(p for p in run if p).replace("\n", " ").strip()
        run.clear()
        if text:
            segments.append(("text", text))

    for child in li.children:
        if isinstance(child, Tag) and child.name in {"ol", "ul"}:
            flush_run()
            segments.append(("lines", _render_list(child, base_url, indent + 1)))
        elif isinstance(child, Tag) and child.name == "p":
            run.append(_inline(child, base_url).strip())
            flush_run()
        elif isinstance(child, NavigableString):
            run.append(_collapse_ws(str(child)).strip())
        elif isinstance(child, Tag) and child.name not in _DROP_TAGS:
            run.append(_inline(child, base_url).strip())
    flush_run()
    return segments


def _render_list(el: Tag, base_url: str, indent: int = 0) -> list[str]:
    lines: list[str] = []
    ordered = el.name == "ol"
    pad = "    " * indent
    for i, li in enumerate(el.find_all("li", recursive=False), 1):
        marker = f"{i}." if ordered else "-"
        first_emitted = False
        for kind, value in _li_segments(li, base_url, indent):
            if kind == "lines":
                if not first_emitted:
                    lines.append(f"{pad}{marker} ")
                    first_emitted = True
                lines.extend(value)  # type: ignore[arg-type]
            else:
                prefix = pad + "    " if first_emitted else f"{pad}{marker} "
                lines.append(prefix + str(value))
                first_emitted = True
        if not first_emitted:
            lines.append(f"{pad}{marker} ")
    return lines


def _is_bold_only_paragraph(p: Tag) -> bool:
    text = p.get_text(" ", strip=True)
    bold_text = " ".join(s.get_text(" ", strip=True) for s in p.find_all(["strong", "b"]))
    return bool(text) and len(text) < 120 and _collapse_ws(bold_text) == _collapse_ws(text)


def _render_paragraph(p: Tag, base_url: str, promote_bold_headings: bool) -> str:
    if promote_bold_headings and _is_bold_only_paragraph(p):
        text = p.get_text(" ", strip=True)
        if _ROMAN_HEADING_RE.match(text):
            return f"## {text}"
        if _LETTER_HEADING_RE.match(text):
            return f"### {text}"
    return _inline(p, base_url).strip()


def _should_drop(el: Tag) -> bool:
    if el.name in _DROP_TAGS:
        return True
    if "hidden" in (el.get("class") or []):
        return True
    if el.name == "div" and el.get_text(" ", strip=True).startswith("Content last reviewed"):
        return True
    return False


def _render_blocks(
    el: Tag, base_url: str, promote_bold_headings: bool, out: list[str]
) -> None:
    """Walk the content tree, appending markdown blocks to ``out``."""
    for child in el.children:
        if not isinstance(child, Tag) or _should_drop(child):
            continue
        if child.name in {"h1", "h2", "h3", "h4", "h5"}:
            level = int(child.name[1])
            text = _collapse_ws(child.get_text(" ", strip=True))
            if text:
                out.append("#" * level + f" {text}")
        elif child.name == "p":
            block = _render_paragraph(child, base_url, promote_bold_headings)
            if block:
                out.append(block)
        elif child.name in {"ol", "ul"}:
            lines = _render_list(child, base_url)
            if lines:
                out.append("\n".join(lines))
        elif child.name == "hr":
            out.append("---")
        elif child.name == "blockquote":
            text = _inline(child, base_url).strip()
            if text:
                out.append("\n".join(f"> {line}" for line in text.splitlines()))
        else:
            # Container (div / section / article / span …) — recurse.
            _render_blocks(child, base_url, promote_bold_headings, out)


def _extract_markdown(html: str, doc: GuidanceDoc) -> str:
    soup = BeautifulSoup(html, "lxml")
    content = soup.select_one("main div.l-sidebar__main")
    if content is None:
        raise RuntimeError(
            f"{doc.url}: content region 'main div.l-sidebar__main' not found — "
            "the HHS page template changed; update the extractor."
        )
    blocks: list[str] = []
    _render_blocks(content, doc.url, doc.promote_bold_headings, blocks)
    if not any(b.startswith("# ") for b in blocks):
        raise RuntimeError(f"{doc.url}: no h1 found in content region")
    return "\n\n".join(blocks).strip() + "\n"


def _format_file(doc: GuidanceDoc, body_md: str, retrieved: str) -> str:
    frontmatter = [
        "---",
        f'section_id: "{doc.section_id}"',
        f'citation: "{doc.citation}"',
        f'version: "ohrp-{retrieved}"',
        f'source_url: "{doc.url}"',
        f'retrieved: "{retrieved}"',
        "---",
        "",
    ]
    return "\n".join(frontmatter) + body_md


_FRONTMATTER_BLOCK_RE = re.compile(r"\A(---\n.*?\n---\n)", re.DOTALL)


def _strip_volatile(text: str) -> str:
    """Strip version/retrieved lines from the frontmatter block only.

    Lines whose values change on every fetch (``version:`` and ``retrieved:``)
    are removed from the opening ``---…---`` block before comparison, so a
    pure date-bump does not trigger a rewrite.  Body lines that happen to start
    with those words are intentionally left alone.
    """
    def _redact_fm(m: re.Match[str]) -> str:
        return _VOLATILE_FRONTMATTER_RE.sub("", m.group(1))

    return _FRONTMATTER_BLOCK_RE.sub(_redact_fm, text, count=1)


def _body_changed(path: Path, new_text: str) -> bool:
    """Compare ignoring the volatile version/retrieved frontmatter lines."""
    if not path.exists():
        return True
    return _strip_volatile(path.read_text()) != _strip_volatile(new_text)


def _fetch(client: httpx.Client, url: str) -> str:
    response = client.get(url)
    response.raise_for_status()
    return response.text


def _run_validator() -> int:
    """Re-run the citation validator in-process against the rewritten files."""
    from corpus.check_mapping import _cli_validate
    from corpus.check_mapping import clear_cache as cm_clear
    from corpus.loader import clear_cache as loader_clear

    loader_clear()
    cm_clear()
    return _cli_validate()


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--date", default=None, help="Override retrieved date (YYYY-MM-DD)"
    )
    args = parser.parse_args(argv)
    retrieved = args.date or _date.today().isoformat()

    print(f"Fetching OHRP guidance from hhs.gov (retrieved date {retrieved}) …")
    OHRP_DIR.mkdir(parents=True, exist_ok=True)
    any_changed = False

    errors: list[tuple[str, Exception]] = []
    with httpx.Client(headers=_HEADERS, follow_redirects=True, timeout=30) as client:
        for doc in DOCS:
            try:
                html = _fetch(client, doc.url)
                body_md = _extract_markdown(html, doc)
                text = _format_file(doc, body_md, retrieved)
                target = OHRP_DIR / doc.filename
                if _body_changed(target, text):
                    target.write_text(text)
                    any_changed = True
                    print(f"  [written  ] {doc.filename} ({len(text)} bytes)")
                else:
                    print(f"  [unchanged] {doc.filename}")
            except Exception as exc:  # noqa: BLE001
                errors.append((doc.filename, exc))
                print(f"  [ERROR    ] {doc.filename}: {exc}", file=sys.stderr)

    if any_changed:
        print(
            "Content changed — get SME review, then bump corpus/VERSION in the "
            "same commit (see corpus/ohrp_guidance/README.md)."
        )

    if errors:
        print(
            f"\n{len(errors)}/{len(DOCS)} document(s) failed to fetch:",
            file=sys.stderr,
        )
        for filename, exc in errors:
            print(f"  {filename}: {exc}", file=sys.stderr)

    print("Running citation validator…")
    rc = _run_validator()
    if rc != 0:
        print("VALIDATOR FAILED — refreshed guidance broke citation resolution.", file=sys.stderr)

    if errors:
        return 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
