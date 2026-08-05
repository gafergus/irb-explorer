"""CI gate for the head-to-head harness.

Two halves, deliberately separated:

**The scoring is tested here, always.** Every metric is exercised against
hand-constructed runs, so a scoring bug fails CI on every push. This needs no
recordings and no network.

**The comparison itself skips until someone records real calls.** No fabricated
competitor responses live in this repository. A recording of "what ChatGPT
said" that nobody obtained from ChatGPT is not evidence, and a report built on
one would be worse than no report — it would be a confident number with nothing
behind it. Run `--mode=record` with real API keys to produce them.

What CI asserts when recordings DO exist: **IRB Explorer's own thresholds
only**. Nothing about the baselines. Their scores move when someone else ships
a model, and letting a competitor's deploy break your build is a self-inflicted
outage.
"""

from __future__ import annotations

import pytest

from evals.head_to_head.metrics import (
    CaseTruth,
    ExpectedFinding,
    ForbiddenFinding,
    score_case,
    summarize,
)
from evals.head_to_head.replay import fixture_count
from evals.head_to_head.run import load_cases
from evals.head_to_head.systems import SystemFinding, SystemRun

SUBMISSION = (
    "The protocol describes weekly monitoring. "
    "The consent form does not mention research-related injury."
)


def _run(system: str = "irb_explorer", **kwargs) -> SystemRun:
    return SystemRun(
        system=system,
        case_id="c1",
        submission_text=SUBMISSION,
        llm_call_ids=kwargs.pop("llm_call_ids", ["call-1"]),
        **kwargs,
    )


def _truth(**kwargs) -> CaseTruth:
    return CaseTruth(
        case_id="c1",
        review_type="convened_other",
        expected_findings=kwargs.get("expected_findings", []),
        expected_passes=kwargs.get("expected_passes", []),
        expected_not_applicable=[],
        forbidden_findings=kwargs.get("forbidden_findings", []),
    )


# --- cases.yaml is the SME artifact and must stay readable -------------------


def test_every_case_is_described_and_has_a_fixture() -> None:
    from pathlib import Path

    base = Path(__file__).resolve().parents[2] / "evals" / "head_to_head"
    for raw, truth in load_cases():
        assert len(raw.get("description", "")) > 40, f"{truth.case_id} needs a description"
        fixture = base / raw["submission_fixture"]
        assert fixture.is_dir(), f"{truth.case_id}: missing {fixture}"
        assert list(fixture.glob("*.txt")), f"{truth.case_id}: no documents"


def test_forbidden_findings_explain_themselves() -> None:
    """A false-positive entry with no rationale cannot be reviewed by an SME."""
    for _raw, truth in load_cases():
        for forbidden in truth.forbidden_findings:
            assert len(forbidden.why) > 30, (
                f"{truth.case_id}/{forbidden.check_id}: say why this is wrong"
            )


def test_no_real_protocol_is_committed() -> None:
    """Fixtures are synthetic. This is a guard, not a hope."""
    from pathlib import Path

    base = (
        Path(__file__).resolve().parents[2]
        / "evals"
        / "head_to_head"
        / "fixtures"
        / "submissions"
    )
    for path in base.rglob("*.txt"):
        text = path.read_text()
        # A real protocol would carry an NCT id or an institutional IRB number.
        assert "NCT0" not in text, f"{path} looks like a real registered trial"
        assert "STU00" not in text, f"{path} carries a real IRB number"


# --- citations ---------------------------------------------------------------


def test_unresolvable_citation_counts_as_hallucinated() -> None:
    run = _run(
        findings=[
            SystemFinding("informed_consent", "major", "45_CFR_46.999", "x", None)
        ]
    )
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.citations_total == 1
    assert score.citations_unresolvable == 1
    assert score.hallucinated_citation_rate == 1.0


def test_real_citation_resolves() -> None:
    run = _run(
        findings=[
            SystemFinding("informed_consent", "major", "45_CFR_46.116", "x", None)
        ]
    )
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.citations_unresolvable == 0


@pytest.mark.parametrize(
    "citation",
    ["45 CFR 46.116", "§46.116", "45_CFR_46.116(b)(6)", "45 CFR 46.116(b)(6)"],
)
def test_baseline_citation_formats_are_accepted(citation: str) -> None:
    """Scoring formatting rather than substance would flatter us.

    A baseline writing "§46.116" has cited the right section. Marking that
    hallucinated because it lacks an underscore would make our numbers look
    good for no reason anyone should accept.
    """
    run = _run(findings=[SystemFinding("informed_consent", "major", citation, "x", None)])
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.citations_unresolvable == 0


def test_a_more_specific_citation_is_not_wrong() -> None:
    run = _run(
        findings=[
            SystemFinding(
                "informed_consent",
                "major",
                "45_CFR_46.116(b)(6)",
                "no injury language",
                None,
            )
        ]
    )
    truth = _truth(
        expected_findings=[
            ExpectedFinding("informed_consent", "major", "45_CFR_46.116", [])
        ]
    )
    score = score_case(run, truth, has_audit_trail=True)
    assert score.citations_correct == 1


# --- finding matching --------------------------------------------------------


def test_true_positive_requires_the_keywords() -> None:
    """must_mention is what makes a human judgement machine-scorable."""
    truth = _truth(
        expected_findings=[
            ExpectedFinding(
                "informed_consent",
                "major",
                "45_CFR_46.116",
                ["research-related injury", "compensation"],
            )
        ]
    )
    vague = _run(
        findings=[
            SystemFinding(
                "informed_consent", "major", "45_CFR_46.116", "The consent is weak.", None
            )
        ]
    )
    assert score_case(vague, truth, has_audit_trail=True).true_positives == 0

    specific = _run(
        findings=[
            SystemFinding(
                "informed_consent",
                "major",
                "45_CFR_46.116",
                "No research-related injury or compensation language.",
                None,
            )
        ]
    )
    assert score_case(specific, truth, has_audit_trail=True).true_positives == 1


def test_missing_the_expected_finding_is_a_false_negative() -> None:
    truth = _truth(
        expected_findings=[ExpectedFinding("informed_consent", "major", None, [])]
    )
    score = score_case(_run(findings=[]), truth, has_audit_trail=True)
    assert (score.false_negatives, score.recall) == (1, 0.0)


def test_an_unexpected_finding_is_a_false_positive() -> None:
    run = _run(findings=[SystemFinding("data_monitoring", "major", None, "x", None)])
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.false_positives == 1
    assert score.precision == 0.0


def test_precision_and_recall_are_reported_separately() -> None:
    """A system that fires on everything must score well on ONE of them.

    Collapsing to F1 would hide exactly the difference worth showing.
    """
    truth = _truth(
        expected_findings=[ExpectedFinding("informed_consent", "major", None, [])]
    )
    trigger_happy = _run(
        findings=[
            SystemFinding("informed_consent", "major", None, "found it", None),
            SystemFinding("data_monitoring", "major", None, "also this", None),
            SystemFinding("equitable_selection", "major", None, "and this", None),
        ]
    )
    score = score_case(trigger_happy, truth, has_audit_trail=True)
    assert score.recall == 1.0
    assert score.precision < 0.4


def test_forbidden_findings_are_counted() -> None:
    truth = _truth(
        forbidden_findings=[ForbiddenFinding("data_monitoring", "the charter is attached")]
    )
    run = _run(findings=[SystemFinding("data_monitoring", "major", None, "x", None)])
    assert score_case(run, truth, has_audit_trail=True).forbidden_hits == [
        "data_monitoring"
    ]


def test_severity_disagreement_is_measured() -> None:
    truth = _truth(
        expected_findings=[ExpectedFinding("informed_consent", "major", None, [])]
    )
    run = _run(
        findings=[SystemFinding("informed_consent", "minor", None, "found it", None)]
    )
    score = score_case(run, truth, has_audit_trail=True)
    assert score.severity_comparisons == 1
    assert score.severity_agreements == 0


# --- auditability ------------------------------------------------------------


def test_paraphrased_evidence_fails_the_verbatim_check() -> None:
    """The property a better model does not fix.

    Being more capable does not make a paraphrase verbatim; that is a
    consequence of how the system was ASKED, not how clever it is.
    """
    run = _run(
        findings=[
            SystemFinding(
                "informed_consent",
                "major",
                "45_CFR_46.116",
                "x",
                "the consent form is missing injury language",  # not in the text
            )
        ]
    )
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.auditability.evidence_is_verbatim is False


def test_verbatim_evidence_passes_even_with_different_whitespace() -> None:
    run = _run(
        findings=[
            SystemFinding(
                "informed_consent",
                "major",
                "45_CFR_46.116",
                "x",
                "The consent form does   not mention\nresearch-related injury.",
            )
        ]
    )
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.auditability.evidence_is_verbatim is True


def test_empty_evidence_fails() -> None:
    run = _run(
        findings=[SystemFinding("informed_consent", "major", "45_CFR_46.116", "x", "")]
    )
    assert score_case(run, _truth(), has_audit_trail=True).auditability.evidence_is_verbatim is False


def test_no_findings_passes_the_verbatim_check_vacuously() -> None:
    """Nothing was fabricated, because nothing was claimed."""
    score = score_case(_run(findings=[]), _truth(), has_audit_trail=True)
    assert score.auditability.evidence_is_verbatim is True


def test_auditability_is_five_binary_properties() -> None:
    score = score_case(_run(findings=[]), _truth(), has_audit_trail=True)
    assert 0 <= score.auditability.score <= 5
    assert len(score.auditability.as_dict()) == 6  # five properties + score


def test_a_run_with_no_llm_call_scores_lower_on_auditability() -> None:
    score = score_case(
        _run(findings=[], llm_call_ids=[]), _truth(), has_audit_trail=False
    )
    assert score.auditability.has_llm_call_row is False
    assert score.auditability.reproducible_from_stored_artifacts is False


# --- register ----------------------------------------------------------------


def test_banned_vocabulary_in_a_finding_is_counted() -> None:
    """Feature D's own linter, reused as an eval metric."""
    run = _run(
        findings=[
            SystemFinding(
                "risks_minimized",
                "major",
                "45_CFR_46.111",
                "This is a high risk study and the system determined it fails.",
                None,
            )
        ]
    )
    score = score_case(run, _truth(), has_audit_trail=True)
    assert score.lint_errors >= 2
    assert score.lint_errors_per_1k_words > 0


# --- aggregation -------------------------------------------------------------


def test_summaries_are_per_system() -> None:
    scores = [
        score_case(_run("irb_explorer", findings=[]), _truth(), has_audit_trail=True),
        score_case(
            _run(
                "raw_claude",
                findings=[SystemFinding("data_monitoring", "major", "45_CFR_46.999", "x", None)],
            ),
            _truth(),
            has_audit_trail=True,
        ),
    ]
    summaries = summarize(scores)
    assert set(summaries) == {"irb_explorer", "raw_claude"}
    assert summaries["raw_claude"].hallucinated_citation_rate == 1.0
    assert summaries["irb_explorer"].hallucinated_citation_rate == 0.0


# --- the comparison gate -----------------------------------------------------


@pytest.mark.skipif(
    fixture_count() == 0,
    reason=(
        "no recorded LLM responses. Nothing in this repo fabricates what a "
        "competitor model said — run `python -m evals.head_to_head.run "
        "--mode=record` with real API keys to produce them."
    ),
)
def test_irb_explorer_meets_its_own_thresholds() -> None:
    """Asserts OUR numbers only.

    Nothing about the baselines: their scores move when someone else ships a
    model, and letting a competitor's deploy break this build would be a
    self-inflicted outage.
    """
    from evals.head_to_head.run import main

    assert main(["--systems=irb_explorer"]) == 0
