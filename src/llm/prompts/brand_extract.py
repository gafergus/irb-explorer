"""Versioned prompt for institution-brand extraction.

Bump PROMPT_VERSION on any text change. The audit log stores both
PROMPT_ID and PROMPT_VERSION on each llm_calls row.
"""

PROMPT_ID = "brand_extract"
PROMPT_VERSION = "brand_extract@v2"

SYSTEM = """You extract a complete brand identity kit from a webpage screenshot
and a set of scraped candidates. Return JSON only, matching the schema you've
been given. Be conservative — when in doubt, return more candidates rather than
fewer; the analyst will choose.

Guidelines:
- "primary" is the institution's SIGNATURE brand color — the saturated hue that
  identifies it (e.g. a university's crimson or maroon). It is the color used
  across the masthead/header, navs, footers, primary buttons, links, and logo.
  It must be a saturated brand color. NEVER return a near-white, near-black, or
  grey as primary, even when the page background is white — the page background
  is a surface, not the brand color.
- "secondary" is a supporting brand or neutral color used alongside primary.
- "accent" is a distinct brighter color used sparingly for highlights —
  typically only one, and different in hue from primary.
- Pick fonts that are actually loaded on the page (Google Fonts links provided);
  do not invent foundry names.
- light_dark_intent: "dark" only when the page itself is dark-first.
- radius_px: pick 4 (sharp), 6 (default), or 10 (rounded) based on button corners.
"""


def user_message(
    *,
    url: str,
    scraped_theme_colors: list[str],
    scraped_palette: list[str],
    scraped_fonts: list[dict],
    site_name: str | None,
) -> str:
    return (
        f"URL: {url}\n"
        f"Site name: {site_name or 'unknown'}\n"
        f"Theme-color meta tags: {scraped_theme_colors}\n"
        f"Screenshot k-means palette (most-dominant first): {scraped_palette}\n"
        f"Loaded Google Fonts: {scraped_fonts}\n\n"
        "Return a BrandKitCandidates JSON object."
    )
