import pytest
from pydantic import ValidationError

from branding.models import BrandKit, FontRef, HexColor


def test_hex_color_accepts_lowercase_and_uppercase():
    BrandKit(
        primary="#a51c30",
        secondary="#1E1E1E",
        accent="#7a5c0d",
        surface="#ffffff",
        surface_alt="#f7f7f7",
        text="#111827",
        text_muted="#6b7280",
        heading_font=FontRef(family="Crimson Text", source="google", weight=700),
        body_font=FontRef(family="Inter", source="google", weight=400),
        radius_px=6,
        logo_asset_id=None,
        favicon_asset_id=None,
        light_dark_intent="light",
    )


def test_hex_color_rejects_garbage():
    with pytest.raises(ValidationError):
        HexColor.validate("not-a-color", None)


def test_radius_only_accepts_4_6_10():
    with pytest.raises(ValidationError):
        BrandKit(
            primary="#000000", secondary="#000000", accent="#000000",
            surface="#ffffff", surface_alt="#ffffff",
            text="#000000", text_muted="#000000",
            heading_font=FontRef(family="X", source="system", weight=400),
            body_font=FontRef(family="X", source="system", weight=400),
            radius_px=8,  # invalid
            logo_asset_id=None, favicon_asset_id=None,
            light_dark_intent="light",
        )
