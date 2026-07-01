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
    return f"#{round(r * 255):02x}{round(g * 255):02x}{round(b * 255):02x}"


def contrast_ratio(foreground: str, background: str) -> float:
    return round(wcr.rgb(_hex_to_rgb01(foreground), _hex_to_rgb01(background)), 1)


def _substitute_for_constraints(
    color: str, constraints: list[tuple[str, float]]
) -> str:
    """Walk the L (lightness) axis in HLS space, keeping hue + saturation
    constant, until `color` satisfies EVERY (background, min_ratio) constraint
    at once. Direction is chosen from the lightest background (darken on light
    backgrounds, lighten on dark). Returns the first hex meeting all
    constraints, or the nearest pole as a best effort if none does."""
    r, g, b = _hex_to_rgb01(color)
    h, lit, sat = colorsys.rgb_to_hls(r, g, b)
    bg_lits = []
    for bg_hex, _ in constraints:
        br, bg, bb = _hex_to_rgb01(bg_hex)
        bg_lits.append(colorsys.rgb_to_hls(br, bg, bb)[1])
    direction = -1 if max(bg_lits) > 0.5 else 1  # darker on light bg, lighter on dark
    step = 0.02
    for _ in range(60):
        lit = max(0.0, min(1.0, lit + step * direction))
        nr, ng, nb = colorsys.hls_to_rgb(h, lit, sat)
        candidate = _rgb01_to_hex(nr, ng, nb)
        if all(contrast_ratio(candidate, bg) >= mr for bg, mr in constraints):
            return candidate
        if lit in (0.0, 1.0):
            break
    return _rgb01_to_hex(0, 0, 0) if direction == -1 else _rgb01_to_hex(1, 1, 1)


def suggest_substitute(
    color: str, *, background: str, min_ratio: float = AA_TEXT
) -> str:
    """Single-constraint convenience wrapper around _substitute_for_constraints."""
    return _substitute_for_constraints(color, [(background, min_ratio)])


# Each AA check declares (token name, foreground field, background field,
# the operator-adjustable brand field, AA threshold). The adjustable field is
# the brand color a fix should recolor — never a surface/background. Note
# `white_on_primary`: white text sits ON a primary button, so the editable
# color is `primary` (the pair's background), not the surface (the text).
_PAIRS = [
    ("primary_on_surface",   "primary",    "surface",     "primary",    AA_UI),
    ("white_on_primary",     "surface",    "primary",     "primary",    AA_TEXT),
    ("secondary_on_surface", "secondary",  "surface",     "secondary",  AA_UI),
    ("accent_on_surface",    "accent",     "surface",     "accent",     AA_UI),
    ("text_on_surface",      "text",       "surface",     "text",       AA_TEXT),
    ("text_muted_on_surface", "text_muted", "surface",    "text_muted", AA_TEXT),
    ("text_on_surface_alt",  "text",       "surface_alt", "text",       AA_TEXT),
]


def evaluate_kit_against_surface(kit: BrandKit) -> dict:
    """Per-token AA report. Each token names the foreground/background pair and
    the AA threshold. Failing tokens carry a `suggested` hex and the
    `suggested_field` it should be applied to — one coherent value per brand
    field, solved for the strictest threshold across every check that field
    drives, so applying all suggestions resolves the kit in a single pass."""
    rows = []
    for name, fg_field, bg_field, adjust_field, threshold in _PAIRS:
        fg, bg = getattr(kit, fg_field), getattr(kit, bg_field)
        ratio = contrast_ratio(fg, bg)
        anchor = bg if adjust_field == fg_field else fg  # the fixed color
        rows.append({
            "name": name, "fg": fg, "bg": bg, "ratio": ratio,
            "threshold": threshold, "passes": ratio >= threshold,
            "adjust_field": adjust_field, "anchor": anchor,
        })

    # One coherent substitute per adjustable field that has any failing check:
    # satisfy ALL constraints that field participates in (passing ones too, so
    # the fix never regresses another row), against the stricter thresholds.
    failing_fields = {r["adjust_field"] for r in rows if not r["passes"]}
    suggestions: dict[str, str] = {}
    for field in failing_fields:
        constraints = [(r["anchor"], r["threshold"]) for r in rows if r["adjust_field"] == field]
        suggestions[field] = _substitute_for_constraints(getattr(kit, field), constraints)

    tokens = []
    for r in rows:
        token: dict = {
            "token": r["name"], "fg": r["fg"], "bg": r["bg"],
            "ratio": r["ratio"], "threshold": r["threshold"], "passes_aa": r["passes"],
        }
        if not r["passes"]:
            token["suggested"] = suggestions[r["adjust_field"]]
            token["suggested_field"] = r["adjust_field"]
        tokens.append(token)
    return {"all_pass": all(t["passes_aa"] for t in tokens), "tokens": tokens}
