"""Shared test helpers for LLM-stub providers and submission seeding.

Imported by tests/jurisdictional/test_runner.py and tests/triage/test_runner.py
to avoid duplicating the stub provider, factory, and submission-seeding logic.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from api.stages import initialize_stages
from db.models import (
    DeidStatus,
    Document,
    DocumentKind,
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
from llm.providers.base import ProviderName, ProviderResult

_GARBAGE = "I am sorry, I cannot produce JSON today."


class _SeqProvider:
    """Returns queued responses in order; falls back to a caller-supplied
    default when the queue is exhausted.

    The `default` is set at construction time so jurisdictional and triage
    stubs can supply their own valid payloads without coupling this module
    to either schema.
    """

    def __init__(
        self,
        responses: list[str] | None = None,
        *,
        default: str,
    ) -> None:
        self._responses = list(responses or [])
        self._default = default
        self.calls: list[dict[str, Any]] = []

    def send(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
    ) -> ProviderResult:
        self.calls.append(
            {
                "system": system,
                "messages": messages,
                "model": model,
                "max_tokens": max_tokens,
            }
        )
        text = self._responses.pop(0) if self._responses else self._default
        return ProviderResult(text=text, input_tokens=10, output_tokens=5)


def make_factory(stub: _SeqProvider) -> Any:
    """Return a provider_factory callable that always returns `stub`."""

    def _fn(_name: ProviderName) -> _SeqProvider:
        return stub

    return _fn


def seed_submission(
    docs: list[tuple[DocumentKind, str, str]] | None = None,
    *,
    applicable_stage: StageName | None = None,
) -> str:
    """Create Study → Submission (+ stage rows) → Documents with real
    de-identified JSON blobs in the tmp STORAGE_DIR.

    Args:
        docs: list of (kind, filename, text) tuples; pass ``[]`` for no docs.
        applicable_stage: when given, the named stage's applicability is set to
            ``applicable`` after ``initialize_stages`` runs.  Pass
            ``StageName.TRIAGE`` for triage tests, or ``None`` to leave all
            stages at their initialized defaults (used by jurisdictional tests
            which do not need an explicit applicability override).

    Returns the new submission id.
    """
    with SessionLocal() as s:
        study = Study(title="t", pi_name="pi", status=StudyStatus.ACTIVE)
        s.add(study)
        s.flush()
        sub = Submission(
            study_id=study.id,
            kind=SubmissionKind.INITIAL,
            status=SubmissionStatus.DEIDENTIFIED,
        )
        s.add(sub)
        s.flush()
        initialize_stages(s, sub.id)
        if applicable_stage is not None:
            stage = (
                s.query(SubmissionStage)
                .filter_by(
                    submission_id=sub.id,
                    stage_name=applicable_stage.value,
                )
                .one()
            )
            stage.applicability = StageApplicability.APPLICABLE.value
        s.commit()
        submission_id = sub.id

    for kind, filename, text in docs or []:
        document_id = str(uuid.uuid4())
        locator = write_deidentified(
            submission_id,
            document_id,
            json.dumps(
                {
                    "redacted_text": text,
                    "presidio_spans": [],
                    "llm_added_spans": [],
                    "needs_human_review": False,
                    "llm_call_ids": [],
                    "error_message": None,
                }
            ),
        )
        with SessionLocal() as s:
            s.add(
                Document(
                    id=document_id,
                    submission_id=submission_id,
                    kind=kind,
                    filename=filename,
                    original_path="unused",
                    deidentified_path=locator,
                    deid_status=DeidStatus.DONE,
                )
            )
            s.commit()
    return submission_id
