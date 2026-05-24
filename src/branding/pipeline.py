"""End-to-end brand extraction: render → scrape → palette → vision → contrast.

Runs as a FastAPI BackgroundTask. Writes a brand_kit_versions row with
confirmed_at = null; analyst confirms via the wizard."""
from __future__ import annotations

from datetime import datetime
from typing import Callable

from audit.log import record_event
from branding.assets import fetch_and_store_asset
from branding.contrast import evaluate_kit_against_surface
from branding.extractor import render_page
from branding.models import BrandKit, BrandKitCandidates
from branding.palette import sample_palette
from branding.scraper import scrape_html
from db.models import BrandKitVersion
from db.session import SessionLocal
from llm import client as llm_client
from llm.prompts import brand_extract


def extract_and_score(
    url: str,
    *,
    guidelines_url: str | None = None,
    render: Callable = render_page,
) -> int:
    """Run the full pipeline. Returns the new brand_kit_versions.id.
    Caller hands the id back to the wizard for Step 3 (token confirmation)."""

    record_event(event_type="brand.extract_started", payload={"url": url})

    rendered = render(url)
    candidates = scrape_html(rendered.html, base_url=rendered.final_url)
    palette = sample_palette(rendered.screenshot_png, k=6)

    # Vision call via LLM gateway.
    user_text = brand_extract.user_message(
        url=rendered.final_url,
        scraped_theme_colors=candidates["theme_colors"],
        scraped_palette=palette,
        scraped_fonts=candidates["google_fonts"],
        site_name=candidates["site_name"],
    )
    vision = llm_client.call_vision(
        prompt_id=brand_extract.PROMPT_ID,
        prompt_version=brand_extract.PROMPT_VERSION,
        model="claude-opus-4-7",
        system=brand_extract.SYSTEM,
        user_text=user_text,
        image_png=rendered.screenshot_png,
    )
    cand = BrandKitCandidates.model_validate_json(vision.text)

    # Build a default applied_kit from the top candidate per token, with surfaces
    # derived from the light_dark_intent. Analyst will override in Step 3.
    if cand.light_dark_intent == "dark":
        surface, surface_alt, text, text_muted = "#0c0c10", "#1a1a22", "#e5e7eb", "#9ca3af"
    else:
        surface, surface_alt, text, text_muted = "#ffffff", "#f7f7f7", "#111827", "#6b7280"

    applied = BrandKit(
        primary=cand.primary_candidates[0],
        secondary=cand.secondary_candidates[0],
        accent=cand.accent_candidates[0],
        surface=surface,
        surface_alt=surface_alt,
        text=text,
        text_muted=text_muted,
        heading_font=cand.heading_font_candidates[0],
        body_font=cand.body_font_candidates[0],
        radius_px=cand.radius_px,
        logo_asset_id=None,
        favicon_asset_id=None,
        light_dark_intent=cand.light_dark_intent,
    )
    report = evaluate_kit_against_surface(applied)

    with SessionLocal() as s:
        version = BrandKitVersion(
            source_url=url,
            source_guidelines_url=guidelines_url,
            extracted_at=datetime.utcnow(),
            raw_kit=cand.model_dump(mode="json"),
            applied_kit=applied.model_dump(mode="json"),
            contrast_report=report,
            llm_call_id=vision.llm_call_id,
        )
        s.add(version)
        s.flush()

        # Fetch the SVG logo (preferred) and favicon if present.
        svg_icons = [i for i in candidates["icons"] if i.get("type") == "image/svg+xml"]
        any_icons = svg_icons or candidates["icons"]
        if any_icons:
            asset = fetch_and_store_asset(
                s, version_id=version.id, url=any_icons[0]["href"], kind="logo"
            )
            if asset is not None:
                applied = applied.model_copy(update={"logo_asset_id": asset.id})
                version.applied_kit = applied.model_dump(mode="json")
        s.commit()
        version_id = version.id

    record_event(
        event_type="brand.extract_completed",
        payload={"url": url, "version_id": version_id, "all_pass": report["all_pass"]},
    )
    return version_id
