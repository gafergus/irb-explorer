"""Versioned prompt for institution-brand extraction.

Bump PROMPT_VERSION on any text change. The audit log stores both
PROMPT_ID and PROMPT_VERSION on each llm_calls row.
"""

PROMPT_ID = "brand_extract"
PROMPT_VERSION = "brand_extract@v1"

SYSTEM = """You extract a complete brand identity kit from a webpage screenshot
and a set of scraped candidates. Return JSON only, matching the schema you've
been given. Be conservative — when in doubt, return more candidates rather than
fewer; the analyst will choose.

Guidelines:
- "primary" is the color used for the institution's main CTAs and logo;
  prefer it over hero-image background colors.
- "secondary" is a darker neutral used for chrome (navs, footers).
- "accent" is a brighter color used for highlights — typically only one.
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
