"""Migrations 0028 → 0032 against a database that looks like a live install.

Every other migration test in this suite runs against an EMPTY schema, which
is the one shape no institution is in. Each of these four migrations is
defensible read alone; the escalation this file exists to catch lived in the
*composition* of two of them, and no test of either one on its own could see
it:

- 0028 maps every `users.role != 'user'` to `irb_review:admin`. That includes
  the retired `reviewer`, deliberately: retiring a role downward would remove
  access somebody had yesterday. Defensible.
- 0029 grants the install-wide tier. Its original implementation read
  `user_module_roles` and took everyone who administered every module
  present. Defensible in isolation.

Compose them on a single-module install — every install today — and every
former `reviewer` woke up holding settings, `oidc_issuer`, vendor access and
the install-scoped audit trail. `reviewer` was, on `main`, precisely the role
that granted knowledge-base and house-voice authority *without* admin.

So this seeds the pre-branch state a real institution has (a `reviewer` who
has actually reviewed things, an admin, an analyst, protocol work, and an
audit trail whose hash chain is genuinely valid), runs the whole sequence,
and asserts exactly who ends up in `system_admins`. Along the way it is also
the only place 0030's scope backfill and 0031's attribution backfill meet
real rows in the same database, and the only place `verify_chain` is asked
whether four schema migrations left the trail verifiable.
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from audit.chain import GENESIS_HASH, compute_row_hash, verify_chain

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The state of the world one revision before this branch. `role` is the
#: pre-branch source of truth about install-wide authority, and the only
#: statement about it that this branch did not write itself.
PEOPLE = [
    # id,        subject,     email,               display_name,   role
    ("u-dana", "idp:dana", "dana@uni.test", "Dana Reyes", "admin"),
    ("u-priya", "idp:priya", "priya@uni.test", "Priya Nair", "admin"),
    # The two the escalation was about. On `main` a reviewer taught the model
    # (`require_content_reviewer`) and administered nothing.
    ("u-sam", "idp:sam", "sam@uni.test", "Sam Okafor", "reviewer"),
    ("u-lee", "idp:lee", "lee@uni.test", None, "reviewer"),
    ("u-ana", "idp:ana", "ana@uni.test", "Ana Vidal", "user"),
]

#: Real work, so 0030 has both scopes to sort and 0031 has actors to name.
#: `study.*` / `review.*` / `determination.*` are IRB Review's; `auth.*` and
#: `settings.*` are the install's.
EVENTS = [
    ("e-1", "2026-01-02 09:00:00", "dana@uni.test", "u-dana", None, "study.created"),
    ("e-2", "2026-01-02 09:05:00", "sam@uni.test", "u-sam", "sub-1", "review.check_ran"),
    (
        "e-3",
        "2026-01-02 09:06:00",
        "sam@uni.test",
        "u-sam",
        "sub-1",
        "review.finding_dispositioned",
    ),
    (
        "e-4",
        "2026-01-02 09:20:00",
        "dana@uni.test",
        "u-dana",
        "sub-1",
        "determination.outcome_chosen",
    ),
    ("e-5", "2026-01-02 09:30:00", "priya@uni.test", "u-priya", None, "auth.login"),
    ("e-6", "2026-01-02 09:31:00", "priya@uni.test", "u-priya", None, "settings.updated"),
]


def _alembic(db: Path, target: str) -> None:
    """Run alembic through the interpreter running the suite (CI installs into
    the system environment; a hardcoded .venv/bin/alembic assumes a checkout)."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", target],
        cwd=REPO_ROOT,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{db}", "PYTHONPATH": "src"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def _seed_people_and_work(con: sqlite3.Connection) -> None:
    con.executemany(
        "INSERT INTO users (id, subject_id, email, display_name, institution, "
        "role, created_at) VALUES (?, ?, ?, ?, 'TU', ?, '2026-01-01 09:00:00')",
        PEOPLE,
    )
    con.executescript(
        """
        INSERT INTO studies (id, title, pi_name, status, created_at, updated_at)
        VALUES ('st-1', 'A study', 'PI', 'active', '2026-01-01 09:00:00',
                '2026-01-01 09:00:00');
        INSERT INTO submissions (id, study_id, kind, status, created_at,
                                 analyst_user_id_fk)
        VALUES ('sub-1', 'st-1', 'initial', 'deidentified',
                '2026-01-01 09:00:00', 'u-dana');
        INSERT INTO review_checks (id, submission_id, check_id, outcome,
                                   created_at)
        VALUES ('rc-1', 'sub-1', 'risks_minimized', 'fail_major',
                '2026-01-02 09:05:00');
        INSERT INTO findings (id, submission_id, check_id, review_check_id,
                              severity, status, finding_text, created_at,
                              analyst_user_id)
        VALUES ('f-1', 'sub-1', 'risks_minimized', 'rc-1', 'major',
                'accepted', 'text', '2026-01-02 09:06:00', 'u-sam'),
               ('f-2', 'sub-1', 'risks_minimized', 'rc-1', 'minor',
                'accepted', 'text', '2026-01-02 09:07:00', 'u-lee');
        INSERT INTO determinations (id, submission_id, outcome, decided_by,
                                    created_at)
        VALUES ('d-1', 'sub-1', 'approved', 'u-dana', '2026-01-02 09:20:00');
        -- The reviewer's actual job on `main`: teaching the model.
        INSERT INTO kb_documents (id, title, kind, filename, original_path,
                                  parse_status, deid_status, active,
                                  uploaded_by, created_at)
        VALUES ('kb-1', 'HRPP policy', 'policy', 'p.pdf', '/tmp/p.pdf',
                'parsed', 'deidentified', 1, 'u-sam', '2026-01-01 10:00:00');
        """
    )


def _seed_a_valid_chain(con: sqlite3.Connection) -> str:
    """Write `EVENTS` with real hashes, and point the head at the last one.

    A chain of invented digests would make `verify_chain` fail for a reason
    that has nothing to do with the migrations, which is the one answer this
    file must not be able to give.
    """
    prev = GENESIS_HASH
    for seq, (eid, stamp, user_id, fk, submission, event_type) in enumerate(
        EVENTS, start=1
    ):
        payload = {"seq": seq}
        row_hash = compute_row_hash(
            prev_hash=prev,
            event_id=eid,
            timestamp=datetime.fromisoformat(stamp),
            user_id=user_id,
            user_id_fk=fk,
            submission_id=submission,
            event_type=event_type,
            payload=payload,
        )
        con.execute(
            "INSERT INTO audit_events (id, timestamp, user_id, user_id_fk, "
            "submission_id, event_type, payload, seq, prev_hash, row_hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                eid,
                stamp,
                user_id,
                fk,
                submission,
                event_type,
                json.dumps(payload),
                seq,
                prev,
                row_hash,
            ),
        )
        prev = row_hash
    con.execute(
        "UPDATE audit_chain_head SET head_hash = ?, seq = ? WHERE id = 1",
        (prev, len(EVENTS)),
    )
    return prev


@pytest.fixture
def upgraded(tmp_path) -> Path:
    """A populated pre-branch install, migrated through 0032."""
    db = tmp_path / "populated.db"
    _alembic(db, "0027_clarification_letters")

    con = sqlite3.connect(db)
    _seed_people_and_work(con)
    _seed_a_valid_chain(con)
    con.commit()
    con.close()

    _alembic(db, "0032_module_entitlements")
    return db


def _rows(db: Path, sql: str) -> list[tuple]:
    con = sqlite3.connect(db)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_only_the_pre_branch_admins_administer_the_upgraded_install(upgraded):
    """THE assertion. Exactly who holds the install-wide tier afterwards.

    Mutation: restore 0029's original `_backfill_user_ids` — read
    `user_module_roles`, take everyone who is admin of every module present.
    On this single-module install that is all four of Dana, Priya, Sam and
    Lee, because 0028 wrote `irb_review:admin` for every `role != 'user'` row
    one revision earlier. Both reviewers appear and the test fails.

    Second mutation: drop `reviewer` from 0028's promotion (map it to
    `analyst`). This test still passes — correctly — and
    `tests/auth/test_module_role_api.py`'s access tests are what would fail.
    The two migrations are allowed to disagree about module access; they are
    not allowed to compose into install-wide authority.
    """
    holders = {uid for (uid,) in _rows(upgraded, "SELECT user_id FROM system_admins")}
    assert holders == {"u-dana", "u-priya"}


def test_the_reviewers_keep_the_module_access_that_0028_promised_them(upgraded):
    """The other half of the same decision, so the fix above cannot be
    "mapped reviewers to analyst and called it done".

    Sam and Lee still administer IRB Review — which is what keeps the
    knowledge base and the house voice reachable for them — and administer
    nothing install-wide. That separation IS the system-admin tier.

    Mutation: change 0028's `"analyst" if role == "user" else "admin"` to map
    `reviewer` downward. Sam and Lee lose the KB on upgrade day.
    """
    roles = {
        uid: role
        for uid, role in _rows(
            upgraded, "SELECT user_id, role FROM user_module_roles "
            "WHERE module = 'irb_review'"
        )
    }
    assert roles == {
        "u-dana": "admin",
        "u-priya": "admin",
        "u-sam": "admin",
        "u-lee": "admin",
        "u-ana": "analyst",
    }


def test_the_scope_backfill_sorted_a_real_trail(upgraded):
    """0030 against rows that are not all one scope.

    Mutation: delete the `backfill_scopes(op.get_bind())` call from 0030's
    `upgrade()`. Every row says `install`, and every module admin opens a
    blank audit trail that looks like a quiet month.

    Reverse mutation: add `auth` or `settings` to `_IRB_REVIEW_PREFIXES`.
    Priya's login and her settings change become readable by any IRB Review
    admin, which is the direction that leaks.
    """
    scopes = dict(_rows(upgraded, "SELECT id, scope FROM audit_events"))
    assert scopes == {
        "e-1": "irb_review",
        "e-2": "irb_review",
        "e-3": "irb_review",
        "e-4": "irb_review",
        "e-5": "install",
        "e-6": "install",
    }


def test_the_attribution_backfill_named_the_actors_it_could(upgraded):
    """0031 against real rows, including the reviewer's KB upload — the work
    that outlives the account it was done from.

    Mutation: delete 0031's backfill UPDATE loop. Every historical finding,
    determination and KB document loses its actor's name, and nobody notices
    until somebody is deleted.
    """
    findings = dict(_rows(upgraded, "SELECT id, analyst_user_name FROM findings"))
    assert findings["f-1"] == "Sam Okafor"
    # No display name: the migration falls back exactly as the product does.
    assert findings["f-2"] == "lee@uni.test"
    assert _rows(upgraded, "SELECT uploaded_by_name FROM kb_documents") == [
        ("Sam Okafor",)
    ]
    assert _rows(upgraded, "SELECT decided_by_name FROM determinations") == [
        ("Dana Reyes",)
    ]


def test_the_audit_trail_still_verifies_after_all_four_migrations(upgraded):
    """The chain is the thing four schema migrations could silently break, and
    a broken chain is indistinguishable from tampering.

    `audit_events` is the one table 0031 excludes from its backfill, for
    exactly this reason: `compute_row_hash` folds `user_name` into the
    material whenever it is truthy, so writing a name onto an already-hashed
    row changes what its stored digest covered.

    Mutation: remove `audit_events` from 0031's `_BACKFILL_EXCLUDED`. Four of
    the six rows get a name, `verify_chain` diverges at `e-1`, and every
    export from then on carries a manifest witnessing a broken chain.

    Second mutation: fold `scope` into `compute_row_hash`'s material. 0030
    adds that column to rows already hashed without it, and the same break
    appears.
    """
    engine = create_engine(f"sqlite:///{upgraded}")
    try:
        with Session(engine) as session:
            report = verify_chain(session)
    finally:
        engine.dispose()

    assert report.ok, f"chain broke at {report.first_divergent_id}"
    assert report.rows_checked == len(EVENTS)
    assert report.seq == len(EVENTS)
    assert _rows(upgraded, "SELECT user_name FROM audit_events WHERE id = 'e-1'") == [
        (None,)
    ]


def test_the_upgrade_switches_nothing_on(upgraded):
    """0032 seeds no entitlement, on a populated install as on an empty one.

    Absence means off and the row IS the commercial control, so an upgrade
    that wrote one would make "enabled" mean "nobody turned it off yet". The
    consequence is real and accepted: first-run wiring enables IRB Review
    through the activation layer, not through a migration.

    Mutation: add a seed INSERT to 0032's `upgrade()`. This fails, and the
    product acquires a licence it was never sold.
    """
    assert _rows(upgraded, "SELECT module FROM module_entitlements") == []
