"""Render a BrandKit to a `:root { --token: H S% L%; ... }` CSS block."""
from __future__ import annotations

import colorsys

from .models import BrandKit


def _hex_to_hsl_tuple(hex_str: str) -> tuple[float, float, float]:
    h = hex_str.lstrip("#")
    r, g, b = int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255
    hue, lit, sat = colorsys.rgb_to_hls(r, g, b)
    return hue * 360, sat * 100, lit * 100


def _hsl_str(hex_str: str) -> str:
    hue, sat, lit = _hex_to_hsl_tuple(hex_str)
    return f"{hue:.0f} {sat:.0f}% {lit:.0f}%"


def render_css_variables(kit: BrandKit) -> str:
    lines = [
        f"--primary: {_hsl_str(kit.primary)};",
        f"--primary-foreground: {_hsl_str(kit.surface)};",
        f"--secondary: {_hsl_str(kit.secondary)};",
        f"--secondary-foreground: {_hsl_str(kit.surface)};",
        f"--accent: {_hsl_str(kit.accent)};",
        f"--accent-foreground: {_hsl_str(kit.surface)};",
        f"--background: {_hsl_str(kit.surface)};",
        f"--foreground: {_hsl_str(kit.text)};",
        f"--muted: {_hsl_str(kit.surface_alt)};",
        f"--muted-foreground: {_hsl_str(kit.text_muted)};",
        f"--surface: {_hsl_str(kit.surface)};",
        f"--surface-alt: {_hsl_str(kit.surface_alt)};",
        f"--radius: {kit.radius_px}px;",
        f"--font-body: \"{kit.body_font.family}\";",
        f"--font-heading: \"{kit.heading_font.family}\";",
    ]
    return ":root {\n  " + "\n  ".join(lines) + "\n}"
