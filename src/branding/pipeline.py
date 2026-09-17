"""End-to-end brand extraction: render → scrape → palette → vision → contrast.

Runs as a FastAPI BackgroundTask. Writes a brand_kit_versions row with
confirmed_at = null; analyst confirms via the wizard.

**A fallback is recorded as a fallback.** SME round two (WP-6) reported that
branding "fails with no error": the vision call failed, the pipeline fell
back to scraped candidates, that fell back to ``#000000``, and the wizard
showed a black kit as if the site had been read. The only trace was a
``brand.extract_vision_failed`` audit event, which nobody opens the audit
trail to look for. Whatever the underlying cause, a fallback presented as a
result *is* the bug.

So ``raw_kit["extraction"]`` now says what happened, on the version itself,
where the wizard reads it (:func:`_extraction_record`). No migration:
``raw_kit`` is JSON. ``status: ok`` is written explicitly so a row from
before this change (no key) is distinguishable from a successful one.

**A render failure writes no version.** Render is where the HTML and the
screenshot come from; with neither there is nothing to scrape, sample or
show the model, and a kit "built from fallbacks" would be built from
nothing. That failure propagates — as :class:`BrandingBrowserUnavailable`
when the browser is the problem, which the route turns into a 503 whose
message names the fix — rather than becoming a black kit with a notice.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Literal

from audit.log import record_event
from branding.assets import fetch_and_store_asset
from branding.contrast import evaluate_kit_against_surface
from branding.extractor import render_page
from branding.models import BrandKit, BrandKitCandidates
from branding.palette import sample_palette
from branding.roles import choose_primary
from branding.scraper import scrape_html
from db.models import BrandKitVersion
from db.session import SessionLocal
from llm import client as llm_client
from llm.prompts import brand_extract

#: The vision model. Hardcoded, and it bypasses `LLMSettings` — every other
#: LLM call in the product picks its provider and model from the settings
#: store, and this one does not. It resolves today, so it is left alone here;
#: routing it through `LLMSettings` is a separate decision (it would need a
#: vision-capable default and a settings field), not part of WP-6.
_VISION_MODEL = "claude-opus-4-7"

#: How much of an exception's text goes on the version. Enough to read, not
#: enough to carry a provider's full response body into a JSON column.
_ERROR_CHARS = 300

ExtractionStatus = Literal["ok", "fallback_scraped", "fallback_default"]

_SYSTEM_INTER = {"family": "Inter", "source": "system", "weight": 400}


def _extraction_record(
    status: ExtractionStatus, *, stage: str | None = None, error: BaseException | None = None
) -> dict:
    """What `raw_kit["extraction"]` holds. The happy path writes `{"status":
    "ok"}` and nothing else; a fallback names the stage that failed, the
    exception class, and its message, capped."""
    record: dict = {"status": status}
    if error is not None:
        record["stage"] = stage
        record["error_type"] = type(error).__name__
        record["error"] = str(error)[:_ERROR_CHARS]
    return record


def _fallback_candidates(
    candidates: dict, palette: list[str], exc: BaseException
) -> tuple[BrandKitCandidates, ExtractionStatus]:
    """Build candidates without the model: scraped theme colour and palette
    first, and a plain default kit if those will not validate (a scraped
    `theme-color` is passed through unparsed and may not be a hex).

    Returns which of the two it managed, so the caller can record it. The
    status is the whole point — the kit this returns looks exactly like a
    result, and only the record says it is not one."""
    rationale = f"vision call failed; built from scraped candidates ({type(exc).__name__})"
    fallback_primary = (
        candidates["theme_colors"][0]
        if candidates["theme_colors"]
        else (palette[0] if palette else "#000000")
    )
    fallback_secondary = palette[1] if len(palette) > 1 else "#1e1e1e"
    fallback_accent = palette[2] if len(palette) > 2 else fallback_primary
    fonts = candidates["google_fonts"]
    fallback_font = fonts[0] if fonts else _SYSTEM_INTER
    fallback_body_font = fonts[1] if len(fonts) > 1 else fallback_font
    try:
        return (
            BrandKitCandidates(
                primary_candidates=[fallback_primary],
                secondary_candidates=[fallback_secondary],
                accent_candidates=[fallback_accent],
                heading_font_candidates=[fallback_font],
                body_font_candidates=[fallback_body_font],
                light_dark_intent="light",
                radius_px=6,
                rationale=rationale,
            ),
            "fallback_scraped",
        )
    except Exception:  # noqa: BLE001 - the scraped values did not validate
        return (
            BrandKitCandidates(
                primary_candidates=["#000000"],
                secondary_candidates=["#1e1e1e"],
                accent_candidates=["#000000"],
                heading_font_candidates=[_SYSTEM_INTER],
                body_font_candidates=[_SYSTEM_INTER],
                light_dark_intent="light",
                radius_px=6,
                rationale=rationale,
            ),
            "fallback_default",
        )


def extract_and_score(
    url: str,
    *,
    guidelines_url: str | None = None,
    render: Callable = render_page,
) -> int:
    """Run the full pipeline. Returns the new brand_kit_versions.id.
    Caller hands the id back to the wizard for Step 3 (token confirmation)."""

    record_event(event_type="brand.extract_started", payload={"url": url})

    # Not caught: see the module docstring. A version needs a page to be built
    # from, and the route already turns a missing browser into a 503 that
    # names the fix.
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
    try:
        vision = llm_client.call_vision(
            prompt_id=brand_extract.PROMPT_ID,
            prompt_version=brand_extract.PROMPT_VERSION,
            model=_VISION_MODEL,
            system=brand_extract.SYSTEM,
            user_text=user_text,
            image_png=rendered.screenshot_png,
        )
        cand = BrandKitCandidates.model_validate_json(vision.text)
        extraction = _extraction_record("ok")
    except Exception as exc:  # noqa: BLE001 - recorded, then fallen back from
        record_event(
            event_type="brand.extract_vision_failed",
            payload={"url": url, "error": str(exc)[:200]},
        )
        cand, status = _fallback_candidates(candidates, palette, exc)
        extraction = _extraction_record(status, stage="vision", error=exc)
        vision = None  # no llm_call_id to attach

    # Build a default applied_kit from the top candidate per token, with surfaces
    # derived from the light_dark_intent. Analyst will override in Step 3.
    if cand.light_dark_intent == "dark":
        surface, surface_alt, text, text_muted = "#0c0c10", "#1a1a22", "#e5e7eb", "#9ca3af"
    else:
        surface, surface_alt, text, text_muted = "#ffffff", "#f7f7f7", "#111827", "#6b7280"

    # Rectify the model's role assignment: the vision model frequently files
    # the institution's signature color under `secondary` and leaves a near-white
    # background swatch as `primary`. Promote the dominant brand color when so.
    primary = choose_primary(cand.primary_candidates[0], palette)
    if primary != cand.primary_candidates[0]:
        record_event(
            event_type="brand.primary_rectified",
            payload={
                "url": url,
                "model_primary": cand.primary_candidates[0],
                "chosen_primary": primary,
            },
        )

    applied = BrandKit(
        primary=primary,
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
            raw_kit={**cand.model_dump(mode="json"), "extraction": extraction},
            applied_kit=applied.model_dump(mode="json"),
            contrast_report=report,
            llm_call_id=vision.llm_call_id if vision else None,
        )
        s.add(version)
        s.flush()

        # Fetch the SVG logo (preferred) and favicon if present.  Try the next
        # candidate when an icon is unsafe or unavailable rather than silently
        # losing the brand because the first link was rejected.
        svg_icons = [i for i in candidates["icons"] if i.get("type") == "image/svg+xml"]
        any_icons = svg_icons + [i for i in candidates["icons"] if i not in svg_icons]
        for icon in any_icons[:10]:
            asset = fetch_and_store_asset(
                s, version_id=version.id, url=icon["href"], kind="logo"
            )
            if asset is not None:
                applied = applied.model_copy(update={"logo_asset_id": asset.id})
                version.applied_kit = applied.model_dump(mode="json")
                break
        s.commit()
        version_id = version.id

    record_event(
        event_type="brand.extract_completed",
        payload={
            "url": url,
            "version_id": version_id,
            "all_pass": report["all_pass"],
            "extraction_status": extraction["status"],
        },
    )
    return version_id
