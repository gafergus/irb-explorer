"""Tests for the eleven Stage 4 review-check prompt modules (R5 Task 2).

`limited_irb_review` joined the set 2026-08-15 under SME ask 1.1 Q3.
"""

from __future__ import annotations

import pytest

from corpus.check_mapping import load_check_mapping
from llm.prompts import check_shared

#: The eight § 46.111 approval criteria — the set the SME requires EVERY
#: submission to be evaluated against (ask 1.1).
CHECKS_111 = [
    "risks_minimized",
    "risks_reasonable_to_benefits",
    "equitable_selection",
    "informed_consent",
    "documentation_of_consent",
    "data_monitoring",
    "privacy_confidentiality",
    "vulnerable_populations_protections",
]

ALL_CHECK_IDS = CHECKS_111 + [
    "exempt_eligibility",
    "expedited_eligibility",
    "limited_irb_review",
]


def test_registry_covers_all_check_ids():
    assert sorted(check_shared.CHECK_PROMPTS) == sorted(ALL_CHECK_IDS)
    assert sorted(check_shared.check_ids()) == sorted(ALL_CHECK_IDS)


def test_registry_matches_check_to_section_stage4_keys():
    """The prompt registry must cover exactly the Stage-4 check keys in the
    SME-owned check_to_section.yaml — a check added there but forgotten in
    the registry (or vice versa) fails here, closing the double-maintenance
    gap. Stage-4 = the 8 .111 checks + the 2 pathway-eligibility checks +
    limited IRB review; jurisdictional gates and subpart-applicability flags
    are not Stage 4."""
    mapping_keys = set(load_check_mapping())
    non_stage4 = {
        "is_research",
        "human_subjects",
        "institution_engaged",
        "subpart_b_applicability",
        "subpart_c_applicability",
        "subpart_d_applicability",
    }
    expected_stage4 = mapping_keys - non_stage4
    assert set(check_shared.check_ids()) == expected_stage4


def test_get_prompt_matches_registry():
    for check_id in ALL_CHECK_IDS:
        assert check_shared.get_prompt(check_id) is check_shared.CHECK_PROMPTS[check_id]


def test_get_prompt_unknown_raises():
    with pytest.raises(KeyError):
        check_shared.get_prompt("not_a_real_check")


# Expected PROMPT_VERSION per check. Pinned so a version bump is a deliberate
# edit here, not an accident.
#
# Every check moved up one on 2026-08-04: the shared user template gained the
# house-style / examples / KB / prior-output / steer slots and the REGULATIONS
# fence is now labelled AUTHORITATIVE, so the rendered user prompt changed.
#
# Every check moved up again on 2026-08-15 (SME final answer packet): the
# eight § 46.111 checks and `expedited_eligibility` gained the ask-2.2
# false-positive guidance in DO_NOT_FLAG; `exempt_eligibility` shed limited
# IRB review to the new `limited_irb_review` check (ask 1.1 Q3); and the
# shared severity rubric dropped the "moves forward to the convened meeting"
# clause per ask 1.4 Q2.
#
# Note what a bump does NOT cover: which register filled the house-style slot
# on a given call. PROMPT_VERSION names the template; the filled value is on
# llm_calls.house_style_version.
EXPECTED_PROMPT_VERSIONS = {
    "risks_minimized": "v4",
    "risks_reasonable_to_benefits": "v4",
    "equitable_selection": "v3",
    "informed_consent": "v3",
    "documentation_of_consent": "v3",
    "data_monitoring": "v3",
    "privacy_confidentiality": "v3",
    "vulnerable_populations_protections": "v3",
    "exempt_eligibility": "v4",
    "expedited_eligibility": "v3",
    "limited_irb_review": "v1",
}


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_every_check_has_a_pinned_version(check_id):
    """No check may fall back to a default — a bump must be edited in here."""
    assert check_id in EXPECTED_PROMPT_VERSIONS


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_module_has_required_attributes(check_id):
    mod = check_shared.get_prompt(check_id)
    assert mod.PROMPT_ID == f"check_{check_id}"
    assert mod.PROMPT_VERSION == EXPECTED_PROMPT_VERSIONS[check_id]
    assert mod.CHECK_ID == check_id
    assert isinstance(mod.CITATION_IDS, list) and mod.CITATION_IDS
    assert isinstance(mod.SYSTEM, str) and mod.SYSTEM
    assert isinstance(mod.CHECK_LABEL, str) and mod.CHECK_LABEL
    assert isinstance(mod.CRITERION, str) and mod.CRITERION
    assert callable(mod.render_user_prompt)
    # shared renderer is reused verbatim
    assert mod.render_user_prompt is check_shared.render_user_prompt


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_citation_ids_match_check_mapping(check_id):
    """Pins prompt CITATION_IDS to the SME-owned check_to_section.yaml."""
    mapping = load_check_mapping()
    assert check_id in mapping, f"{check_id} missing from check_to_section.yaml"
    mod = check_shared.get_prompt(check_id)
    assert mod.CITATION_IDS == mapping[check_id].citations


def test_risks_minimized_cites_only_a1():
    """risks_minimized covers § 46.111(a)(1) ONLY.

    Regression guard (2026-08-02, SME-reported): v1 also listed (a)(2), which
    is the risk/benefit criterion owned by `risks_reasonable_to_benefits`.
    Because subsection IDs resolve to the parent section file, the stray
    citation also injected the full § 46.111 text twice into the prompt.
    """
    mapping = load_check_mapping()
    assert mapping["risks_minimized"].citations == ["45_CFR_46.111(a)(1)"]
    mod = check_shared.get_prompt("risks_minimized")
    assert mod.CITATION_IDS == mapping["risks_minimized"].citations
    assert "45_CFR_46.111(a)(2)" not in mod.CITATION_IDS


def test_risk_benefit_criterion_carries_both_limiting_clauses():
    """§ 46.111(a)(2)'s two scoping rules must reach the model.

    Regression guard (2026-08-02, SME-reported): v1 stated only the first
    sentence of (a)(2). Without these clauses the check has no instruction to
    exclude standard-of-care risks or long-range knowledge effects — the
    dominant false-positive mode for this criterion.
    """
    criterion = check_shared.get_prompt("risks_reasonable_to_benefits").CRITERION
    assert "only those risks and benefits that may result from the research" in criterion
    assert "even if not participating in the research" in criterion
    assert "should not consider possible long-range effects" in criterion


def test_limited_irb_review_owns_the_a7_and_a8_criteria():
    """Limited IRB review is its own check, not a clause inside exempt.

    SME ask 1.1 Q3 (2026-08-15): it is the only place in § 46.111 where a
    criteria set is substituted wholesale, so it stands alone. (a)(8) moved
    off `exempt_eligibility` in the same change.
    """
    mapping = load_check_mapping()
    citations = mapping["limited_irb_review"].citations
    assert "45_CFR_46.111(a)(7)" in citations
    assert "45_CFR_46.111(a)(8)" in citations
    mod = check_shared.get_prompt("limited_irb_review")
    assert mod.CITATION_IDS == citations
    assert "46.111(a)(8)" in mod.CRITERION

    # ...and exempt_eligibility no longer carries it.
    assert "45_CFR_46.111(a)(8)" not in mapping["exempt_eligibility"].citations


def test_limited_irb_review_missing_elements_is_major():
    """SME ask 1.1 Q4, verbatim: "For studies in which limited IRB review is
    required, and the elements necessary to satisfy that review are not
    present in the submission, it would be a major finding." """
    system = check_shared.get_prompt("limited_irb_review").SYSTEM
    assert "fail_major" in system
    assert "not present in the submission" in system
    # ...and the converse: when it is not required, there is nothing to check.
    assert "not_applicable" in system


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_system_contains_severity_rubric(check_id):
    system = check_shared.get_prompt(check_id).SYSTEM
    assert "fail_major" in system
    assert "fail_minor" in system
    # the two-tier intent: major == criterion fails; minor == does not defeat
    assert "FAILS the criterion" in system
    assert "does NOT defeat" in system
    assert "no 'informational' tier" in system
    assert "no per-criterion exceptions" in system


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_rubric_does_not_claim_to_move_the_submission(check_id):
    """SME ask 1.4 Q2: "the tool's job is not to move anything forward right
    now. It will simply prompt the analyst to move the submission forward via
    a recommendation."

    The v1 rubric told the model a minor finding "can move forward to the
    convened meeting" — the tool describing an action it does not take.
    """
    system = check_shared.get_prompt(check_id).SYSTEM
    assert "move forward to the convened meeting" not in system
    assert "Nothing you output moves a submission anywhere" in system


@pytest.mark.parametrize("check_id", CHECKS_111)
def test_every_111_check_carries_false_positive_guidance(check_id):
    """SME ask 2.2 (2026-08-15) answered all eight criteria. Each must carry
    its "where this only looks like it fails" block — that guidance is the
    difference between a check an analyst reads and one they skim past."""
    mod = check_shared.get_prompt(check_id)
    assert mod.DO_NOT_FLAG.strip()
    assert "WHERE THIS CRITERION ONLY LOOKS LIKE IT FAILS" in mod.SYSTEM
    assert mod.DO_NOT_FLAG.strip() in mod.SYSTEM


def test_privacy_confidentiality_distinguishes_people_from_data():
    """SME ask 2.2 Q7 named the conflation as the dominant false positive:
    "privacy is for people ... and confidentiality is for data"."""
    system = check_shared.get_prompt("privacy_confidentiality").SYSTEM
    assert "PRIVACY is about people" in system
    assert "CONFIDENTIALITY is about data" in system


def test_informed_consent_treats_a_proper_waiver_as_satisfying():
    """SME ask 2.2 Q4: "Once correctly applied for, the waiver itself would
    satisfy this criterion"."""
    system = check_shared.get_prompt("informed_consent").SYSTEM
    assert "SATISFIES this criterion" in system


def test_risks_minimized_does_not_require_an_explicit_statement():
    """SME ask 2.2 Q1: a blood draw by a qualified professional is minimal
    risk "without the specific need for the investigator to state how they're
    minimizing risk"."""
    system = check_shared.get_prompt("risks_minimized").SYSTEM
    assert "Silence is not a failure" in system
    assert "blood draw" in system


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_system_contains_propose_not_decide(check_id):
    system = check_shared.get_prompt(check_id).SYSTEM
    assert "PROPOSE" in system
    assert "never decide" in system
    assert "analyst dispositions every finding" in system


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_system_quotes_evidence_from_submission(check_id):
    system = check_shared.get_prompt(check_id).SYSTEM
    assert "verbatim from the SUBMISSION" in system


def test_expedited_eligibility_has_categories_caveat():
    mod = check_shared.get_prompt("expedited_eligibility")
    assert "EXPEDITED CATEGORY CAVEAT" in mod.SYSTEM
    assert "not included in the provided" in mod.SYSTEM
    assert "cap confidence at medium" in mod.SYSTEM


def test_only_expedited_has_categories_caveat():
    for check_id in ALL_CHECK_IDS:
        if check_id == "expedited_eligibility":
            continue
        assert "EXPEDITED CATEGORY CAVEAT" not in check_shared.get_prompt(check_id).SYSTEM


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_render_injects_all_slots(check_id):
    mod = check_shared.get_prompt(check_id)
    out = mod.render_user_prompt(
        submission_text="SUBMISSION_SENTINEL",
        regulation_text="REGULATION_SENTINEL",
        corpus_version="CORPUS_SENTINEL",
    )
    assert "SUBMISSION_SENTINEL" in out
    assert "REGULATION_SENTINEL" in out
    assert "CORPUS_SENTINEL" in out
    # response schema substituted
    assert '"outcome"' in out
    # no leftover placeholders
    assert "{{" not in out
    assert "{response_schema}" not in out


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_render_strict_appends_suffix(check_id):
    mod = check_shared.get_prompt(check_id)
    base = mod.render_user_prompt(
        submission_text="S", regulation_text="R", corpus_version="v1"
    )
    strict = mod.render_user_prompt(
        submission_text="S", regulation_text="R", corpus_version="v1", strict=True
    )
    assert len(strict) > len(base)
    assert strict.endswith(check_shared.PROMPT_V1_STRICT_SUFFIX)
    assert "No markdown fences" in strict


def test_response_schema_has_two_tier_outcome():
    schema = check_shared.RESPONSE_SCHEMA_DESCRIPTION
    for token in ("pass", "fail_major", "fail_minor", "not_applicable"):
        assert token in schema
    assert "finding_text" in schema
    assert "evidence_excerpt" in schema
    assert "confidence" in schema


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_no_hardcoded_cfr_regulation_body(check_id):
    """The criterion text is the check definition (fine). But no long
    verbatim CFR passages may be embedded — the runtime injects regulation
    text from the corpus. Spot-check: informed_consent must NOT inline the
    § 46.116 required-elements list."""
    system = check_shared.get_prompt(check_id).SYSTEM
    # Markers of an inlined CFR element list / subsection enumeration that
    # would indicate the regulation body was copied into the prompt.
    forbidden = [
        "A statement that the study involves research",
        "An explanation of the purposes of the research",
        "A description of any reasonably foreseeable risks",
        "the expected duration of the subject's participation",
        "(a)(1) ",  # would indicate copied subsection enumeration
    ]
    for marker in forbidden:
        assert marker not in system, f"{check_id} SYSTEM appears to inline CFR body: {marker!r}"


def test_informed_consent_does_not_inline_46_116_elements():
    mod = check_shared.get_prompt("informed_consent")
    blob = mod.SYSTEM + " " + mod.CRITERION + " " + mod.WHERE_TO_LOOK
    # The required-elements enumeration of § 46.116(b)/(c) must not appear.
    assert "legally authorized representative" in mod.CRITERION  # criterion ref is OK
    assert "An explanation of the purposes" not in blob
    assert "alternative procedures or courses of treatment" not in blob


@pytest.mark.parametrize("check_id", ALL_CHECK_IDS)
def test_modules_import_cleanly_and_state_their_provenance(check_id):
    """Every module is importable and its docstring says where its content
    came from — SME-approved guidance, or an engineering draft that has not
    been through an SME. Which one it is must be readable from the module."""
    mod = check_shared.get_prompt(check_id)
    assert mod.__doc__
    doc = mod.__doc__.lower()
    assert any(
        marker in doc
        for marker in ("engineering v1", "engineering draft", "sme", "d1 ")
    ), f"{check_id} docstring does not state its provenance"


def test_exempt_eligibility_flagged_engineering_drafted():
    """Its 'where to look' line never went through an SME, and the ask cycle
    has now closed. The module must keep saying so."""
    mod = check_shared.get_prompt("exempt_eligibility")
    assert "engineering" in mod.__doc__.lower()
    assert "not D1" in mod.__doc__ or "ENGINEERING DRAFT" in mod.__doc__
