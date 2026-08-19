"""Confirmed Stage 4 findings must arrive at Stage 5 as stipulations.

Reported by an SME on 2026-08-19:

    "The system had several findings which I confirmed, but when I pushed to
    stage 5, the determination, none of the findings were pulled in as
    stipulations."

Both halves of that path were built and neither was wrong.
`determination/stipulation_drafting.draft_stipulations` had unit tests and
passed them; `api/determination.py` called it and returned the result as
`draft_stipulations`. What nothing tested was the join — whether the field the
server computes is the field the screen reads. It was not: the only occurrence
of `draft_stipulations` in the whole frontend was the generated type
definition.

These tests cover the seam from both sides. This file is the server half: the
API must actually carry the drafts. `frontend/src/components/
DeterminationPanel.test.tsx` is the client half.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app import create_app
from db.models import FindingStatus

from .test_stipulation_drafting import REVIEW_TYPE, _seed


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app())


def _state(client: TestClient, sub_id: str) -> dict:
    r = client.get(f"/api/submissions/{sub_id}/determination")
    assert r.status_code == 200, r.text
    return r.json()


def test_the_api_carries_drafts_for_confirmed_findings(client: TestClient) -> None:
    """The SME's exact situation: several findings, all confirmed."""
    sub_id = _seed(
        findings=[
            ("informed_consent", "major", FindingStatus.ACCEPTED.value),
            ("risks_minimized", "major", FindingStatus.ACCEPTED.value),
            ("privacy_confidentiality", "minor", FindingStatus.MODIFIED.value),
        ]
    )
    drafts = _state(client, sub_id)["draft_stipulations"]
    assert len(drafts) == 3, "every confirmed finding must propose a stipulation"
    assert all(d["text"].strip() for d in drafts)
    assert all(d["source_finding_id"] for d in drafts), (
        "each draft must name the finding it came from, or the analyst cannot "
        "tell what they are being asked to send"
    )


def test_rejected_findings_do_not_propose_stipulations(client: TestClient) -> None:
    """The analyst threw it out; it must not come back in the letter."""
    sub_id = _seed(
        findings=[("informed_consent", "major", FindingStatus.REJECTED.value)]
    )
    assert _state(client, sub_id)["draft_stipulations"] == []


def test_pending_findings_do_not_propose_stipulations(client: TestClient) -> None:
    """Undispositioned means the analyst has not agreed to it yet."""
    sub_id = _seed(
        findings=[("informed_consent", "major", FindingStatus.PENDING.value)]
    )
    assert _state(client, sub_id)["draft_stipulations"] == []


def test_drafts_are_ready_to_send_not_internal_finding_text(
    client: TestClient,
) -> None:
    """"reformatted into stipulations that are ready to be sent to the
    investigator" — the SME's words. A finding is written for the Board; a
    stipulation addresses the investigator and asks for something."""
    sub_id = _seed(
        findings=[("informed_consent", "major", FindingStatus.ACCEPTED.value)]
    )
    text = _state(client, sub_id)["draft_stipulations"][0]["text"]
    assert "please" in text.lower() or "revise" in text.lower() or "provide" in text.lower(), (
        f"draft does not read as a request to the investigator: {text!r}"
    )
