#!/usr/bin/env python
"""Re-run extraction against the active kit's source_url and report drift.

Never failing per spec §refresh policy — informational only. Writes
brand.drift_detected to audit_events; exits 0 either way."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from audit.log import record_event
from branding.pipeline import extract_and_score
from db.models import BrandKitVersion, InstitutionBrand
from db.session import SessionLocal


def main() -> int:
    with SessionLocal() as s:
        brand = s.get(InstitutionBrand, 1)
        if brand is None or brand.active_version_id is None:
            print("No active brand kit — nothing to verify.")
            return 0
        active = s.get(BrandKitVersion, brand.active_version_id)
        source = active.source_url
        active_kit = active.applied_kit

    new_version_id = extract_and_score(source)
    with SessionLocal() as s:
        new_v = s.get(BrandKitVersion, new_version_id)
        drift_keys = [
            k for k in ("primary", "secondary", "accent", "heading_font", "body_font", "radius_px")
            if active_kit.get(k) != new_v.applied_kit.get(k)
        ]
    record_event(
        event_type="brand.drift_detected" if drift_keys else "brand.drift_check_clean",
        payload={
            "source_url": source,
            "drift_keys": drift_keys,
            "candidate_version_id": new_version_id,
        },
    )
    print(json.dumps({"drift_keys": drift_keys, "candidate_version_id": new_version_id}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
