"""Pure HTML/CSS scraper for brand candidates. No network, no browser.

Operates on already-rendered HTML (Playwright produces it in Task 8).
Kept browser-free so unit tests can run against fixture files.
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlparse


_GOOGLE_FONTS_HOST_RE = re.compile(r"fonts\.googleapis\.com/css2?")
_FAMILY_WEIGHT_RE = re.compile(r"([^:]+)(?::wght@([\d;]+))?")


def _parse_google_fonts_href(href: str) -> list[dict]:
    if not _GOOGLE_FONTS_HOST_RE.search(href):
        return []
    parsed = urlparse(href)
    qs = parse_qs(parsed.query, keep_blank_values=True)
    families: list[str] = qs.get("family", [])
    out = []
    for fam_str in families:
        m = _FAMILY_WEIGHT_RE.match(fam_str)
        if not m:
            continue
        family = m.group(1).replace("+", " ").strip()
        weights_str = m.group(2) or "400"
        weights = [int(w) for w in weights_str.split(";") if w.isdigit()]
        for w in weights or [400]:
            out.append({"family": family, "source": "google", "weight": w})
    return out


class _ScrapeParser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__()
        self.base_url = base_url
        self.theme_colors: list[str] = []
        self.icons: list[dict] = []
        self.google_fonts: list[dict] = []
        self.og_image: str | None = None
        self.site_name: str | None = None
        self.title: str | None = None
        self._in_style = False
        self._style_buf: list[str] = []
        self._in_title = False
        self._title_buf: list[str] = []

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "meta":
            if attr.get("name") == "theme-color" and "content" in attr:
                self.theme_colors.append(attr["content"].lower())
            elif attr.get("property") == "og:image" and "content" in attr:
                self.og_image = attr["content"]
            elif attr.get("property") == "og:site_name" and "content" in attr:
                self.site_name = attr["content"]
        elif tag == "link":
            rel = attr.get("rel", "").lower()
            href = attr.get("href", "")
            if not href:
                return
            if "icon" in rel or rel == "apple-touch-icon":
                self.icons.append({
                    "href": urljoin(self.base_url, href),
                    "rel": rel,
                    "type": attr.get("type", ""),
                    "sizes": attr.get("sizes", ""),
                })
            if "fonts.googleapis.com" in href:
                self.google_fonts.extend(_parse_google_fonts_href(href))
        elif tag == "style":
            self._in_style = True
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "style":
            self._in_style = False
        elif tag == "title":
            self._in_title = False
            self.title = "".join(self._title_buf).strip() or None

    def handle_data(self, data):
        if self._in_style:
            self._style_buf.append(data)
        if self._in_title:
            self._title_buf.append(data)

    def finalize(self) -> None:
        css = "\n".join(self._style_buf)
        # Pick up hex colors used in CSS as additional candidates.
        for m in re.finditer(r"#([0-9a-fA-F]{6})\b", css):
            self.theme_colors.append("#" + m.group(1).lower())


def scrape_html(html: str, *, base_url: str) -> dict:
    parser = _ScrapeParser(base_url)
    parser.feed(html)
    parser.finalize()
    # de-dupe preserving order
    seen: set[str] = set()
    theme = [c for c in parser.theme_colors if not (c in seen or seen.add(c))]
    return {
        "theme_colors": theme,
        "icons": parser.icons,
        "google_fonts": parser.google_fonts,
        "og_image": parser.og_image,
        "site_name": parser.site_name or parser.title,
    }
