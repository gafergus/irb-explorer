"""HTTP routes for institution branding (read-only + admin).

**Two routers, because this file is genuinely two scopes.** The wizard is
install-wide admin (:func:`require_system_admin`) *and* gated on the
BRAND_ADMIN_ENABLED flag — the flag controls whether the wizard is present at
all, the role check controls who can use it once present. The two read routes
(`get_asset`, `get_active_brand`) stay public: the active theme renders on
every page load, before sign-in. A single router could not state both rules,
so `router` carries the public reads and `admin_router` carries the wizard,
with its access rule declared once at the router rather than repeated on each
route.
"""
from __future__ import annotations

import re
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, HttpUrl, field_validator
from sqlalchemy import select

from audit.log import record_event
from auth.dependency import require_system_admin
from branding.contrast import evaluate_kit_against_surface
from branding.css import render_css_variables
from branding.extractor import BrandingBrowserUnavailable
from branding.models import BrandKit
from branding.pipeline import extract_and_score
from config import get_settings
from db.models import BrandAsset, BrandKitVersion, InstitutionBrand
from db.session import SessionLocal
from outbound_urls import UnsafeOutboundURLError
from urls import ensure_scheme

#: Public: the active theme and its assets, fetched on every page load.
router = APIRouter()


def _resolve_asset_url(session, asset_id: int | None) -> str | None:
    """Convert a brand_assets.id to the public /api/brand/assets/{sha256} URL."""
    if asset_id is None:
        return None
    asset = session.get(BrandAsset, asset_id)
    if asset is None:
        return None
    return f"/api/brand/assets/{asset.sha256}"


def _require_wizard_enabled() -> None:
    # Feature gate: whether the wizard exists at all (read from .env /
    # environment through get_settings(), not os.environ — a value set only
    # in .env never lands in os.environ). Declared as a dependency (not
    # called from inside the handler body) and ordered *before* the role
    # check below so disabled -> 404 regardless of role — a non-admin can't
    # use a 403 to confirm the route exists while the flag is off.
    if not get_settings().brand_admin_enabled:
        raise HTTPException(status_code=404, detail="not found")


#: The wizard. Flag first, then role, for the reason above.
admin_router = APIRouter(
    dependencies=[
        Depends(_require_wizard_enabled),
        Depends(require_system_admin()),
    ],
)


def _supply_missing_scheme(value: object) -> object:
    """Accept a bare domain (`nyspi.org`) where a URL is expected.

    The wizard asks for "the institution's website URL" and operators type what
    they'd type into a browser bar. Without this, `HttpUrl` rejects it at
    REQUEST-VALIDATION time — before the route body runs — so the response is a
    422 whose `detail` is Pydantic's list of errors rather than a string. The
    frontend only rendered string details, so the operator saw a contentless
    "Extraction failed (422)." with nothing to act on.

    Only a *missing* scheme is supplied; an explicit `http://` is left alone
    rather than silently upgraded (see :mod:`urls`).
    """
    if not isinstance(value, str):
        return value
    # Blank means "absent" here — guidelines_url is optional, and an empty
    # string would otherwise fail HttpUrl validation instead of being skipped.
    return ensure_scheme(value) or None


class ExtractRequest(BaseModel):
    url: HttpUrl
    guidelines_url: HttpUrl | None = None

    _normalize_urls = field_validator("url", "guidelines_url", mode="before")(
        _supply_missing_scheme
    )


@admin_router.get("/api/admin/brand/browser")
def get_browser_status() -> dict:
    """Whether branding extraction has the headless browser it needs.

    The wizard calls this before offering the URL field, so an analyst learns
    a 90 MB download is pending BEFORE typing their institution's address and
    pressing a button that fails.
    """
    from branding.browser_install import browser_is_installed, browsers_dir

    installed = browser_is_installed()
    return {
        "installed": installed,
        "path": str(browsers_dir()),
        "detail": (
            "Ready."
            if installed
            else (
                "Branding extraction needs a headless browser. This is a "
                "one-time download of about 90 MB."
            )
        ),
    }


@admin_router.post("/api/admin/brand/browser/install")
def post_browser_install() -> dict:
    """Download the headless browser. Idempotent; safe to retry.

    Synchronous on purpose. It is a one-time setup step an analyst is sitting
    in front of, and a background task would need progress plumbing to tell
    them anything useful — whereas a request that returns when it is done
    tells them exactly that.
    """
    from branding.browser_install import install_browser

    result = install_browser()
    record_event(
        event_type="brand.browser_install",
        payload={"ok": result.ok, "detail": result.detail[:200]},
    )
    if not result.ok:
        raise HTTPException(status_code=503, detail=result.detail)
    return {"ok": True, "detail": result.detail}


@admin_router.post("/api/admin/brand/extract")
def post_extract(
    req: ExtractRequest, bg: BackgroundTasks
) -> dict:
    # Sync invocation for now — easier to wire the wizard's status polling.
    # Move to background after R8 when Arq lands (mirrors pipeline.py pattern).
    try:
        version_id = extract_and_score(
            str(req.url), guidelines_url=str(req.guidelines_url) if req.guidelines_url else None
        )
    except BrandingBrowserUnavailable as exc:
        # e.g. the bundled Playwright driver can't start in the frozen desktop
        # app — surface a clear message instead of hanging or a bare 500.
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except UnsafeOutboundURLError as exc:
        # The SSRF guard refused the URL -- loopback, link-local, a private
        # range, or a name resolving to one. Correct behaviour, but until
        # 2026-09-16 it surfaced as a bare 500, which reads as "the feature is
        # broken" rather than "that address is not allowed". 422: the request
        # was understood and the URL is the thing that is wrong.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"version_id": version_id}


@admin_router.get("/api/admin/brand/extract/{version_id}")
def get_extract_status(version_id: int) -> dict:
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        if v is None:
            raise HTTPException(status_code=404, detail="version not found")
        return {
            "version_id": v.id,
            "status": "ready" if v.confirmed_at is None else "confirmed",
            "raw_kit": v.raw_kit,
            "applied_kit": v.applied_kit,
            "contrast_report": v.contrast_report,
        }


class ConfirmRequest(BaseModel):
    applied_kit: dict
    per_token_decisions: list[dict] = []  # forward-compat audit payload

    #: Confirm a kit whose colours fail the WCAG-AA contrast check.
    #:
    #: SME ask 8.2 Q4 (2026-08-15) asked whether refusing every failing
    #: combination was the right policy, or whether an institution whose brand
    #: colour happens to fail needs an override. The answer was "Override."
    #:
    #: This modifies hard constraint #7, which previously read "refuses any
    #: failing token" with no exception. The constraint now reads: the default
    #: is refusal, and an override is an explicit, acknowledged, audited act.
    #: Three things make that a narrowing rather than a hole — the flag must be
    #: sent deliberately (it cannot be reached by retrying), the failing tokens
    #: and their measured ratios go into the audit payload, and the kit is
    #: marked as overridden wherever it is displayed.
    override_contrast_failures: bool = False

    #: Why. Required when overriding: an override with no reason is
    #: indistinguishable from a mis-click six months later.
    override_reason: str = ""


@admin_router.post("/api/admin/brand/version/{version_id}/confirm")
def post_confirm(
    version_id: int, req: ConfirmRequest
) -> dict:
    kit = BrandKit.model_validate(req.applied_kit)
    report = evaluate_kit_against_surface(kit)
    failing = [t["token"] for t in report["tokens"] if not t["passes_aa"]]
    overridden = False
    if not report["all_pass"]:
        if not req.override_contrast_failures:
            raise HTTPException(status_code=422, detail=f"AA failures: {failing}")
        if not req.override_reason.strip():
            raise HTTPException(
                status_code=422,
                detail=(
                    "override_reason is required when confirming a kit that "
                    "fails the contrast check"
                ),
            )
        overridden = True

    with SessionLocal() as s:
        version = s.get(BrandKitVersion, version_id)
        if version is None:
            raise HTTPException(status_code=404, detail="version not found")
        version.applied_kit = kit.model_dump(mode="json")
        version.contrast_report = report
        version.confirmed_at = datetime.utcnow()
        brand = s.get(InstitutionBrand, 1)
        if brand is None:
            brand = InstitutionBrand(id=1, active_version_id=version_id)
            s.add(brand)
        else:
            brand.active_version_id = version_id
        s.commit()
        for decision in req.per_token_decisions:
            record_event(
                event_type="brand.token_chosen",
                payload={"version_id": version_id, **decision},
            )
        record_event(
            event_type="brand.kit_confirmed",
            payload={
                "version_id": version_id,
                "decisions": req.per_token_decisions,
                "contrast_overridden": overridden,
            },
        )
        if overridden:
            # A separate event, not a flag buried in the confirm payload: an
            # auditor asking "did anyone ship a kit that fails accessibility?"
            # should be able to answer it by filtering one event type. The
            # measured ratios go in so the answer is "yes, and by how much".
            record_event(
                event_type="brand.contrast_override",
                payload={
                    "version_id": version_id,
                    "failing_tokens": failing,
                    "ratios": {
                        t["token"]: t["ratio"]
                        for t in report["tokens"]
                        if not t["passes_aa"]
                    },
                    "reason": req.override_reason.strip(),
                },
            )
        return {
            "active_version_id": version_id,
            "contrast_overridden": overridden,
            "failing_tokens": failing if overridden else [],
        }


@router.get("/api/brand/assets/{sha256}")
def get_asset(sha256: str):
    if re.fullmatch(r"[0-9a-f]{64}", sha256) is None:
        raise HTTPException(status_code=404, detail="asset not found")
    with SessionLocal() as s:
        # sha256 is content-addressed, not unique: re-extracting the same site
        # inserts a fresh BrandAsset row per version pointing at one blob. Any
        # matching row serves the (identical) bytes — take the first.
        asset = s.execute(
            select(BrandAsset).where(BrandAsset.sha256 == sha256).limit(1)
        ).scalar_one_or_none()
        if asset is None:
            raise HTTPException(status_code=404, detail="asset not found")
    path = get_settings().storage_dir / "brand"
    match = next(path.glob(f"{sha256}.*"), None)
    if match is None:
        raise HTTPException(status_code=404, detail="blob missing")
    return FileResponse(
        path=match,
        media_type=asset.mime_type,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "X-Content-Type-Options": "nosniff",
        },
    )


@admin_router.get("/api/admin/brand/versions")
def list_versions() -> list[dict]:
    with SessionLocal() as s:
        rows = s.query(BrandKitVersion).order_by(BrandKitVersion.id.desc()).all()
        return [
            {
                "id": r.id,
                "source_url": r.source_url,
                "extracted_at": r.extracted_at.isoformat(),
                "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
            }
            for r in rows
        ]


@admin_router.post("/api/admin/brand/rollback/{version_id}")
def post_rollback(version_id: int) -> dict:
    with SessionLocal() as s:
        v = s.get(BrandKitVersion, version_id)
        if v is None or v.confirmed_at is None:
            raise HTTPException(status_code=404, detail="version not found or not confirmed")
        brand = s.get(InstitutionBrand, 1)
        if brand is None:
            raise HTTPException(status_code=409, detail="no active brand to roll back from")
        brand.active_version_id = version_id
        s.commit()
        record_event(event_type="brand.kit_rolled_back", payload={"version_id": version_id})
        return {"active_version_id": version_id}


@admin_router.post("/api/admin/brand/deactivate")
def post_deactivate() -> dict:
    """Clear the active brand pointer so the app falls back to its default
    (un-branded) theme. Versions are kept, so the analyst can re-apply one
    later via rollback. Idempotent when already on the default."""
    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        if brand is None or brand.active_version_id is None:
            return {"active_version_id": None}
        brand.active_version_id = None
        s.commit()
        record_event(event_type="brand.kit_deactivated", payload={})
    return {"active_version_id": None}


@router.get("/api/brand/active")
def get_active_brand() -> dict:
    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        if brand is None or brand.active_version_id is None:
            raise HTTPException(status_code=404, detail="no active brand kit")
        version = brand.active_version
        kit = BrandKit.model_validate(version.applied_kit)
        logo_url = _resolve_asset_url(s, kit.logo_asset_id)
        favicon_url = _resolve_asset_url(s, kit.favicon_asset_id)
        return {
            "kit": kit.model_dump(mode="json"),
            "css_variables": render_css_variables(kit),
            "version_id": version.id,
            "source_url": version.source_url,
            "logo_url": logo_url,
            "favicon_url": favicon_url,
        }
