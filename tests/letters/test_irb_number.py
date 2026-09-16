"""The letter carries the institution's own number for the study.

Functional test W5 (2026-09-15): both the contingent and the approval letter
rendered ``**IRB Number:** IRB-7f49fbbc`` -- the first eight characters of
the submission uuid -- while the study's ``protocol_number`` was
``IRB-2026-001``. The queue showed the protocol number; the letter the PI
received did not. ``studies.protocol_number`` exists since migration 0037,
and the model's own comment says it is "what the letters carry"; nothing
had told the generator.

When the study has a protocol number, that is the IRB number. When it has
none -- every study created before 0037, and any created without one --
the letter falls back to the derived form it always used, so no existing
letter changes and ``evals/letters/golden`` stays byte-stable. The PI
clarification letter follows the same rule, because the two letters a PI
receives on one submission must carry the same number.
"""

from __future__ import annotations

from db.models import Determination, Finding, FindingStatus, Study, Submission
from db.session import SessionLocal
from determination.workflow import record_decision, run_determination
from letters import clarification
from letters.generator import build_tokens, render_letter_markdown
from tests.determination.test_r6 import _complete_review

PROTOCOL_NUMBER = "IRB-2026-001"


def _decided(*, protocol_number: str | None, outcome: str = "approved") -> str:
    sub_id = _complete_review(with_major_finding=(outcome == "contingent"))
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        s.get(Study, sub.study_id).protocol_number = protocol_number
        run_determination(s, sub_id)
        if outcome == "contingent":
            from db.models import Stipulation

            det = s.query(Determination).filter_by(submission_id=sub_id).one()
            s.add(
                Stipulation(
                    determination_id=det.id,
                    seq=1,
                    text="Revise the consent form.",
                    citation_section_id="45_CFR_46.116",
                )
            )
        record_decision(s, sub_id, outcome=outcome, rationale="x")
        s.commit()
    return sub_id


def _render(sub_id: str) -> tuple[str, dict]:
    with SessionLocal() as s:
        det = s.query(Determination).filter_by(submission_id=sub_id).one()
        _, markdown, tokens = render_letter_markdown(s, det)
        return markdown, tokens


# --- determination letters ----------------------------------------------------


def test_the_letter_carries_the_protocol_number_when_the_study_has_one() -> None:
    sub_id = _decided(protocol_number=PROTOCOL_NUMBER)
    markdown, tokens = _render(sub_id)
    assert tokens["irb_number"] == PROTOCOL_NUMBER
    assert f"**IRB Number:** {PROTOCOL_NUMBER}" in markdown
    assert f"IRB-{sub_id[:8]}" not in markdown


def test_the_contingent_letter_carries_it_too() -> None:
    sub_id = _decided(protocol_number=PROTOCOL_NUMBER, outcome="contingent")
    markdown, _ = _render(sub_id)
    assert f"**IRB Number:** {PROTOCOL_NUMBER}" in markdown


def test_a_study_without_a_protocol_number_keeps_the_derived_form() -> None:
    """Every study that predates 0037: the letter must not change."""
    sub_id = _decided(protocol_number=None)
    markdown, tokens = _render(sub_id)
    assert tokens["irb_number"] == f"IRB-{sub_id[:8]}"
    assert f"**IRB Number:** IRB-{sub_id[:8]}" in markdown


def test_a_blank_protocol_number_is_no_protocol_number() -> None:
    sub_id = _decided(protocol_number="   ")
    _, tokens = _render(sub_id)
    assert tokens["irb_number"] == f"IRB-{sub_id[:8]}"


def test_the_number_is_rendered_plain_not_html_escaped() -> None:
    """Markdown, not HTML: an ampersand or angle bracket in an institution's
    numbering scheme must reach the PI as typed."""
    sub_id = _decided(protocol_number="IRB <2026> & Co")
    markdown, _ = _render(sub_id)
    assert "**IRB Number:** IRB <2026> & Co" in markdown
    assert "&lt;" not in markdown and "&amp;" not in markdown


# --- the PI clarification letter --------------------------------------------


def _with_open_question(protocol_number: str | None) -> str:
    sub_id = _complete_review(with_major_finding=True)
    with SessionLocal() as s:
        sub = s.get(Submission, sub_id)
        s.get(Study, sub.study_id).protocol_number = protocol_number
        finding = s.query(Finding).filter_by(submission_id=sub_id).one()
        finding.status = FindingStatus.NEEDS_PI_CLARIFICATION.value
        finding.clarification_request = "Which arm receives the placebo?"
        s.commit()
    return sub_id


def test_the_clarification_letter_carries_the_same_number() -> None:
    sub_id = _with_open_question(PROTOCOL_NUMBER)
    with SessionLocal() as s:
        markdown, tokens, _ = clarification.render_markdown(s, sub_id)
    assert tokens["irb_number"] == PROTOCOL_NUMBER
    assert f"**IRB Number:** {PROTOCOL_NUMBER}" in markdown


def test_the_clarification_letter_falls_back_the_same_way() -> None:
    sub_id = _with_open_question(None)
    with SessionLocal() as s:
        _, tokens, _ = clarification.render_markdown(s, sub_id)
    assert tokens["irb_number"] == f"IRB-{sub_id[:8]}"
