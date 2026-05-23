from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from deidentify.presidio_pass import deidentify_text

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_phi"


@pytest.fixture(scope="module")
def ground_truth() -> dict:
    return yaml.safe_load((FIXTURES / "ground_truth.yaml").read_text())


def _read(name: str) -> str:
    return (FIXTURES / name).read_text()


def test_clinical_excerpt_detects_critical_identifiers(ground_truth) -> None:
    text = _read("clinical_excerpt.md")
    result = deidentify_text(text)

    assert result.span_count > 0, "Presidio should detect identifiers in the loaded fixture"

    detected_substrings = {span.text for span in result.spans}
    must_redact = ground_truth["clinical_excerpt.md"]["must_redact"]

    # Reasonable expectation: Presidio catches PERSON, MRN, EMAIL, PHONE
    # consistently. STUDY_SITE_ID is custom-recognizer territory, also expected.
    # Real names of real PIs should always be detected.
    expected_classes = {"PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "MRN"}
    detected_types = {span.entity_type for span in result.spans}
    missing = expected_classes - detected_types
    assert not missing, (
        f"Presidio missed entity classes {missing}. Detected: {detected_types}. "
        f"Spans: {[(s.entity_type, s.text) for s in result.spans]}"
    )

    # Spot-check at least some of the literal strings we authored.
    sample_must_have = {"8842310", "marcus.hawthorne@northpoint-research.org"}
    assert sample_must_have.issubset(detected_substrings), (
        f"missing critical substrings. detected: {detected_substrings}"
    )


def test_clinical_excerpt_preserves_study_level_ids(ground_truth) -> None:
    """NCT IDs and aggregate counts must NOT be redacted (per CLAUDE.md vocab
    discipline + ground-truth file)."""
    text = _read("clinical_excerpt.md")
    result = deidentify_text(text)
    must_not = ground_truth["clinical_excerpt.md"]["must_not_redact"]
    for needle in must_not:
        assert needle in result.redacted_text, (
            f"{needle!r} was redacted but is not PHI; "
            f"redacted spans: {[(s.entity_type, s.text) for s in result.spans]}"
        )


def test_clean_control_low_false_positives(ground_truth) -> None:
    """A protocol-style passage with no real PHI should produce few/no spans —
    we tolerate occasional DATE_TIME false positives but flag if PERSON or
    EMAIL fire on this text."""
    text = _read("clean_control.md")
    result = deidentify_text(text)
    bad = [s for s in result.spans if s.entity_type in {"PERSON", "EMAIL_ADDRESS", "MRN"}]
    assert not bad, (
        f"clean control text triggered identifying recognizers: "
        f"{[(s.entity_type, s.text) for s in bad]}"
    )


def test_redacted_text_uses_marker_format() -> None:
    text = _read("clinical_excerpt.md")
    result = deidentify_text(text)
    assert "<REDACTED:" in result.redacted_text
    # Original PII strings should not survive in plaintext.
    assert "marcus.hawthorne@northpoint-research.org" not in result.redacted_text


def test_empty_input_returns_empty() -> None:
    result = deidentify_text("")
    assert result.redacted_text == ""
    assert result.spans == []
