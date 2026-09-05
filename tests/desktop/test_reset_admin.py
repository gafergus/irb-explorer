"""`--reset-admin` — the forgotten-password recovery path — against a
database migration 0028 changed underneath it.

Migration 0028 added `user_module_roles` and `super_admin_grants`, both FK'd
to `users.id` with no cascade. SQLite runs `PRAGMA foreign_keys=ON`
(db/session.py), so `delete(User)` alone now raises `IntegrityError` the
moment either table holds a row referencing that user — and
`user_module_roles` always does for a desktop admin: `create_local_admin`
grants `irb_review:admin` in the same transaction that creates the account.
This was not an edge case; it broke the recovery path for every install.

These tests exercise `desktop.main._reset_admin` directly against a database
seeded with exactly what the coordinator asked for: module roles AND a
vendor grant.

**And against a database where the admin actually used the app.** That was a
known defect until migration 0031: `Submission.analyst_user_id_fk`,
`Finding.analyst_user_id`, `Determination.decided_by`, `KBDocument.uploaded_by`,
`JurisdictionalCheck.analyst_user_id`, `TriageClassification.analyst_user_id`
and `AuditEvent.user_id_fk` all FK'd `users.id` with no cascade, so
`delete(User)` raised the moment the admin had dispositioned a finding or
signed a determination — on every install where the recovery path matters.
0031 replaced those FKs with an (id, name) attribution snapshot, and
`test_reset_admin_on_an_install_where_the_admin_did_the_work` is what proves
it: it seeds real work through the real writers first, and asserts the work
still names the analyst afterwards.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from desktop.main import _reset_admin
from db.models import (
    AuditEvent,
    Determination,
    Finding,
    JurisdictionalCheck,
    KBDocument,
    TriageClassification,
    SuperAdminGrant,
    SystemAdmin,
    User,
    UserModuleRole,
    UserSession,
)
from db.session import SessionLocal


def _seed(*, with_vendor_grant: bool) -> None:
    """A desktop admin (which always holds a module role -- see module
    docstring) and, optionally, a vendor grant naming them as both the
    grantee and the granter (a local single-user install has nobody else)."""
    from auth import local as local_auth

    with SessionLocal() as session:
        admin = local_auth.create_local_admin("smeadmin", "s3cure-password", session)
        admin_id = admin.id

    if with_vendor_grant:
        with SessionLocal() as session:
            session.add(
                SuperAdminGrant(
                    user_id=admin_id,
                    granted_by=admin_id,
                    reason="vendor troubleshooting",
                    granted_at=datetime.utcnow(),
                    expires_at=datetime.utcnow() + timedelta(hours=8),
                )
            )
            session.commit()


def _counts() -> dict[str, int]:
    with SessionLocal() as s:
        return {
            "users": s.query(User).count(),
            "sessions": s.query(UserSession).count(),
            "module_roles": s.query(UserModuleRole).count(),
            "grants": s.query(SuperAdminGrant).count(),
            "system_admins": s.query(SystemAdmin).count(),
        }


def test_reset_admin_does_not_raise_with_a_module_role_present(tmp_path):
    """The guaranteed case: every desktop admin holds one the instant they
    exist, so this alone reproduces the regression migration 0028 caused."""
    _seed(with_vendor_grant=False)
    counts_before = _counts()
    assert counts_before["module_roles"] == 1  # precondition: the regression is live
    # And migration 0029's row, which `create_local_admin` writes in the same
    # transaction. Mutation: drop `delete(SystemAdmin)` from `_reset_admin` —
    # `system_admins.user_id` FKs `users.id` and does not cascade, so the
    # reset raises IntegrityError on every desktop install, exactly as it did
    # for `user_module_roles` after 0028.
    assert counts_before["system_admins"] == 1

    rc = _reset_admin(tmp_path)

    assert rc == 0
    assert _counts() == {
        "users": 0,
        "sessions": 0,
        "module_roles": 0,
        "grants": 0,
        "system_admins": 0,
    }


def test_reset_admin_does_not_raise_with_a_vendor_grant_present(tmp_path):
    """The coordinator's exact scenario: module roles AND a vendor grant."""
    _seed(with_vendor_grant=True)
    counts_before = _counts()
    assert counts_before["module_roles"] == 1
    assert counts_before["grants"] == 1

    rc = _reset_admin(tmp_path)

    assert rc == 0
    assert _counts() == {
        "users": 0,
        "sessions": 0,
        "module_roles": 0,
        "grants": 0,
        "system_admins": 0,
    }


def test_reset_admin_reopens_setup_through_the_real_app(monkeypatch, tmp_path):
    """End-to-end through the actual CLI-adjacent function and the real API,
    not just "no exception": setup must be reachable again afterward, which
    is the entire point of the recovery path.
    """
    from fastapi.testclient import TestClient

    from app import create_app

    monkeypatch.setenv("AUTH_MODE", "local")
    monkeypatch.setenv("IRB_DATA_DIR", str(tmp_path))
    client = TestClient(create_app())

    assert (
        client.post(
            "/api/desktop/setup-admin",
            json={"username": "smeadmin", "password": "s3cure-password"},
        ).status_code
        == 200
    )
    assert client.get("/api/desktop/status").json()["admin_exists"] is True

    rc = _reset_admin(tmp_path)
    assert rc == 0

    assert client.get("/api/desktop/status").json()["admin_exists"] is False
    # And the recovery path actually recovers: setup can run again.
    assert (
        client.post(
            "/api/desktop/setup-admin",
            json={"username": "newadmin", "password": "s3cure-password-2"},
        ).status_code
        == 200
    )


def _seed_real_work(admin_id: str, admin_email: str) -> str:
    """What an install that has been USED looks like: a submission the admin
    is on, a finding they dispositioned, a determination they signed, a KB
    document they uploaded, gate and triage decisions, and audit rows naming
    them. Every table that FK'd `users.id` before migration 0031 is
    represented except the three learning-loop ones (`element_feedback`,
    `example_candidates`, `example_sets`), which tests/attribution covers; the
    point is that `delete(User)` has to survive all of them.

    Returns the submission id.
    """
    from llm_stub import seed_submission

    from audit.log import record_event
    from db.models import (
        FindingAction,
        ReviewCheck,
        Severity,
        StageName,
        Submission,
    )
    from review.decisions import decide_finding

    submission_id = seed_submission([], applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        sub = s.get(Submission, submission_id)
        sub.triage_classification = "convened_other"
        sub.analyst_user_id_fk = admin_id
        sub.analyst_user_name = "smeadmin"
        check = ReviewCheck(
            submission_id=submission_id,
            check_id="risks_minimized",
            outcome="fail_major",
            evidence_excerpt="excerpt",
            reasoning="reasoning",
            confidence="high",
        )
        s.add(check)
        s.flush()
        finding = Finding(
            submission_id=submission_id,
            check_id="risks_minimized",
            review_check_id=check.id,
            severity=Severity.MAJOR.value,
            status="pending",
            finding_text="The criterion at the cited CFR section is not met.",
        )
        s.add(finding)
        s.add(
            JurisdictionalCheck(
                submission_id=submission_id,
                gate="human_subjects",
                result="yes",
                analyst_user_id=admin_id,
                analyst_user_name="smeadmin",
            )
        )
        s.add(
            TriageClassification(
                submission_id=submission_id,
                proposed_review_type="convened_other",
                analyst_user_id=admin_id,
                analyst_user_name="smeadmin",
            )
        )
        s.add(
            KBDocument(
                title="SOP 401",
                kind="sop",
                filename="sop401.pdf",
                original_path="kb/sop401.pdf",
                uploaded_by=admin_id,
                uploaded_by_name="smeadmin",
            )
        )
        s.add(
            Determination(
                submission_id=submission_id,
                suggested_outcome="approved",
                outcome="approved",
                decided_by=admin_id,
                decided_by_name="smeadmin",
            )
        )
        record_event(
            event_type="determination.outcome_chosen",
            submission_id=submission_id,
            user_id=admin_email,
            user_id_fk=admin_id,
            payload={"outcome": "approved"},
            session=s,
        )
        s.commit()
        finding_id = finding.id

    with SessionLocal() as s:
        decide_finding(
            s,
            submission_id=submission_id,
            finding_id=finding_id,
            action=FindingAction.ACCEPT,
            reason_code=None,
            user_id=admin_email,
            user_id_fk=admin_id,
        )
        s.commit()
    return submission_id


def test_reset_admin_on_an_install_where_the_admin_did_the_work(tmp_path):
    """The case the recovery path exists for, and the one it used to fail on.

    Mutation: revert migration 0031's FK drop on any of the six actor columns
    seeded here (flip its `had_fk` entry to False) and this raises
    `IntegrityError` — the exact defect, reproduced.

    Second mutation, subtler and worse: making those FKs `ON DELETE SET NULL`
    instead. The reset would pass, and the assertions below would fail —
    which is the point of asserting them. A recovery path that silently
    unsigns a determination is not a fix.
    """
    _seed(with_vendor_grant=True)
    with SessionLocal() as s:
        admin = s.query(User).one()
        admin_id, admin_email = admin.id, admin.email
    submission_id = _seed_real_work(admin_id, admin_email)

    rc = _reset_admin(tmp_path)

    assert rc == 0
    assert _counts() == {
        "users": 0,
        "sessions": 0,
        "module_roles": 0,
        "grants": 0,
        "system_admins": 0,
    }

    with SessionLocal() as s:
        from db.models import Submission

        assert s.get(Submission, submission_id).analyst_user_name == "smeadmin"
        finding = s.query(Finding).one()
        assert (finding.analyst_user_id, finding.analyst_user_name) == (
            admin_id,
            "smeadmin",
        )
        assert s.query(Determination).one().decided_by_name == "smeadmin"
        assert s.query(KBDocument).one().uploaded_by_name == "smeadmin"
        assert s.query(JurisdictionalCheck).one().analyst_user_name == "smeadmin"
        assert s.query(TriageClassification).one().analyst_user_name == "smeadmin"
        chosen = (
            s.query(AuditEvent)
            .filter_by(event_type="determination.outcome_chosen")
            .one()
        )
        assert (chosen.user_id_fk, chosen.user_name) == (admin_id, "smeadmin")
