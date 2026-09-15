"""Versioned prompt for institution-brand extraction.

Bump PROMPT_VERSION on any text change. The audit log stores both
PROMPT_ID and PROMPT_VERSION on each llm_calls row.
"""

PROMPT_ID = "brand_extract"
PROMPT_VERSION = "brand_extract@v3"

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

Output ONLY the JSON object. No prose before or after it. No markdown fences.
Colour candidates are lists of hex strings, NOT objects -- put any explanation
in `rationale`, once, not beside each colour.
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
        "Return ONLY a JSON object matching this schema exactly:\n"
        f"{_RESPONSE_SCHEMA}\n\n"
        "A valid example of the shape (values are illustrative):\n"
        f"{_EXAMPLE}"
    )


# The schema is rendered INTO the prompt, not merely referred to. Until v3 the
# system prompt said "matching the schema you've been given" and gave none;
# the user prompt ended "Return a BrandKitCandidates JSON object", a class name
# the model has never seen. Told to be explanatory, it returned `{hex, reason}`
# per colour, validation refused it with 17 errors, and the pipeline fell back
# to scraped colours without anyone knowing the vision step had run at all.
# Reproduced 2026-09-15 against tulane.edu with a working browser and key.
def _schema_text() -> str:
    import json

    from branding.models import BrandKitCandidates

    schema = BrandKitCandidates.model_json_schema()
    # `$defs` (FontRef) are inlined by pydantic as refs; the model reads the
    # example for the nested shape, the schema for the field list and types.
    return json.dumps(schema, indent=1)


_RESPONSE_SCHEMA = _schema_text()

_EXAMPLE = """{
 "primary_candidates": ["#006747", "#00543c"],
 "secondary_candidates": ["#1f2a44"],
 "accent_candidates": ["#f2a900"],
 "heading_font_candidates": [{"family": "Georgia", "source": "system", "weight": 700, "asset_id": null}],
 "body_font_candidates": [{"family": "Inter", "source": "google", "weight": 400, "asset_id": null}],
 "light_dark_intent": "light",
 "radius_px": 6,
 "rationale": "Green masthead and primary buttons; gold used only on the call-to-action."
}"""
