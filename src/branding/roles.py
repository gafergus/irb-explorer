"""Deterministic brand-role rectification.

The vision model frequently mislabels the institution's signature color: it
files the brand hue under `secondary` ("chrome") and leaves `primary` as a
near-white background swatch. The wizard then applies a technically-valid but
visually-unbranded kit. These helpers guarantee `primary` is a salient brand
color by promoting the most *dominant* non-neutral color from the screenshot
palette when the model's pick is a neutral.
"""
from __future__ import annotations

import colorsys

# A color is "neutral" (background/grey/near-white/near-black, not a brand hue)
# when it is barely saturated or sits at the extremes of lightness.
_MIN_SATURATION = 0.18
_MAX_LIGHTNESS = 0.90
_MIN_LIGHTNESS = 0.07


def _hls(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    r, g, b = int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
    hue, lit, sat = colorsys.rgb_to_hls(r, g, b)
    return hue, lit, sat


def is_neutral(hex_str: str) -> bool:
    """True for page backgrounds, greys, and near-white/near-black swatches —
    colors that should never be an institution's primary brand color."""
    _, lit, sat = _hls(hex_str)
    return sat < _MIN_SATURATION or lit > _MAX_LIGHTNESS or lit < _MIN_LIGHTNESS


def salience(hex_str: str) -> float:
    """How "brand-like" a color is: saturated mid-tones score highest, neutrals
    score 0. Used to compare candidate colors, not to order by page area."""
    if is_neutral(hex_str):
        return 0.0
    _, lit, sat = _hls(hex_str)
    return sat * (1.0 - abs(lit - 0.5))


def choose_primary(model_primary: str, dominant_palette: list[str]) -> str:
    """Return the color to use as `primary`.

    If the vision model already chose a salient brand color, trust it. If it
    chose a neutral (the common failure), promote the most *dominant*
    non-neutral color from the area-ordered k-means palette — that is the color
    the institution actually uses across its chrome, not a small highlight.
    Falls back to the model's choice when the palette has nothing better.
    """
    if not is_neutral(model_primary):
        return model_primary
    for color in dominant_palette:
        if not is_neutral(color):
            return color
    return model_primary
