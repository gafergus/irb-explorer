# Postgres: from "ready" to proven

**Status as of 2026-08-04: both backends are supported and both are tested on
every push.**

SQLite ships inside the signed desktop app. Postgres backs the Docker
deployment. Until 2026-08-04 only SQLite was ever executed — the Postgres code
paths were written, reviewed, and marked `OPEN-PG: has NEVER EXECUTED`.

Running the suite against Postgres for the first time found **four real
defects**, three of which would have hit users. None of them were exotic. All
four were invisible on SQLite for the same underlying reason: *SQLite is
permissive where Postgres is strict, and permissiveness looks like passing
tests.*

---

## Running it

```bash
make test            # SQLite  (default; what `make test` always did)
make test-pg-docker  # Postgres: starts a container, runs the suite, tears down
make test-both       # both, assuming Postgres is already up

# or against an existing server
TEST_DATABASE_URL=postgresql+psycopg://user:pw@host:5432/db PYTHONPATH=src pytest
```

CI runs both as separate required jobs (`.github/workflows/tests.yml`).

**A green SQLite run is not evidence the product works.** That is the whole
lesson below.

### How isolation differs

| | SQLite | Postgres |
|---|---|---|
| Per test | a fresh file, migrations applied | `TRUNCATE ... RESTART IDENTITY CASCADE` |
| Migrations | every test | once per session |
| Why | a fresh file costs nothing | 22 migrations × 1200 tests is not a trade anyone would make |

Truncation removes the `audit_chain_head` singleton that migration 0018 seeds,
so the fixture restores it. Without that, every test would take `lock_head`'s
"database predates migration 0018" branch — code no real deployment runs.

---

## What running on Postgres found

### 1. SQLite never enforced foreign keys at all

`src/db/session.py` set `journal_mode=WAL` and `busy_timeout` but never
`PRAGMA foreign_keys=ON`, and **SQLite defaults foreign-key enforcement off**.

So the shipping desktop build silently accepted orphan rows for the product's
entire life. Every `ForeignKey` in `models.py` was documentation, not a
constraint. Postgres enforces them, so the same writes failed instantly.

Fixed by turning enforcement on for SQLite, which makes the two backends agree.
That immediately surfaced #2.

### 2. The jurisdictional runner's error path 500s on Postgres

`run_gates` catches "submission not found" and then records a
`juris.run_failed` audit event **referencing the submission it just reported as
missing**. `audit_events.submission_id` is a real foreign key.

On SQLite (FKs off) this worked. With FKs on, the *error handler itself* raises
an `IntegrityError` that masks the original error. `review.runner` already
handled this correctly with an `_audit_sid` guard; the jurisdictional runner
did not.

### 3. `review_checks.outcome` could not hold its own vocabulary — 63 failures

The column is `String(16)`. It carries two vocabularies (the DUAL VOCABULARY
note on the model), and the longest value is `missing_conditional` — **19
characters**.

SQLite does not enforce `VARCHAR` lengths; it stores whatever you give it.
Postgres raises `StringDataRightTruncation`. Which means:

> **Every review of a submission missing a conditional document would have
> failed outright on a Postgres deployment.** That is the common case, not an
> edge case.

Fixed by migration `0022_widen_review_outcome` (widened to 32, for headroom).
Every other enum-backed column was audited against the enum actually written to
it at the same time; all correctly sized.

### 4. An over-range pagination cursor returns a 500

`audit_events.seq` is `sa.Integer()` — int64 on SQLite, **INT4 on Postgres**.
The route bounded the cursor at 18 digits, reasoning that this sits comfortably
inside int64. On Postgres, `?cursor=999999999999999999` raises
`NumericValueOutOfRange` — a 500 reachable from a pasted or hand-edited URL.

The defence already existed; the bound was simply calibrated to the wrong
backend. This is the *second* time that bound moved for exactly this reason
(the first was a 21-digit cursor overflowing int64 on SQLite). It is now
bounded to the column's real domain, 2147483647, at both the route pattern and
in `parse_cursor`.

Behaviour change: an over-range cursor is now `422` on both backends, where it
was `200` on SQLite and `500` on Postgres.

---

## What did NOT break

Worth recording, because it was the thing most expected to:

**`lock_head`'s `SELECT ... FOR UPDATE` branch works.** It carried the
`OPEN-PG: has NEVER EXECUTED` marker and was the reason this exercise had a
stated minimum bar ("a Postgres service in CI running `tests/audit/` plus the
concurrency test"). That bar is now met:
`test_concurrent_writers_do_not_fork_the_chain` runs 20 concurrent writers
against Postgres and the chain does not fork.

The one remaining unsynchronised path is the `head is None` fallback in
`lock_head`, deliberately left alone: it is unreachable on any migrated
database, and an `ON CONFLICT` upsert there would hide a broken migration state
rather than fix anything.

## The migration test that used to lie

`tests/auth/test_upgrade_from_a_populated_install.py` builds a *populated*
pre-branch install and migrates 0027 -> 0032 over it. Until 2026-09-05 it
hardcoded `sqlite3.connect` and a `sqlite:///` URL, so `make test-pg` ran it on
SQLite — a green Postgres job reporting a pass it had not performed.

It now builds its install wherever the suite points: a temp file on SQLite, a
schema of its own (`populated_upgrade`) inside `TEST_DATABASE_URL` on Postgres.
A separate schema because the session fixture owns and truncates `public`;
migration 0031's `_pg_fk_name` resolves against `current_schema()`, which is
what makes that work without touching the migrations.

Two things it can now prove that nothing could before:

- Migration **0031's non-SQLite arm against real rows** — seventeen
  `add_column`s and fourteen `drop_constraint`s resolved by `_pg_fk_name`.
  Verified by mutation: making that arm `continue` instead of dropping leaves
  the migration reporting success, `alembic current` saying 0031, and only
  `test_a_person_can_be_deleted_and_their_work_still_names_them` failing.
- **`%` in a database URL breaks `alembic/env.py`.** `env.py` hands the URL to
  `config.set_main_option`, which is configparser, which interpolates: a
  percent-escaped query value (or a password containing `%`) dies with "invalid
  interpolation syntax" before a migration runs. Worked around in the test by
  leaving `options=-csearch_path=...` unescaped; NOT fixed in `env.py`.

---

## The generalisable lesson

Every one of these four bugs is the same shape: **a constraint the schema
declares, that one backend enforces and the other ignores.**

- foreign keys — declared, ignored by SQLite
- `VARCHAR(n)` — declared, ignored by SQLite
- `INTEGER` width — declared, wider on SQLite

If you add a column, an enum value, or a constraint, `make test` passing means
it works on the *permissive* backend. Run `make test-pg-docker` before assuming
it works at all.
