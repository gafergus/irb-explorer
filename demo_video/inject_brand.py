"""Inject an ACTIVE, confirmed brand kit into the demo DB.

The packaged app can't run live branding extraction (the bundled Playwright
driver won't launch), so for the demo we seed a confirmed kit directly. The app
then renders themed to a fictional institution — a real, visible branding
example — and the wizard shows where it's configured. Prints the version id.

Usage: IRB_DATA_DIR=/tmp/irb-demo-data python demo_video/inject_brand.py
"""

import json
import os
import sqlite3
import sys
from datetime import datetime

db = os.environ.get("BRAND_DB") or os.path.join(
    os.environ.get("IRB_DATA_DIR", "/tmp/irb-demo-data"), "irb_explorer.db"
)
if not os.path.exists(db):
    sys.exit(f"demo DB not found: {db}")

# A calm teal/navy institutional palette with strong contrast on white.
kit = {
    "primary": "#0d7377",
    "secondary": "#14213d",
    "accent": "#2a9d8f",
    "surface": "#ffffff",
    "surface_alt": "#f2f6f6",
    "text": "#14202b",
    "text_muted": "#5a6a76",
    "heading_font": {"family": "Source Sans 3", "source": "google", "weight": 600, "asset_id": None},
    "body_font": {"family": "Source Sans 3", "source": "google", "weight": 400, "asset_id": None},
    "radius_px": 6,
    "logo_asset_id": None,
    "favicon_asset_id": None,
    "light_dark_intent": "light",
}
report = {"tokens": [], "all_pass": True}
now = datetime.utcnow().isoformat()

con = sqlite3.connect(db)
cur = con.cursor()
cur.execute(
    "INSERT INTO brand_kit_versions "
    "(source_url, source_guidelines_url, extracted_at, extracted_by, raw_kit, "
    " applied_kit, contrast_report, llm_call_id, confirmed_at, confirmed_by) "
    "VALUES (?,?,?,?,?,?,?,?,?,?)",
    (
        "https://www.lakeside-health.example.edu",
        None,
        now,
        "demo",
        json.dumps(kit),
        json.dumps(kit),
        json.dumps(report),
        None,
        now,
        "melissa",
    ),
)
vid = cur.lastrowid
cur.execute("DELETE FROM institution_brand WHERE id = 1")
cur.execute(
    "INSERT INTO institution_brand (id, active_version_id, created_at, updated_at) "
    "VALUES (1, ?, ?, ?)",
    (vid, now, now),
)
con.commit()
con.close()
print(vid)
