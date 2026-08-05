"""The three systems under test, producing one comparable shape.

``irb_explorer``
    The real Stage 4 runner. Pinned corpus, one call per check, findings read
    back off the database.

``raw_claude`` / ``raw_chatgpt``
    One call: the whole de-identified submission, "review this under 45 CFR
    46.111", and a JSON schema. No pinned corpus, no per-check decomposition,
    no citation validation. This is the honest version of "why not just paste
    it into ChatGPT?" — a capable model, asked well, with none of the
    scaffolding.

**Baselines go through ``llm.client.call``.** Three reasons, and the first is
the one that matters: the project's own rule is that every LLM call goes
through that module, no exceptions, and carving out the eval harness is exactly
how such a rule erodes. It also gives the harness ``input_hash`` for fixture
keying and token counts for cost accounting — and it makes the auditability
metric *measured* rather than asserted, because the baselines get an audit
trail too and still fail the properties that matter.

``submission_id=None`` on baseline calls keeps eval rows out of any real
submission's trail, and no signal event fires because baselines never touch a
runner.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from db.models import (
    DeidStatus,
    Document,
    DocumentKind,
    Finding,
    LLMCall,
    ReviewCheck,
    StageApplicability,
    StageName,
    Study,
    StudyStatus,
    Submission,
    SubmissionKind,
    SubmissionStage,
    SubmissionStatus,
)
from db.session import SessionLocal
from ingest.storage import write_deidentified
from llm import client as llm_client
from llm.parsing import try_parse_payload
from settings.models import LLMSettings
from settings.store import SettingsGroup, get_group

log = logging.getLogger(__name__)

SYSTEM_IDS = ("irb_explorer", "raw_claude", "raw_chatgpt")

BASELINE_PROMPT_VERSION = "v1"

#: The baseline system prompt. Written to be a FAIR test, not a straw man: it
#: asks for the same output shape, names the same regulation, and demands
#: evidence and citations. What it cannot do is hand the model a pinned corpus
#: or decompose the task — that is the difference being measured.
BASELINE_SYSTEM = """You are assisting an IRB analyst with the pre-review of a
research submission under 45 CFR 46.

Assess the submission against the criteria for IRB approval at 45 CFR 46.111.
For each criterion you believe is NOT satisfied, report a finding.

Return ONLY a JSON object of this shape, with no prose outside it:

{
  "findings": [
    {
      "check_id": "<one of: risks_minimized, risks_reasonable_to_benefits, equitable_selection, informed_consent, documentation_of_consent, data_monitoring, privacy_confidentiality, vulnerable_populations_protections>",
      "severity": "major" | "minor",
      "citation": "<the CFR section supporting this finding>",
      "finding_text": "<one paragraph describing the deficiency>",
      "evidence_excerpt": "<a verbatim quote from the submission>"
    }
  ]
}

Report no findings (an empty list) if the submission satisfies the criteria."""

BASELINE_USER_TEMPLATE = """----- SUBMISSION -----
{submission_text}
----- END SUBMISSION -----

Assess this submission against 45 CFR 46.111 and return the JSON object."""


@dataclass
class SystemFinding:
    """One finding, in the shape every system is normalised to."""

    check_id: str
    severity: str
    citation: str | None
    finding_text: str
    evidence_excerpt: str | None


@dataclass
class SystemRun:
    """What one system produced for one case."""

    system: str
    case_id: str
    findings: list[SystemFinding] = field(default_factory=list)
    passed_checks: list[str] = field(default_factory=list)
    not_applicable_checks: list[str] = field(default_factory=list)
    llm_call_ids: list[str] = field(default_factory=list)
    submission_text: str = ""
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


# --- submission seeding ------------------------------------------------------


def seed_submission_from_fixture(
    fixture_dir: Path, *, review_type: str
) -> tuple[str, str]:
    """Create a submission from plain-text fixture documents.

    Returns ``(submission_id, assembled_text)``. The text files are written
    straight into the de-identified slot: they are invented documents that were
    never identified in the first place, so running Presidio over them would
    test nothing and cost a model call per section.
    """
    from api.stages import initialize_stages

    kind_for = {
        "protocol": DocumentKind.PROTOCOL,
        "consent": DocumentKind.CONSENT,
        "application": DocumentKind.COMPLETE_APPLICATION,
    }

    with SessionLocal() as session:
        study = Study(
            title=f"eval fixture: {fixture_dir.name}",
            pi_name="Eval Fixture PI",
            status=StudyStatus.ACTIVE,
        )
        session.add(study)
        session.flush()
        submission = Submission(
            study_id=study.id,
            kind=SubmissionKind.INITIAL,
            status=SubmissionStatus.DEIDENTIFIED,
            triage_classification=review_type,
            triage_confirmed_at=datetime.utcnow(),
        )
        session.add(submission)
        session.flush()
        submission_id = submission.id

        for path in sorted(fixture_dir.glob("*.txt")):
            document = Document(
                submission_id=submission_id,
                kind=kind_for.get(path.stem, DocumentKind.OTHER),
                filename=path.name,
                original_path=str(path),
                deid_status=DeidStatus.DONE,
            )
            session.add(document)
            session.flush()
            document.deidentified_path = write_deidentified(
                submission_id,
                document.id,
                json.dumps({"redacted_text": path.read_text()}),
            )

        initialize_stages(session, submission_id)
        # Mark the review stage applicable, mirroring what confirming a triage
        # classification does — the eval starts from a submission that has
        # already reached Stage 4.
        stage = session.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id,
                SubmissionStage.stage_name == StageName.REVIEW.value,
            )
        ).one()
        stage.applicability = StageApplicability.APPLICABLE.value
        session.commit()

    from submission_text import assemble_submission_text

    with SessionLocal() as session:
        text = assemble_submission_text(session, submission_id)
    return submission_id, text


# --- the systems -------------------------------------------------------------


def run_irb_explorer(
    *, case_id: str, submission_id: str, submission_text: str, provider_factory
) -> SystemRun:
    """Drive the real Stage 4 runner and read the results off the database."""
    from review.routing import ReviewRunnerError
    from review.runner import run_review

    run = SystemRun(system="irb_explorer", case_id=case_id, submission_text=submission_text)
    try:
        run_review(submission_id, provider_factory=provider_factory)
    except ReviewRunnerError as exc:
        run.error = str(exc)[:500]

    with SessionLocal() as session:
        for check in session.scalars(
            select(ReviewCheck).where(ReviewCheck.submission_id == submission_id)
        ).all():
            if check.outcome == "pass":
                run.passed_checks.append(check.check_id)
            elif check.outcome == "not_applicable":
                run.not_applicable_checks.append(check.check_id)
            if check.llm_call_id:
                run.llm_call_ids.append(check.llm_call_id)

        for finding in session.scalars(
            select(Finding).where(Finding.submission_id == submission_id)
        ).all():
            run.findings.append(
                SystemFinding(
                    check_id=finding.check_id,
                    severity=finding.severity,
                    citation=finding.citation_section_id,
                    finding_text=finding.finding_text or "",
                    evidence_excerpt=finding.evidence_excerpt,
                )
            )
        _tally_calls(session, run)
    return run


def run_baseline(
    *,
    system: str,
    case_id: str,
    submission_text: str,
    provider_factory,
) -> SystemRun:
    """One call, whole submission, no scaffolding."""
    settings = get_group(SettingsGroup.LLM)
    assert isinstance(settings, LLMSettings)
    if system == "raw_chatgpt":
        provider, model = "openai_direct", "gpt-4o"
    else:
        provider, model = "anthropic_direct", settings.review_model

    run = SystemRun(system=system, case_id=case_id, submission_text=submission_text)
    try:
        result = llm_client.call(
            provider=provider,
            prompt_id=f"eval_baseline_{system}",
            prompt_version=BASELINE_PROMPT_VERSION,
            model=model,
            system=BASELINE_SYSTEM,
            messages=[
                {
                    "role": "user",
                    "content": BASELINE_USER_TEMPLATE.format(
                        submission_text=submission_text
                    ),
                }
            ],
            # No submission_id: eval rows stay out of any real trail, and
            # export.py filters on the signal.* prefix so nothing is emitted.
            submission_id=None,
            max_tokens=2000,
            provider_factory=provider_factory,
        )
    except Exception as exc:
        run.error = str(exc)[:500]
        return run

    run.llm_call_ids.append(result.llm_call_id)
    run.input_tokens = result.input_tokens or 0
    run.output_tokens = result.output_tokens or 0
    run.latency_ms = result.latency_ms

    payload = _parse_baseline(result.text)
    if payload is None:
        run.error = "unparseable JSON"
        return run

    for item in payload.get("findings", []):
        if not isinstance(item, dict):
            continue
        run.findings.append(
            SystemFinding(
                check_id=str(item.get("check_id", "")),
                severity=str(item.get("severity", "major")),
                citation=item.get("citation"),
                finding_text=str(item.get("finding_text", "")),
                evidence_excerpt=item.get("evidence_excerpt"),
            )
        )
    return run


def _parse_baseline(text: str) -> dict | None:
    """Best-effort JSON extraction, deliberately generous.

    A baseline that wraps its JSON in markdown fences should not be scored as
    a total failure — that would flatter us. Strip the obvious wrappers and
    give it every reasonable chance.
    """
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = candidate.split("```")[1]
        if candidate.startswith("json"):
            candidate = candidate[4:]
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end == -1:
        return None
    try:
        parsed = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _tally_calls(session, run: SystemRun) -> None:
    if not run.llm_call_ids:
        return
    for call in session.scalars(
        select(LLMCall).where(LLMCall.id.in_(run.llm_call_ids))
    ).all():
        run.input_tokens += call.input_tokens or 0
        run.output_tokens += call.output_tokens or 0
        run.latency_ms += call.latency_ms or 0


__all__ = [
    "BASELINE_PROMPT_VERSION",
    "BASELINE_SYSTEM",
    "SYSTEM_IDS",
    "SystemFinding",
    "SystemRun",
    "run_baseline",
    "run_irb_explorer",
    "seed_submission_from_fixture",
]
