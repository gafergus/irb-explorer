"""Seed a fully-worked demo study, so the app opens on something real.

    PYTHONPATH=src .venv/bin/python scripts/seed_demo.py            # dev DB
    PYTHONPATH=src .venv/bin/python scripts/seed_demo.py --reset    # wipe first

An empty console demos badly and screenshots worse. This produces one
submission that has been all the way through Stage 4 — checks run, one real
finding pending disposition, the stepper populated — using the same code paths
a real submission takes, with a stubbed provider instead of a live model.

**The content is invented.** Names, drug, and institution are fictional. This
script writes to whatever DATABASE_URL points at, so it refuses to run unless
the target looks like a dev or demo database.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DOCUMENTS = {
    "protocol": """PROTOCOL — Sleep Quality and Mood in Adults with
Treatment-Resistant Depression

1. Objective
To evaluate whether a six-week behavioural sleep intervention improves mood in
adults with treatment-resistant depression.

2. Design
Randomised, wait-list controlled. Sixty adult participants recruited from the
outpatient clinic.

3. Procedures
Weekly 50-minute sessions with a trained therapist, daily sleep diaries, and
validated mood inventories at baseline, week 6, and week 12. No medication
change is made as part of this study.

4. Risks
Minimal risk. Some participants may find discussion of sleep difficulty or low
mood distressing; sessions may be paused at the participant's request and the
clinical team remains available throughout.

5. Data and Safety Monitoring
The principal investigator reviews dropout and adverse experiences weekly.
Given the minimal-risk behavioural design, no independent monitoring board is
proposed.

6. Confidentiality
Study data are held on institutional encrypted storage and identified by study
number in all analysis datasets.
""",
    "consent": """INFORMED CONSENT — Sleep and Mood Study

You are invited to take part in a research study of a behavioural programme
intended to improve sleep in adults being treated for depression.

PROCEDURES
You would attend six weekly 50-minute sessions and complete brief
questionnaires about your sleep and mood at three points over twelve weeks.

RISKS
Risks are minimal. You may find some discussion upsetting. You may pause or
stop a session at any time, and your clinical care will not be affected.

BENEFITS
Your sleep may improve. This is not guaranteed.

VOLUNTARY PARTICIPATION
Taking part is voluntary. You may withdraw at any time without giving a reason.

CONFIDENTIALITY
Your records will be kept confidential to the extent permitted by law.

QUESTIONS
Contact the study team with any questions about the research.
""",
    "hipaa_auth": """HIPAA AUTHORIZATION

I authorise the use and disclosure of my protected health information for the
research described in the consent form. This authorisation expires at the end
of the study. I may revoke it in writing at any time.
""",
}

#: One failing check, one passing. A demo where everything passes shows nothing
#: about what the product is for; a demo where everything fails looks broken.
_FAIL = json.dumps(
    {
        "outcome": "fail_major",
        "finding_text": (
            "The consent form does not describe what happens to information "
            "already collected if a participant withdraws. 45 CFR 46.116(c)(8) "
            "requires that the consent process address the consequences of "
            "withdrawal and the procedure for orderly termination."
        ),
        "evidence_excerpt": (
            "Taking part is voluntary. You may withdraw at any time without "
            "giving a reason."
        ),
        "reasoning": (
            "The withdrawal statement establishes the right to withdraw but is "
            "silent on the disposition of data already collected."
        ),
        "confidence": "high",
    }
)
_PASS = json.dumps(
    {
        "outcome": "pass",
        "finding_text": "",
        "evidence_excerpt": (
            "Study data are held on institutional encrypted storage and "
            "identified by study number in all analysis datasets."
        ),
        "reasoning": (
            "The protocol describes encrypted storage and coded analysis "
            "datasets, which satisfies the criterion."
        ),
        "confidence": "high",
    }
)


def _guard_target() -> None:
    """Refuse to seed anything that does not look like a dev or demo database.

    This script inserts fabricated studies. Running it against a real
    institution's database would put invented PI names into a regulatory record.
    """
    url = os.environ.get("DATABASE_URL", f"sqlite:///{REPO_ROOT}/irb_explorer.db")
    lowered = url.lower()
    safe = any(
        token in lowered for token in ("irb_explorer.db", "demo", "dev", "test", "tmp")
    )
    if not safe:
        sys.exit(
            f"refusing to seed demo data into {url!r}.\n"
            "This inserts fabricated studies. Point DATABASE_URL at a dev or "
            "demo database, or add 'demo' to its name if that is what it is."
        )


class _StubProvider:
    """Returns queued check responses. No network, no key, no cost."""

    def __init__(self, responses: list[str], default: str) -> None:
        self._responses = list(responses)
        self._default = default

    def send(self, *, system, messages, model, max_tokens):
        from llm.providers.base import ProviderResult

        text = self._responses.pop(0) if self._responses else self._default
        return ProviderResult(text=text, input_tokens=1200, output_tokens=180)


def _submission_child_models() -> list:
    """Every mapped class with a `submission_id` FK, deepest-first.

    Ordered so that rows referencing `llm_calls` are removed before the calls
    themselves; within that, order does not matter because nothing else in the
    set references anything else in it.
    """
    from db.models import Base, LLMCall

    children = []
    for mapper in Base.registry.mappers:
        cls = mapper.class_
        table = mapper.local_table
        if table is None or cls is LLMCall:
            continue
        if any(
            fk.column.table.name == "submissions"
            for col in table.columns
            for fk in col.foreign_keys
        ):
            children.append(cls)
    # llm_calls last: review_checks and friends point at it.
    return children + [LLMCall]


def _reset_demo_studies() -> None:
    from db.models import (
        Determination,
        DeterminationLetter,
        Revision,
        Stipulation,
        Study,
        Submission,
    )
    from db.session import SessionLocal
    from sqlalchemy import select

    with SessionLocal() as session:
        studies = session.scalars(
            select(Study).where(Study.title.like("%Sleep Quality and Mood%"))
        ).all()
        submission_ids = [s.id for study in studies for s in study.submissions]

        if submission_ids:
            # Determination children first — they hang off determinations, not
            # submissions, so the schema walk below does not see them.
            det_ids = [
                d.id
                for d in session.scalars(
                    select(Determination).where(
                        Determination.submission_id.in_(submission_ids)
                    )
                ).all()
            ]
            if det_ids:
                for child in (DeterminationLetter, Stipulation, Revision):
                    for row in session.scalars(
                        select(child).where(child.determination_id.in_(det_ids))
                    ).all():
                        session.delete(row)
                session.flush()

            for model in _submission_child_models():
                if model is Submission:
                    continue
                for row in session.scalars(
                    select(model).where(model.submission_id.in_(submission_ids))
                ).all():
                    session.delete(row)
                session.flush()

        for study in studies:
            session.delete(study)
        session.commit()
        print(f"  removed {len(studies)} previous demo study(ies)")


def seed(reset: bool = False) -> str:
    from api.stages import initialize_stages
    from db.models import (
        DeidStatus,
        Document,
        DocumentKind,
        StageApplicability,
        StageName,
        ReviewCheck,
        Study,
        StudyStatus,
        Submission,
        SubmissionKind,
        SubmissionStage,
        SubmissionStatus,
    )
    from db.session import SessionLocal
    from ingest.storage import write_deidentified
    from review.runner import run_review
    from sqlalchemy import select

    if reset:
        # Delete in dependency order.
        #
        # A Study cascades to its Submissions and Documents, but eleven other
        # tables hold real foreign keys to submissions and do NOT cascade — and
        # SQLite enforces them now (see docs/postgres.md). Adding a cascade to
        # audit_events to make this one line would be far worse than a longer
        # function.
        #
        # The children list is DERIVED FROM THE SCHEMA rather than typed out,
        # because a hand-written list silently rots the next time a table gains
        # a submission_id — which is exactly how this function failed twice
        # while being written.
        _reset_demo_studies()

    with SessionLocal() as session:
        study = Study(
            title="Sleep Quality and Mood in Adults with Treatment-Resistant Depression",
            pi_name="Dr Amara Osei",
            description=(
                "Randomised wait-list controlled trial of a six-week behavioural "
                "sleep intervention. Demo data — invented, not a real study."
            ),
            status=StudyStatus.ACTIVE,
            created_at=datetime.utcnow() - timedelta(days=3),
        )
        session.add(study)
        session.flush()

        submission = Submission(
            study_id=study.id,
            kind=SubmissionKind.INITIAL,
            status=SubmissionStatus.DEIDENTIFIED,
            triage_classification="expedited_other",
            triage_confirmed_at=datetime.utcnow() - timedelta(days=1),
            submitted_at=datetime.utcnow() - timedelta(days=2),
        )
        session.add(submission)
        session.flush()
        submission_id = submission.id

        kinds = {
            "protocol": DocumentKind.PROTOCOL,
            "consent": DocumentKind.CONSENT,
            "hipaa_auth": DocumentKind.HIPAA_AUTH,
        }
        for name, text in DOCUMENTS.items():
            document = Document(
                submission_id=submission_id,
                kind=kinds[name],
                filename=f"{name}.pdf",
                original_path=f"demo/{name}.pdf",
                deid_status=DeidStatus.DONE,
            )
            session.add(document)
            session.flush()
            document.deidentified_path = write_deidentified(
                submission_id, document.id, json.dumps({"redacted_text": text})
            )

        initialize_stages(session, submission_id)
        for stage_name in (StageName.INTAKE, StageName.JURISDICTIONAL, StageName.TRIAGE):
            stage = session.scalars(
                select(SubmissionStage).where(
                    SubmissionStage.submission_id == submission_id,
                    SubmissionStage.stage_name == stage_name.value,
                )
            ).one()
            stage.applicability = StageApplicability.APPLICABLE.value
            stage.completed_at = datetime.utcnow() - timedelta(days=1)
        review_stage = session.scalars(
            select(SubmissionStage).where(
                SubmissionStage.submission_id == submission_id,
                SubmissionStage.stage_name == StageName.REVIEW.value,
            )
        ).one()
        review_stage.applicability = StageApplicability.APPLICABLE.value
        session.commit()

    print("  running Stage 4 with a stubbed provider…")
    stub = _StubProvider([_FAIL], default=_PASS)
    try:
        run_review(submission_id, provider_factory=lambda _name: stub)
    except Exception as exc:  # the runner raises if any check fails to parse
        print(f"  note: review finished with {exc}")

    return submission_id


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="seed_demo")
    parser.add_argument(
        "--reset", action="store_true", help="remove previous demo studies first"
    )
    args = parser.parse_args(argv)

    _guard_target()
    print("Seeding demo data…")
    submission_id = seed(reset=args.reset)
    print(f"\nDone. Submission {submission_id[:8]} is through Stage 4.")
    print("Start the app and open the study from the dashboard.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
