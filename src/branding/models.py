"""Pydantic models for institution brand kits.

Stored as JSON in brand_kit_versions.raw_kit / applied_kit. The API
serializes BrandKit directly; the React ThemeProvider consumes it
via a sibling BrandKitResponse that also includes an inline CSS variable
block string.
"""
from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, GetCoreSchemaHandler, ValidationError
from pydantic_core import CoreSchema, InitErrorDetails, PydanticCustomError, core_schema

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class HexColor(str):
    """Six-digit hex color, normalized to lowercase."""

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type, handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        return core_schema.no_info_after_validator_function(cls.validate, core_schema.str_schema())

    @classmethod
    def validate(cls, value: str, _info=None) -> "HexColor":
        if not isinstance(value, str) or not _HEX_RE.match(value):
            raise ValidationError.from_exception_data(
                title="HexColor",
                input_type="python",
                line_errors=[
                    InitErrorDetails(
                        type=PydanticCustomError(
                            "hex_color_invalid",
                            "invalid hex color: {value!r}",
                            {"value": value},
                        ),
                        input=value,
                        loc=(),
                    )
                ],
            )
        return cls(value.lower())


class FontRef(BaseModel):
    family: str
    source: Literal["google", "system", "asset"]
    weight: int = Field(ge=100, le=900)
    asset_id: int | None = None  # required when source == "asset"


class BrandKit(BaseModel):
    primary: HexColor
    secondary: HexColor
    accent: HexColor
    surface: HexColor
    surface_alt: HexColor
    text: HexColor
    text_muted: HexColor
    heading_font: FontRef
    body_font: FontRef
    radius_px: Literal[4, 6, 10]
    logo_asset_id: int | None
    favicon_asset_id: int | None
    light_dark_intent: Literal["light", "dark", "auto"]


class BrandKitCandidates(BaseModel):
    """Vision LLM response shape."""

    primary_candidates: list[HexColor] = Field(min_length=1, max_length=5)
    secondary_candidates: list[HexColor] = Field(min_length=1, max_length=5)
    accent_candidates: list[HexColor] = Field(min_length=1, max_length=5)
    heading_font_candidates: list[FontRef] = Field(min_length=1, max_length=4)
    body_font_candidates: list[FontRef] = Field(min_length=1, max_length=4)
    light_dark_intent: Literal["light", "dark", "auto"]
    radius_px: Literal[4, 6, 10]
    rationale: str  # short explanation, audit-only
