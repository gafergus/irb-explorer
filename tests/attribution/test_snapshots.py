"""Attribution snapshots: the record of what someone did outlives their account.

Migration 0031's bargain, in three parts, each with tests here:

1. Every actor column carries a display-name snapshot written at the moment of
   the action, and no foreign key to `users`.
2. Deleting a user therefore succeeds, and takes only their ACCESS with it.
3. What they did still says who did it — by name, without a `users` row.

The structural test is the one that keeps this true: a new actor column
declared with a `ForeignKey("users.id")` fails it, which is the failure mode
that produced the defect in the first place.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from llm_stub import seed_submission
from sqlalchemy import delete

from attribution import actor_display_name, attributed_name, display_name_of
from audit.log import record_event
from db.models import (
    AuditEvent,
    Base,
    Determination,
    Finding,
    FindingAction,
    JurisdictionalCheck,
    KBDocument,
    StageName,
    Submission,
    SuperAdminGrant,
    SystemAdmin,
    TriageClassification,
    User,
    UserModuleRole,
    UserSession,
)
from db.session import SessionLocal
from determination.workflow import record_decision
from review.decisions import decide_finding

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The four FKs to `users.id` that migration 0031 deliberately KEPT. Each row
#: IS a live access grant rather than a statement about the past, and access
#: must not outlive the person: deleting a user deletes them.
ACCESS_FKS = {
    ("user_sessions", "user_id"),
    ("user_module_roles", "user_id"),
    ("system_admins", "user_id"),
    ("super_admin_grants", "user_id"),
}


def _migration_0031():
    path = REPO_ROOT / "alembic" / "versions" / "0031_attribution_snapshots.py"
    spec = importlib.util.spec_from_file_location("m0031", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _user(name: str | None = "Dana Reyes", **kw) -> User:
    """A user row, committed. Not `create_local_admin` — these tests are about
    attribution, and several of them want a second person."""
    with SessionLocal() as s:
        user = User(
            subject_id=kw.pop("subject_id", f"idp:{name or 'nobody'}"),
            email=kw.pop("email", "dana@example.edu"),
            display_name=name,
            institution="Test University",
            **kw,
        )
        s.add(user)
        s.commit()
        s.refresh(user)
        s.expunge(user)
    return user


# ---------------------------------------------------------------------------
# Structural: the shape the rest of this depends on
# ---------------------------------------------------------------------------


def test_no_actor_column_foreign_keys_users():
    """Only access rows may FK `users.id`; attribution never may.

    An FK is a standing claim that the referenced row still exists, and every
    way of satisfying one at delete time is wrong for attribution: RESTRICT is
    the bug this work fixes, CASCADE destroys the review record, SET NULL
    erases who made it. So the rule is structural, not a convention someone
    has to remember.

    Mutation this catches: re-declaring any actor column with
    `ForeignKey("users.id")` (or adding a new one), which is exactly how the
    original defect arrived.
    """
    found = set()
    for table in Base.metadata.tables.values():
        for column in table.columns:
            for fk in column.foreign_keys:
                if fk.column.table.name == "users":
                    found.add((table.name, column.name))

    assert found == ACCESS_FKS, (
        "FKs to users.id changed. Attribution columns must carry a "
        "(id, name) snapshot and NO foreign key — see attribution.py and "
        f"migration 0031. Unexpected: {sorted(found - ACCESS_FKS)}; "
        f"missing: {sorted(ACCESS_FKS - found)}"
    )


def test_migration_0031_and_the_model_agree():
    """Migration 0031's list and the ORM say the same thing.

    One direction only: everything the migration names must exist on the
    model. The other direction — a model column the migration never heard of
    — is normal and expected (a table created AFTER 0031 declares both halves
    in its own migration), and is covered by
    `test_every_actor_column_on_the_model_carries_a_name_snapshot` below,
    which reads the model rather than any list.

    Mutation this catches: adding a `*_name` column to the migration but not
    to `db/models.py` (or the reverse) — the writer would then set an
    attribute the mapper does not persist, silently.
    """
    for table_name, id_col, name_col, _had_fk in _migration_0031().ACTOR_COLUMNS:
        table = Base.metadata.tables[table_name]
        assert id_col in table.columns, f"{table_name}.{id_col} is gone"
        assert name_col in table.columns, (
            f"{table_name}.{name_col} is in migration 0031 but not in models.py"
        )


#: Columns the discovery below finds and that are NOT actor ids. Each needs a
#: reason, because this set is the only way past the rule.
#:
#: - `audit_events.user_id` is the free-form actor STRING that rides every
#:   audit row — an email on some call sites, a `users.id` on others,
#:   `VARCHAR(64)` and continuous with pre-auth history. Its `users.id` half
#:   is the sibling column `user_id_fk`, which the discovery finds and which
#:   carries `user_name`. Requiring a snapshot for both would mean two names
#:   for one actor.
#: - `brand_kit_versions.extracted_by` / `confirmed_by` are `VARCHAR(128)`
#:   from the pre-identity branding work and NOTHING in `src/` writes either
#:   one. They never held a `users.id`, so there is no id to snapshot a name
#:   beside. If the brand wizard ever starts recording who confirmed a kit,
#:   the column it writes is an actor column and belongs to the rule — delete
#:   the entry rather than widening it.
_NOT_ACTOR_COLUMNS = {
    ("audit_events", "user_id"),
    ("brand_kit_versions", "extracted_by"),
    ("brand_kit_versions", "confirmed_by"),
}


def _looks_like_an_actor_id(name: str) -> bool:
    """Does this column name claim to hold the id of a person who acted?

    Two shapes, which is every shape the schema actually uses: `<verb>_by`
    (`decided_by`, `granted_by`, `uploaded_by`, `enabled_by`) and anything
    carrying `user_id` (`analyst_user_id`, `removed_by_user_id`, `user_id_fk`,
    `analyst_user_id_fk`).
    """
    return name.endswith("_by") or "user_id" in name


def _snapshot_names(column: str) -> set[str]:
    """The `*_name` column names that would satisfy `column`'s snapshot.

    A set rather than one canonical spelling because the schema has three
    live conventions and picking one would fail a column that is correct:
    `decided_by` -> `decided_by_name`, `analyst_user_id` ->
    `analyst_user_name`, `removed_by_user_id` -> `removed_by_name`.
    """
    base = column[:-3] if column.endswith("_fk") else column
    candidates = {f"{column}_name", f"{base}_name"}
    if base.endswith("user_id"):
        stem = base[: -len("user_id")]
        candidates |= {f"{stem}user_name", f"{stem.rstrip('_')}_name"}
    if base.endswith("_id"):
        candidates.add(f"{base[:-3]}_name")
    return {c for c in candidates if c}


def discover_actor_columns() -> set[tuple[str, str]]:
    """Every actor id column on the mapped schema, found by reading it.

    Access rows are excluded by :data:`ACCESS_FKS` and non-actors by
    :data:`_NOT_ACTOR_COLUMNS`; everything else that looks like an actor id
    IS one, and must carry a snapshot.
    """
    found = set()
    for table in Base.metadata.tables.values():
        for column in table.columns:
            key = (table.name, column.name)
            if key in ACCESS_FKS or key in _NOT_ACTOR_COLUMNS:
                continue
            if _looks_like_an_actor_id(column.name):
                found.add(key)
    return found


def test_every_actor_column_on_the_model_carries_a_name_snapshot():
    """DISCOVERED from the schema, never read off a list.

    The list this replaced was migration 0031's `ACTOR_COLUMNS`, and a list
    is exactly what a new column is not on. Since 0031 dropped the foreign
    keys, the house style for an actor column is a bare `String(36)` — so the
    safest-LOOKING declaration (no constraint, no relationship, nothing to
    get wrong) was the one nothing checked: it got no name column, no entry
    anywhere, and no failing test. Reading the mapper closes that, because a
    column cannot be declared without the mapper seeing it.

    Mutation: add `approved_by: Mapped[str | None] = mapped_column(String(36))`
    to any model without an `approved_by_name` beside it. This fails naming
    it. (Restoring the old list-driven test passes that mutation.)
    """
    missing = []
    for table_name, column in sorted(discover_actor_columns()):
        columns = set(Base.metadata.tables[table_name].columns.keys())
        if not (_snapshot_names(column) & columns):
            missing.append(f"{table_name}.{column}")
    assert not missing, (
        "Actor columns with no attribution snapshot beside them. An actor id "
        "must travel with the display name it resolved to at write time, or "
        "the record stops naming anyone the moment the account is deleted — "
        "see attribution.py and migration 0031. Add a `*_name` column, or, "
        f"if it is not an actor id, say so in _NOT_ACTOR_COLUMNS: {missing}"
    )


def test_the_actor_column_discovery_still_sees_the_known_columns():
    """The test above is only as good as what it finds.

    A predicate narrowed until it matches nothing would make that test pass
    vacuously and silently, which is the same failure the list had. These are
    the three naming shapes in the schema, one example each, plus a floor on
    the count.

    Mutation: drop either clause of `_looks_like_an_actor_id`. This fails.
    """
    found = discover_actor_columns()
    for expected in (
        ("determinations", "decided_by"),          # <verb>_by
        ("findings", "analyst_user_id"),           # <role>_user_id
        ("audit_events", "user_id_fk"),            # the FK half, no prefix
        ("submissions", "analyst_user_id_fk"),     # both suffixes at once
        ("documents", "removed_by_user_id"),       # _by AND _user_id
    ):
        assert expected in found, f"the discovery no longer sees {expected}"
    assert len(found) >= 17, (
        f"the discovery found only {len(found)} actor columns; migration "
        "0031 alone named 17"
    )


def test_no_access_row_is_mistaken_for_an_actor_column():
    """The four kept FKs are access, not attribution, and must stay out.

    A `user_sessions.user_id` with a name snapshot beside it would be a
    session claiming to remember who its owner used to be called — and,
    worse, would suggest the row may outlive the account. It must not.

    Mutation: remove the `ACCESS_FKS` exclusion from `discover_actor_columns`.
    This fails; the snapshot test above would then demand a name column on
    all four.
    """
    assert not (discover_actor_columns() & ACCESS_FKS)


# ---------------------------------------------------------------------------
# The helper
# ---------------------------------------------------------------------------


def test_display_name_falls_back_through_username_and_email():
    """Mutation: reorder the fallbacks, or return None for a user with no
    display_name — a blank byline in a review record is worse than an ugly
    one, so this never returns empty."""
    named = User(subject_id="a", email="a@x.edu", display_name="Dana Reyes")
    no_name = User(subject_id="b", email="b@x.edu", username="dreyes")
    only_email = User(subject_id="c", email="c@x.edu")
    bare = User(id="uuid-9", subject_id="d", email="")

    assert display_name_of(named) == "Dana Reyes"
    assert display_name_of(no_name) == "dreyes"
    assert display_name_of(only_email) == "c@x.edu"
    assert display_name_of(bare) == "uuid-9"


def test_actor_display_name_is_none_for_an_unknown_id():
    """A write naming someone who is already gone records the id alone rather
    than raising. Mutation: raising (or returning the id as a name) here would
    make `record_event` fail on a deleted actor."""
    with SessionLocal() as s:
        assert actor_display_name(s, None) is None
        assert actor_display_name(s, "no-such-user") is None


def test_attributed_name_prefers_the_snapshot_over_the_live_row():
    """The read side. The snapshot wins even when the user still exists and
    has since been renamed: the record says what was true when the decision
    was made. Mutation: swapping the order makes a rename rewrite history."""
    user = _user("Dana Reyes")
    with SessionLocal() as s:
        s.get(User, user.id).display_name = "Dana Reyes-Okonkwo"
        s.commit()
    with SessionLocal() as s:
        assert attributed_name("Dana Reyes", s, user.id) == "Dana Reyes"
        assert attributed_name(None, s, user.id) == "Dana Reyes-Okonkwo"
        assert attributed_name("   ", s, user.id) == "Dana Reyes-Okonkwo"
        assert attributed_name(None, s, "gone") is None


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def _seed_finding(submission_id: str) -> str:
    from db.models import ReviewCheck, Severity

    with SessionLocal() as s:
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
        s.commit()
        return finding.id


def test_dispositioning_a_finding_snapshots_the_analyst_name():
    """Mutation: drop the `analyst_user_name = ...` line from
    `review/decisions.py` — the id is still written, so nothing else fails,
    and the name is only missed once the account is deleted."""
    user = _user("Dana Reyes")
    submission_id = seed_submission([], applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        s.get(Submission, submission_id).triage_classification = "convened_other"
        s.commit()
    finding_id = _seed_finding(submission_id)

    with SessionLocal() as s:
        decide_finding(
            s,
            submission_id=submission_id,
            finding_id=finding_id,
            action=FindingAction.ACCEPT,
            reason_code=None,
            user_id=user.email,
            user_id_fk=user.id,
        )
        s.commit()

    with SessionLocal() as s:
        finding = s.get(Finding, finding_id)
        assert finding.analyst_user_id == user.id
        assert finding.analyst_user_name == "Dana Reyes"


def test_reopening_a_finding_clears_the_name_with_the_id():
    """The snapshot is part of the disposition, so it goes when the
    disposition does. Mutation: leaving `analyst_user_name` set on reopen
    would leave a pending finding claiming an analyst decided it."""
    from review.decisions import reopen_finding

    user = _user("Dana Reyes")
    submission_id = seed_submission([], applicable_stage=StageName.REVIEW)
    with SessionLocal() as s:
        s.get(Submission, submission_id).triage_classification = "convened_other"
        s.commit()
    finding_id = _seed_finding(submission_id)

    with SessionLocal() as s:
        decide_finding(
            s,
            submission_id=submission_id,
            finding_id=finding_id,
            action=FindingAction.ACCEPT,
            reason_code=None,
            user_id=user.email,
            user_id_fk=user.id,
        )
        s.commit()
    with SessionLocal() as s:
        reopen_finding(
            s, submission_id=submission_id, finding_id=finding_id, user_id=user.email
        )
        s.commit()

    with SessionLocal() as s:
        finding = s.get(Finding, finding_id)
        assert finding.analyst_user_id is None
        assert finding.analyst_user_name is None


def test_recording_a_determination_snapshots_the_decider():
    """Mutation: drop `decided_by_name` from `determination/workflow.py` —
    the determination letter then signs itself "IRB Analyst" the moment the
    analyst's account is removed."""
    user = _user("Dana Reyes")
    submission_id = seed_submission([], applicable_stage=StageName.DETERMINATION)
    with SessionLocal() as s:
        s.add(Determination(submission_id=submission_id, suggested_outcome="approved"))
        s.commit()

    with SessionLocal() as s:
        det = record_decision(
            s,
            submission_id,
            outcome="approved",
            rationale="No findings kept.",
            user_id=user.email,
            user_id_fk=user.id,
        )
        s.commit()
        assert det.decided_by == user.id
        assert det.decided_by_name == "Dana Reyes"


def test_record_event_snapshots_the_actor_without_being_told():
    """`record_event` resolves the name from `user_id_fk` itself, so 40-odd
    call sites did not have to learn a new argument.

    Mutation: remove the `actor_display_name(...)` default in `audit/log.py`
    — every audit row written from here on carries an id and no name.
    """
    user = _user("Dana Reyes")
    with SessionLocal() as s:
        event = record_event(
            event_type="auth.module_role_granted",
            user_id=user.email,
            user_id_fk=user.id,
            payload={"source": "admin"},
            session=s,
        )
        s.commit()
        assert event.user_name == "Dana Reyes"

    with SessionLocal() as s:
        anonymous = record_event(event_type="study.created", user_id="system", session=s)
        s.commit()
        assert anonymous.user_name is None


# ---------------------------------------------------------------------------
# The point of all of it: a user can be deleted
# ---------------------------------------------------------------------------


def _delete_user(user_id: str) -> None:
    """What a per-user delete has to do: take the access, leave the record."""
    with SessionLocal() as s:
        s.execute(delete(UserSession).where(UserSession.user_id == user_id))
        s.execute(delete(SuperAdminGrant).where(SuperAdminGrant.user_id == user_id))
        s.execute(delete(SystemAdmin).where(SystemAdmin.user_id == user_id))
        s.execute(delete(UserModuleRole).where(UserModuleRole.user_id == user_id))
        s.execute(delete(User).where(User.id == user_id))
        s.commit()


def test_deleting_an_analyst_who_did_real_work_does_not_raise():
    """The defect, at its root: this used to raise `IntegrityError`.

    Mutation: put the `ForeignKey("users.id")` back on any one of these
    columns (or drop the FK-removal from migration 0031) and this fails with
    a FOREIGN KEY constraint violation — SQLite runs `PRAGMA foreign_keys=ON`
    in the app's own engine, so the test sees what the product sees.
    """
    user = _user("Dana Reyes")
    submission_id = seed_submission([], applicable_stage=StageName.REVIEW)

    with SessionLocal() as s:
        s.get(Submission, submission_id).analyst_user_id_fk = user.id
        s.add(
            JurisdictionalCheck(
                submission_id=submission_id,
                gate="human_subjects",
                result="yes",
                analyst_user_id=user.id,
                analyst_user_name="Dana Reyes",
            )
        )
        s.add(
            TriageClassification(
                submission_id=submission_id,
                proposed_review_type="convened_other",
                analyst_user_id=user.id,
                analyst_user_name="Dana Reyes",
            )
        )
        s.add(
            KBDocument(
                title="SOP 401",
                kind="sop",
                filename="sop401.pdf",
                original_path="kb/sop401.pdf",
                uploaded_by=user.id,
                uploaded_by_name="Dana Reyes",
            )
        )
        record_event(
            event_type="review.finding_dispositioned",
            submission_id=submission_id,
            user_id=user.email,
            user_id_fk=user.id,
            session=s,
        )
        s.commit()

    _delete_user(user.id)  # used to raise IntegrityError

    with SessionLocal() as s:
        assert s.get(User, user.id) is None
        assert s.get(Submission, submission_id).analyst_user_id_fk == user.id
        check = s.query(JurisdictionalCheck).one()
        assert (check.analyst_user_id, check.analyst_user_name) == (
            user.id,
            "Dana Reyes",
        )
        assert s.query(KBDocument).one().uploaded_by_name == "Dana Reyes"
        event = (
            s.query(AuditEvent)
            .filter_by(event_type="review.finding_dispositioned")
            .one()
        )
        assert (event.user_id_fk, event.user_name) == (user.id, "Dana Reyes")


def test_the_letter_still_names_the_analyst_after_the_account_is_gone():
    """End to end through the read path that matters most: a determination
    letter has to name the analyst who made the determination.

    Mutation: revert `letters/generator._analyst_name` to the `users` join —
    the letter then signs itself "IRB Analyst", which is a different (and
    false) statement about who made a human-subjects determination.
    """
    from letters.generator import _analyst_name

    user = _user("Dana Reyes")
    submission_id = seed_submission([], applicable_stage=StageName.DETERMINATION)
    with SessionLocal() as s:
        s.add(Determination(submission_id=submission_id, suggested_outcome="approved"))
        s.commit()
    with SessionLocal() as s:
        record_decision(
            s,
            submission_id,
            outcome="approved",
            rationale="No findings kept.",
            user_id=user.email,
            user_id_fk=user.id,
        )
        s.commit()

    _delete_user(user.id)

    with SessionLocal() as s:
        det = s.query(Determination).one()
        assert _analyst_name(s, det) == "Dana Reyes"


def test_a_determination_predating_user_accounts_still_renders():
    """The fallback chain's far end: no snapshot, no user row, no crash.

    Mutation: making `_analyst_name` return None (or raise) for an
    unattributed determination would break letter rendering for every row
    written before there were accounts.
    """
    from letters.generator import _analyst_name

    submission_id = seed_submission([], applicable_stage=StageName.DETERMINATION)
    with SessionLocal() as s:
        s.add(Determination(submission_id=submission_id, suggested_outcome="approved"))
        s.commit()
        det = s.query(Determination).one()
        assert _analyst_name(s, det) == "IRB Analyst"


def test_access_rows_still_refuse_to_outlive_their_user():
    """The other half of the bargain: `user_module_roles.user_id` KEPT its FK,
    so a delete that forgets to take someone's access away is refused rather
    than silently leaving a role row pointing at nobody.

    Mutation: dropping that FK in migration 0031 too — deleting a user would
    then leave live grants behind, which is how access outlives an account.
    """
    from sqlalchemy.exc import IntegrityError

    user = _user("Dana Reyes")
    with SessionLocal() as s:
        s.add(UserModuleRole(user_id=user.id, module="irb_review", role="admin"))
        s.commit()

    with pytest.raises(IntegrityError):
        with SessionLocal() as s:
            s.execute(delete(User).where(User.id == user.id))
            s.commit()
