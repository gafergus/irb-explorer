"""WCAG-AA contrast math + hue-preserving substitute generator."""
from __future__ import annotations

import colorsys

import wcag_contrast_ratio as wcr

from .models import BrandKit

AA_TEXT = 4.5
AA_UI = 3.0


def _hex_to_rgb01(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255


def _rgb01_to_hex(r: float, g: float, b: float) -> str:
    return "#{:02x}{:02x}{:02x}".format(round(r * 255), round(g * 255), round(b * 255))


def contrast_ratio(foreground: str, background: str) -> float:
    return round(wcr.rgb(_hex_to_rgb01(foreground), _hex_to_rgb01(background)), 1)


def suggest_substitute(
    color: str, *, background: str, min_ratio: float = AA_TEXT
) -> str:
    """Walk the L (lightness) axis in HLS space toward whichever pole
    (darker or lighter than background) improves contrast, keeping hue +
    saturation constant. Returns the first hex that meets min_ratio."""
    r, g, b = _hex_to_rgb01(color)
    h, lit, sat = colorsys.rgb_to_hls(r, g, b)
    br, bg, bb = _hex_to_rgb01(background)
    _, bg_lit, _ = colorsys.rgb_to_hls(br, bg, bb)
    direction = -1 if bg_lit > 0.5 else 1  # darker on light bg, lighter on dark
    step = 0.02
    for _ in range(50):
        lit = max(0.0, min(1.0, lit + step * direction))
        nr, ng, nb = colorsys.hls_to_rgb(h, lit, sat)
        candidate = _rgb01_to_hex(nr, ng, nb)
        if contrast_ratio(candidate, background) >= min_ratio:
            return candidate
        if lit in (0.0, 1.0):
            break
    return _rgb01_to_hex(0, 0, 0) if direction == -1 else _rgb01_to_hex(1, 1, 1)


def evaluate_kit_against_surface(kit: BrandKit) -> dict:
    """Per-token AA report. Each token names the foreground/background pair
    being checked and which AA threshold applies (text vs UI)."""
    pairs = [
        ("primary_on_surface", kit.primary, kit.surface, AA_UI),
        ("white_on_primary",   kit.surface, kit.primary, AA_TEXT),
        ("secondary_on_surface", kit.secondary, kit.surface, AA_UI),
        ("accent_on_surface", kit.accent, kit.surface, AA_UI),
        ("text_on_surface", kit.text, kit.surface, AA_TEXT),
        ("text_muted_on_surface", kit.text_muted, kit.surface, AA_TEXT),
        ("text_on_surface_alt", kit.text, kit.surface_alt, AA_TEXT),
    ]
    tokens = []
    for name, fg, bg, threshold in pairs:
        ratio = contrast_ratio(fg, bg)
        passes = ratio >= threshold
        token: dict = {
            "token": name,
            "fg": fg,
            "bg": bg,
            "ratio": ratio,
            "threshold": threshold,
            "passes_aa": passes,
        }
        if not passes:
            token["suggested"] = suggest_substitute(fg, background=bg, min_ratio=threshold)
        tokens.append(token)
    return {"all_pass": all(t["passes_aa"] for t in tokens), "tokens": tokens}
