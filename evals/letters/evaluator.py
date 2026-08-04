"""Golden-file evaluator for determination letters.

Letters are Jinja renders over deterministic tokens plus analyst-authored
prose — no LLM anywhere in the path — so they are exactly what golden-file
testing is for. A template edit that changes what a PI reads shows up as a
diff a human must approve.

The evaluator drives the *real* generator (``letters.generator``), not a
reimplementation, so the two cannot drift.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from db.models import (
    Determination,
    Stipulation,
    Study,
    Submission,
    User,
)
from letters.generator import render_letter_markdown
from style.lint import lint_markdown

CASES_FILE = Path(__file__).parent / "cases.yaml"
GOLDEN_DIR = Path(__file__).parent / "golden"


@dataclass(frozen=True, slots=True)
class LetterCase:
    id: str
    description: str
    outcome: str
    review_type: str
    study_title: str
    pi_name: str
    analyst_name: str
    rationale: str
    stipulations: tuple[dict[str, Any], ...]
    expected_lint_errors: frozenset[str]


@dataclass(frozen=True, slots=True)
class CaseResult:
    case_id: str
    rendered: str
    golden: str | None
    lint_error_codes: frozenset[str]
    expected_lint_errors: frozenset[str]

    @property
    def golden_exists(self) -> bool:
        return self.golden is not None

    @property
    def matches(self) -> bool:
        return self.golden is not None and self.rendered == self.golden

    @property
    def unexpected_lint_errors(self) -> frozenset[str]:
        """Banned vocabulary that is NOT a recorded, SME-known exception."""
        return self.lint_error_codes - self.expected_lint_errors

    @property
    def stale_lint_expectations(self) -> frozenset[str]:
        """Recorded exceptions that no longer occur — the list must shrink."""
        return self.expected_lint_errors - self.lint_error_codes


def load_cases() -> tuple[datetime, list[LetterCase]]:
    raw = yaml.safe_load(CASES_FILE.read_text())
    as_of = datetime.fromisoformat(raw["as_of"])
    cases = [
        LetterCase(
            id=c["id"],
            description=(c.get("description") or "").strip(),
            outcome=c["outcome"],
            review_type=c["review_type"],
            study_title=c["study_title"],
            pi_name=c["pi_name"],
            analyst_name=c["analyst_name"],
            rationale=(c.get("rationale") or "").strip(),
            stipulations=tuple(c.get("stipulations") or ()),
            expected_lint_errors=frozenset(c.get("expected_lint_errors") or ()),
        )
        for c in raw["cases"]
    ]
    return as_of, cases


def golden_path(case_id: str) -> Path:
    return GOLDEN_DIR / f"{case_id}.md"


def _stable_id(case_id: str, kind: str) -> str:
    """A UUID derived from the case, so a golden file is byte-stable.

    ``submission_id`` and ``irb_number`` are rendered into every letter. With
    random UUIDs the goldens would diff on every run; normalising them
    afterwards would mean the golden no longer shows what a PI actually
    receives. Deriving them instead keeps the golden literal.
    """
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"irb-explorer/eval/{case_id}/{kind}"))


def _build_determination(session: Session, case: LetterCase) -> Determination:
    """Persist the minimum object graph the generator reads."""
    slug = case.analyst_name.lower().replace(" ", ".")
    analyst = User(
        id=_stable_id(case.id, "user"),
        subject_id=f"eval:{case.id}",
        email=f"{slug}@example.edu",
        display_name=case.analyst_name,
    )
    session.add(analyst)

    study = Study(
        id=_stable_id(case.id, "study"),
        title=case.study_title,
        pi_name=case.pi_name,
    )
    session.add(study)
    session.flush()

    submission = Submission(
        id=_stable_id(case.id, "submission"),
        study_id=study.id,
        triage_classification=case.review_type,
    )
    session.add(submission)
    session.flush()

    det = Determination(
        submission_id=submission.id,
        outcome=case.outcome,
        rationale=case.rationale,
        decided_by=analyst.id,
    )
    session.add(det)
    session.flush()

    for stip in case.stipulations:
        session.add(
            Stipulation(
                determination_id=det.id,
                seq=stip["seq"],
                text=stip["text"],
                citation_section_id=stip["citation"],
            )
        )
    session.flush()
    session.refresh(det)
    return det


def run_case(session: Session, case: LetterCase, as_of: datetime) -> CaseResult:
    det = _build_determination(session, case)
    _, rendered, _ = render_letter_markdown(session, det, now=as_of)

    path = golden_path(case.id)
    golden = path.read_text() if path.exists() else None

    # A rendered letter must not carry banned vocabulary. Warnings are register
    # nits an SME may accept; errors are hard-constraint-#5 violations.
    errors = frozenset(
        f.code for f in lint_markdown(rendered) if f.severity == "error"
    )
    return CaseResult(
        case_id=case.id,
        rendered=rendered,
        golden=golden,
        lint_error_codes=errors,
        expected_lint_errors=case.expected_lint_errors,
    )


def write_golden(result: CaseResult) -> Path:
    GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
    path = golden_path(result.case_id)
    path.write_text(result.rendered)
    return path
