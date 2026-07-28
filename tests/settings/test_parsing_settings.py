"""ParsingSettings — parser backend choice and OCR policy."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from settings.models import ParsingSettings
from settings.store import SettingsGroup, get_group, set_group


def test_defaults_prefer_docling_with_ocr_on():
    s = ParsingSettings()
    assert s.backend == "auto"
    assert s.ocr_enabled is True
    assert s.ocr_max_pages == 50


@pytest.mark.parametrize("backend", ["auto", "docling", "native"])
def test_valid_backends_accepted(backend):
    assert ParsingSettings(backend=backend).backend == backend


def test_unknown_backend_rejected():
    with pytest.raises(ValidationError):
        ParsingSettings(backend="tesseract")


def test_ocr_max_pages_must_be_positive():
    with pytest.raises(ValidationError):
        ParsingSettings(ocr_max_pages=0)


def test_round_trips_through_the_encrypted_store():
    set_group(SettingsGroup.PARSING, ParsingSettings(backend="native", ocr_max_pages=5))
    loaded = get_group(SettingsGroup.PARSING)
    assert loaded.backend == "native"
    assert loaded.ocr_max_pages == 5


def test_group_defaults_when_no_row_exists():
    assert get_group(SettingsGroup.PARSING).backend == "auto"
