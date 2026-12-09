"""An install that was doing IRB review before the module system keeps it.

Migration 0032 made entitlement explicit and **absence of a row means OFF**.
Right for a fresh install; wrong for one that already existed, because every
path that switches IRB Review on fires when a user is *created* or bootstrap-
promoted, and an install with an administrator already passes none of them.

Found on a real machine 2026-09-13: a database at migration 0027 with one user
and three studies upgraded cleanly and came up with `registry.active() == []`.
`/api/studies` no longer existed, so requests fell through to the SPA static
mount — which serves GET and refuses everything else. A **405 Method Not
Allowed** on creating a study, and a study list quietly handed HTML.
"""

from __future__ import annotations

from sqlalchemy import text

from db.session import SessionLocal
from modules.entitlement import is_enabled
from modules.registry import Module


def _backfill_sql() -> str:
    """The migration's own statement, loaded from the file it lives in.

    By path rather than by import: `alembic/versions/` is not a package, and a
    paraphrase of the SQL here would be a test of the paraphrase.
    """
    import importlib.util
    from pathlib import Path

    path = (
        Path(__file__).resolve().parents[2]
        / "alembic"
        / "versions"
        / "0036_entitle_existing_installs.py"
    )
    spec = importlib.util.spec_from_file_location("_m0036", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.BACKFILL_SQL



def _run_backfill() -> None:
    with SessionLocal() as session:
        session.execute(text(_backfill_sql()))
        session.commit()


def _clear_entitlements() -> None:
    with SessionLocal() as session:
        session.execute(text("DELETE FROM module_entitlements"))
        session.commit()


def _add_study() -> None:
    with SessionLocal() as session:
        session.execute(
            text(
                "INSERT INTO studies (id, title, pi_name, status, created_at,"
                " updated_at) VALUES ('s1','t','pi','active',CURRENT_TIMESTAMP,"
                " CURRENT_TIMESTAMP)"
            )
        )
        session.commit()


def test_an_install_holding_studies_keeps_its_module() -> None:
    """The reported failure, as a test."""
    _clear_entitlements()
    _add_study()
    assert not is_enabled(Module.IRB_REVIEW)

    _run_backfill()

    assert is_enabled(Module.IRB_REVIEW), (
        "an install holding IRB Review data must come back with it mounted"
    )


def test_a_genuinely_new_install_is_left_alone() -> None:
    """No users, no studies: first run has not happened and it is first run's
    job to decide. Switching a module on here would make 'absence means OFF'
    a lie on exactly the installs the rule exists for."""
    _clear_entitlements()
    _run_backfill()
    assert not is_enabled(Module.IRB_REVIEW)


def test_a_deliberate_decision_is_never_overwritten() -> None:
    """An administrator who switched IRB Review OFF must find it off after an
    upgrade. The backfill fills an absence; it does not have an opinion."""
    _clear_entitlements()
    _add_study()
    with SessionLocal() as session:
        session.execute(
            text(
                "INSERT INTO module_entitlements (module, enabled, updated_at)"
                " VALUES ('irb_review', FALSE, CURRENT_TIMESTAMP)"
            )
        )
        session.commit()

    _run_backfill()

    assert not is_enabled(Module.IRB_REVIEW)


def test_a_module_nobody_bought_stays_off() -> None:
    """Consent ships in the same release. Shipping code has never been what
    decides whether a module runs, and an upgrade must not change that."""
    _clear_entitlements()
    _add_study()
    _run_backfill()
    assert not is_enabled(Module.CONSENT)


def test_running_it_twice_changes_nothing() -> None:
    _clear_entitlements()
    _add_study()
    _run_backfill()
    _run_backfill()
    with SessionLocal() as session:
        count = session.execute(
            text("SELECT COUNT(*) FROM module_entitlements WHERE module='irb_review'")
        ).scalar()
    assert count == 1
