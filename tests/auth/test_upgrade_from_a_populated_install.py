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

**It runs on whichever database the suite is pointed at.** Until 2026-09-05
this file hardcoded `sqlite3.connect` and a `sqlite:///` URL, so `make
test-pg` ran it on SQLite — inside a Postgres job, reporting a Postgres pass
it had not performed. 0031 is the only dialect-branching migration on this
branch, and its Postgres arm (`_pg_fk_name`, seventeen non-batch
`add_column`s, fourteen `drop_constraint`s) had therefore never met a row.
That arm is exactly the one whose failure mode is *silent*: a skipped
constraint drop leaves `alembic current` saying 0031 while a user still
cannot be deleted.

So the seeding is dialect-neutral (typed `sa.Table` inserts, not raw SQL with
SQLite's string-to-timestamp permissiveness) and the install is built at
`_target_url`: a temp file under SQLite, a schema of its own inside
`TEST_DATABASE_URL` under Postgres. A schema rather than `public` because
`conftest.py`'s session fixture owns `public` and truncates it between tests;
`_pg_fk_name` asks `current_schema()`, which is what makes that separation
work at all.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session

from audit.chain import GENESIS_HASH, compute_row_hash, verify_chain

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The Postgres schema this file builds its install in, when it has a Postgres
#: to build it in. Not `public`: `conftest.py`'s session fixture migrates and
#: truncates that one, and a file that migrates 0001 -> 0027 underneath it
#: would leave every other test in the session on a schema two revisions old.
UPGRADE_SCHEMA = "populated_upgrade"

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

#: The seed, as typed columns rather than as SQL text.
#:
#: The previous raw-SQL seeding relied on SQLite storing `'2026-01-01 09:00:00'`
#: in a DATETIME column and `1` in a BOOLEAN one without complaint. Postgres
#: rejects both, and would have rejected them as a *seeding* error — the one
#: failure this file must never be able to report, because it looks exactly
#: like the migration break it exists to catch. Declaring the types lets
#: SQLAlchemy render each value the way the dialect in front of it wants.
_META = sa.MetaData()


def _table(name: str, **columns: sa.types.TypeEngine) -> sa.Table:
    return sa.Table(name, _META, *(sa.Column(c, t) for c, t in columns.items()))


USERS = _table(
    "users",
    id=sa.String,
    subject_id=sa.String,
    email=sa.String,
    display_name=sa.String,
    institution=sa.String,
    role=sa.String,
    created_at=sa.DateTime,
)
STUDIES = _table(
    "studies",
    id=sa.String,
    title=sa.String,
    pi_name=sa.String,
    status=sa.String,
    created_at=sa.DateTime,
    updated_at=sa.DateTime,
)
SUBMISSIONS = _table(
    "submissions",
    id=sa.String,
    study_id=sa.String,
    kind=sa.String,
    status=sa.String,
    created_at=sa.DateTime,
    analyst_user_id_fk=sa.String,
)
REVIEW_CHECKS = _table(
    "review_checks",
    id=sa.String,
    submission_id=sa.String,
    check_id=sa.String,
    outcome=sa.String,
    created_at=sa.DateTime,
)
FINDINGS = _table(
    "findings",
    id=sa.String,
    submission_id=sa.String,
    check_id=sa.String,
    review_check_id=sa.String,
    severity=sa.String,
    status=sa.String,
    finding_text=sa.Text,
    created_at=sa.DateTime,
    analyst_user_id=sa.String,
)
DETERMINATIONS = _table(
    "determinations",
    id=sa.String,
    submission_id=sa.String,
    outcome=sa.String,
    decided_by=sa.String,
    created_at=sa.DateTime,
)
KB_DOCUMENTS = _table(
    "kb_documents",
    id=sa.String,
    title=sa.String,
    kind=sa.String,
    filename=sa.String,
    original_path=sa.Text,
    parse_status=sa.String,
    deid_status=sa.String,
    active=sa.Boolean,
    uploaded_by=sa.String,
    created_at=sa.DateTime,
)
AUDIT_EVENTS = _table(
    "audit_events",
    id=sa.String,
    timestamp=sa.DateTime,
    user_id=sa.String,
    user_id_fk=sa.String,
    submission_id=sa.String,
    event_type=sa.String,
    payload=sa.JSON,
    seq=sa.Integer,
    prev_hash=sa.String,
    row_hash=sa.String,
)


def _stamp(text: str) -> datetime:
    return datetime.fromisoformat(text)


def _postgres_base_url() -> str | None:
    """The suite's Postgres URL, or None when the suite is on SQLite.

    Read from the environment rather than imported from `conftest.py` for one
    reason: `_alembic` below hands the URL to a subprocess, so it has to be a
    string this file composed, not a fixture value.
    """
    return os.environ.get("TEST_DATABASE_URL", "").strip() or None


def _target_url(tmp_dir: Path) -> str:
    """Where to build the populated install: a temp file, or a schema of ours.

    `options=-csearch_path=...` puts every statement alembic and the seeding
    issue inside `UPGRADE_SCHEMA` without a single `SET search_path` anywhere
    in the migrations — which matters because 0031's `_pg_fk_name` resolves
    constraint names against `current_schema()`, and that is precisely the
    query this parameterisation exists to execute for the first time.
    """
    base = _postgres_base_url()
    if base is None:
        return f"sqlite:///{tmp_dir / 'populated.db'}"
    joiner = "&" if "?" in base else "?"
    # `=` percent-escaped, which is how it is supposed to be written inside a
    # query value. This used to be spelled with a raw `=` because
    # `alembic/env.py` fed the URL to `config.set_main_option` — configparser,
    # which interpolates `%` — so `%3D` died with "invalid interpolation
    # syntax" before a single migration ran. `env.py::database_url` no longer
    # touches the ini, and `tests/alembic/test_percent_in_database_url.py`
    # holds that fixed; writing the escape properly here means this file runs
    # over it too rather than routing around it.
    return f"{base}{joiner}options=-csearch_path%3D{UPGRADE_SCHEMA}"


def _prepare_schema() -> None:
    """Postgres only: an empty schema, dropped first so a half-migrated leftover
    from an interrupted run cannot pass for a clean install."""
    base = _postgres_base_url()
    if base is None:
        return
    engine = create_engine(base)
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f"DROP SCHEMA IF EXISTS {UPGRADE_SCHEMA} CASCADE"))
            conn.execute(sa.text(f"CREATE SCHEMA {UPGRADE_SCHEMA}"))
    finally:
        engine.dispose()


def _alembic(url: str, target: str) -> None:
    """Run alembic through the interpreter running the suite (CI installs into
    the system environment; a hardcoded .venv/bin/alembic assumes a checkout)."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", target],
        cwd=REPO_ROOT,
        env={**os.environ, "DATABASE_URL": url, "PYTHONPATH": "src"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def _seed_people_and_work(conn: sa.Connection) -> None:
    conn.execute(
        USERS.insert(),
        [
            {
                "id": uid,
                "subject_id": subject,
                "email": email,
                "display_name": display_name,
                "institution": "TU",
                "role": role,
                "created_at": _stamp("2026-01-01 09:00:00"),
            }
            for uid, subject, email, display_name, role in PEOPLE
        ],
    )
    conn.execute(
        STUDIES.insert(),
        {
            "id": "st-1",
            "title": "A study",
            "pi_name": "PI",
            "status": "active",
            "created_at": _stamp("2026-01-01 09:00:00"),
            "updated_at": _stamp("2026-01-01 09:00:00"),
        },
    )
    conn.execute(
        SUBMISSIONS.insert(),
        {
            "id": "sub-1",
            "study_id": "st-1",
            "kind": "initial",
            "status": "deidentified",
            "created_at": _stamp("2026-01-01 09:00:00"),
            "analyst_user_id_fk": "u-dana",
        },
    )
    conn.execute(
        REVIEW_CHECKS.insert(),
        {
            "id": "rc-1",
            "submission_id": "sub-1",
            "check_id": "risks_minimized",
            "outcome": "fail_major",
            "created_at": _stamp("2026-01-02 09:05:00"),
        },
    )
    conn.execute(
        FINDINGS.insert(),
        [
            {
                "id": "f-1",
                "submission_id": "sub-1",
                "check_id": "risks_minimized",
                "review_check_id": "rc-1",
                "severity": "major",
                "status": "accepted",
                "finding_text": "text",
                "created_at": _stamp("2026-01-02 09:06:00"),
                "analyst_user_id": "u-sam",
            },
            {
                "id": "f-2",
                "submission_id": "sub-1",
                "check_id": "risks_minimized",
                "review_check_id": "rc-1",
                "severity": "minor",
                "status": "accepted",
                "finding_text": "text",
                "created_at": _stamp("2026-01-02 09:07:00"),
                "analyst_user_id": "u-lee",
            },
        ],
    )
    conn.execute(
        DETERMINATIONS.insert(),
        {
            "id": "d-1",
            "submission_id": "sub-1",
            "outcome": "approved",
            "decided_by": "u-dana",
            "created_at": _stamp("2026-01-02 09:20:00"),
        },
    )
    # The reviewer's actual job on `main`: teaching the model.
    conn.execute(
        KB_DOCUMENTS.insert(),
        {
            "id": "kb-1",
            "title": "HRPP policy",
            "kind": "policy",
            "filename": "p.pdf",
            "original_path": "/tmp/p.pdf",
            "parse_status": "parsed",
            "deid_status": "deidentified",
            "active": True,
            "uploaded_by": "u-sam",
            "created_at": _stamp("2026-01-01 10:00:00"),
        },
    )


def _seed_a_valid_chain(conn: sa.Connection) -> str:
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
            timestamp=_stamp(stamp),
            user_id=user_id,
            user_id_fk=fk,
            submission_id=submission,
            event_type=event_type,
            payload=payload,
        )
        conn.execute(
            AUDIT_EVENTS.insert(),
            {
                "id": eid,
                "timestamp": _stamp(stamp),
                "user_id": user_id,
                "user_id_fk": fk,
                "submission_id": submission,
                "event_type": event_type,
                "payload": payload,
                "seq": seq,
                "prev_hash": prev,
                "row_hash": row_hash,
            },
        )
        prev = row_hash
    conn.execute(
        sa.text("UPDATE audit_chain_head SET head_hash = :h, seq = :s WHERE id = 1"),
        {"h": prev, "s": len(EVENTS)},
    )
    return prev


@pytest.fixture(scope="module")
def upgraded(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Engine]:
    """A populated pre-branch install, migrated through 0032.

    Module-scoped, and safe to be: every test below only reads. Function scope
    cost nothing on a SQLite file and costs six full 0001->0032 runs against a
    Postgres server, which is the difference between a job people run and one
    they switch off.
    """
    _prepare_schema()
    url = _target_url(tmp_path_factory.mktemp("populated"))
    _alembic(url, "0027_clarification_letters")

    engine = create_engine(url)
    # SQLite does not enforce foreign keys unless asked, and `db/session.py`
    # asks on every product connection. Without this, the delete test below
    # would pass on SQLite whether or not 0031 dropped anything, and the whole
    # point of that test is the constraint.
    if engine.dialect.name == "sqlite":
        sa.event.listen(
            engine,
            "connect",
            lambda dbapi_conn, _rec: dbapi_conn.execute("PRAGMA foreign_keys=ON"),
        )
    try:
        with engine.begin() as conn:
            _seed_people_and_work(conn)
            _seed_a_valid_chain(conn)
        # Disposed before the migration so no pooled connection is holding a
        # lock on a table alembic is about to rewrite.
        engine.dispose()
        _alembic(url, "0032_module_entitlements")
        yield engine
    finally:
        engine.dispose()


def _rows(engine: Engine, sql: str) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(sa.text(sql))]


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
    with Session(upgraded) as session:
        report = verify_chain(session)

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


#: The rows that ARE live access and must go with the account, in FK order —
#: the same four `desktop/main.py::_reset_admin` deletes, and the four foreign
#: keys to `users.id` that migration 0031 deliberately leaves standing.
_ACCESS_TABLES = [
    "user_sessions",
    "super_admin_grants",
    "system_admins",
    "user_module_roles",
]


def test_a_person_can_be_deleted_and_their_work_still_names_them(upgraded):
    """0031's whole purpose, asked of a populated install: `_reset_admin`.

    Before 0031, fourteen foreign keys made this `IntegrityError` on any
    install where the person had done anything — which is every install where
    a forgotten password matters. The four gates below check the two halves
    separately: the delete succeeds, and Lee's finding survives it still
    saying who wrote it, from the snapshot rather than from a join.

    **This is the assertion that gives the Postgres run something the SQLite
    run cannot give.** 0031 branches on dialect, and its non-SQLite arm drops
    fourteen constraints by name via `_pg_fk_name`. Every other test in this
    file passes whether or not those drops happened; this one is what turns a
    skipped drop into a failure.

    Rolled back rather than committed, so the module-scoped fixture stays the
    read-only artefact every other test here treats it as.

    Mutation (Postgres): in 0031's `else` arm, `continue` instead of calling
    `op.drop_constraint`. The migration still reports success, `alembic
    current` still says 0031, and this is the only thing that fails.

    Mutation (SQLite): drop the `batch.drop_constraint` loop. Same failure,
    because the fixture's engine turns `PRAGMA foreign_keys` on the way the
    product does.
    """
    with upgraded.connect() as conn:
        trans = conn.begin()
        try:
            for table in _ACCESS_TABLES:
                conn.execute(
                    sa.text(f"DELETE FROM {table} WHERE user_id = 'u-lee'")
                )
            conn.execute(sa.text("DELETE FROM users WHERE id = 'u-lee'"))

            survived = conn.execute(
                sa.text(
                    "SELECT analyst_user_id, analyst_user_name FROM findings "
                    "WHERE id = 'f-2'"
                )
            ).one()
            assert survived == ("u-lee", "lee@uni.test")
            assert conn.execute(
                sa.text("SELECT count(*) FROM users WHERE id = 'u-lee'")
            ).scalar() == 0
        finally:
            trans.rollback()
