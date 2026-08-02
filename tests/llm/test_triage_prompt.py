"""Content guards for the Stage 3 triage classifier prompt.

These assert on prompt TEXT, not on model behavior — they cannot prove the
classifier gets a case right. What they do prove is that policy the SME
paid for in a false-positive report is still present in the prompt, so a
later edit cannot quietly drop it. Any failure here means a
`PROMPT_VERSION` bump plus a deliberate decision, not an accident.
"""

from __future__ import annotations

from llm.prompts import triage_classifier


def test_split_leads_with_under_study_not_mere_presence():
    """The drug/device split must key on 'under study or intervention'.

    Regression guard (2026-08-02, SME-reported): v1 led with "the study
    INVOLVES a medical device" and buried the real qualifier in a
    parenthetical, so a blood pressure cuff used as a measurement tool was
    classified `_device`.
    """
    system = triage_classifier.SYSTEM
    assert "The question is NOT whether a drug or device is PRESENT" in system
    assert "UNDER STUDY" in system
    assert "INTERVENTION" in system


def test_device_exclusions_are_present():
    """Standard equipment used as a tool must be named as NOT device-pathway."""
    system = triage_classifier.SYSTEM
    assert "WHAT DOES NOT TRIGGER THE DRUG / DEVICE PATHWAY" in system
    # the reported case, named explicitly
    assert "blood pressure cuff" in system
    # and the neighbours that fail the same way
    for tool in ("thermometer", "pulse oximeter", "scale"):
        assert tool in system, f"{tool} missing from the device exclusions"


def test_drug_exclusions_are_present():
    """The parallel drug carve-out — background meds and unaltered SOC."""
    system = triage_classifier.SYSTEM
    assert "parallel rule for drugs" in system
    assert "standard of care the protocol does not alter" in system
    assert "covariate" in system


def test_off_label_still_routes_to_device():
    """The exclusions must not swallow the off-label INCLUSION rule."""
    system = triage_classifier.SYSTEM
    assert "operated outside its labeling" in system
    assert "research-only mode" in system
    # and uncertainty must lower confidence rather than default to _device
    assert "rather\nthan defaulting to \"_device\"" in system or (
        "rather than defaulting to \"_device\"" in system.replace("\n", " ")
    )


def test_exclusions_carry_the_cost_rationale():
    """The prompt should say WHY over-calling is harmful, not just that it is.

    A `_device` misclassification pulls in IFU + FDA clearance document
    requirements that do not exist for ordinary equipment, which surfaces as
    missing-required-docs and can push the submission toward contingent.
    """
    system = triage_classifier.SYSTEM
    assert "costly, not neutral" in system
    assert "contingent" in system


def test_prompt_version_is_v2():
    """Pinned so the exclusions cannot ship under the old version string."""
    assert triage_classifier.PROMPT_VERSION == "v2"
