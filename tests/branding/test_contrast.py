from branding.contrast import contrast_ratio, evaluate_kit_against_surface, suggest_substitute
from branding.models import BrandKit, FontRef


def test_contrast_ratio_known_values():
    # WCAG spec table: black on white = 21:1
    assert contrast_ratio("#000000", "#ffffff") == 21.0
    # gold on white should fail AA (< 4.5)
    assert contrast_ratio("#d4a017", "#ffffff") < 4.5


def test_suggest_substitute_returns_passing_color_in_same_hue():
    sub = suggest_substitute("#d4a017", background="#ffffff", min_ratio=4.5)
    assert contrast_ratio(sub, "#ffffff") >= 4.5
    # hue is roughly preserved (within 20° in HSL)
    from colorsys import rgb_to_hls
    def hue(h):
        r, g, b = int(h[1:3],16)/255, int(h[3:5],16)/255, int(h[5:7],16)/255
        return rgb_to_hls(r,g,b)[0] * 360
    assert abs(hue(sub) - hue("#d4a017")) < 20


def _kit(primary="#a51c30", accent="#7a5c0d"):
    return BrandKit(
        primary=primary, secondary="#1e1e1e", accent=accent,
        surface="#ffffff", surface_alt="#f7f7f7",
        text="#111827", text_muted="#6b7280",
        heading_font=FontRef(family="Inter", source="google", weight=700),
        body_font=FontRef(family="Inter", source="google", weight=400),
        radius_px=6, logo_asset_id=None, favicon_asset_id=None,
        light_dark_intent="light",
    )


def test_evaluate_kit_flags_failing_tokens():
    kit = _kit(accent="#d4a017")
    report = evaluate_kit_against_surface(kit)
    assert report["all_pass"] is False
    failing = [t["token"] for t in report["tokens"] if not t["passes_aa"]]
    assert "accent_on_surface" in failing


def test_evaluate_kit_all_pass_for_good_kit():
    report = evaluate_kit_against_surface(_kit())
    assert report["all_pass"] is True
