"""Install code, run migrations, THEN flip the switch.

The flip is the commit point. A migration that fails leaves the module inactive
rather than the app broken — which is the whole answer to "two chains can leave
a database half-migrated": the half-migrated state is never a state the
application runs in.

**The subject is the real bundled Consent module**, not a fixture descriptor.
`fake_installed_module` (which the plan named here) writes a pack under
`installed_root()` with no migrations directory at all, and bundled beats
installed anyway — so every one of these tests would have run against a
descriptor that owns no schema, and `test_activation_migrates_before_it_enables`
would have asserted a table into existence that nothing created. The only
double left is `failing_installed_module`, because a chain that raises has to be
put in front of `activate` somehow and the shipped one does not.
"""

from __future__ import annotations

import pytest
import sqlalchemy as sa

from auth.roles import Module
from modules.activation import PERMANENT_MODULE, activate, deactivate, uninstall
from modules.entitlement import current_version, is_enabled
from modules.migrate import module_version
from modules.registry import discover


def _event_types() -> list[str]:
    from db.models import AuditEvent
    from db.session import SessionLocal

    with SessionLocal() as session:
        return [e.event_type for e in session.query(AuditEvent).all()]


def test_activation_migrates_before_it_enables(seeded_admin, db_engine) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert is_enabled(Module.CONSENT) is True


def test_activating_a_module_with_no_code_is_refused(seeded_admin) -> None:
    """`ValueError`, not a silent enable of something that cannot serve.

    Patched rather than contrived: both module ids ship bundled, so "no code"
    is a state this release cannot otherwise reach.
    """
    with pytest.raises(ValueError, match="no code is installed"):
        _activate_with_nothing_discovered(seeded_admin)
    assert is_enabled(Module.CONSENT) is False


def _activate_with_nothing_discovered(actor: str) -> None:
    import modules.activation as activation

    original = activation.discover
    activation.discover = dict  # type: ignore[assignment]
    try:
        activate(Module.CONSENT, actor_id=actor, version="0.1.0")
    finally:
        activation.discover = original  # type: ignore[assignment]


def test_a_failing_migration_leaves_the_module_off(
    failing_installed_module, seeded_admin
) -> None:
    """And the app still serving. This is the case that justifies the ordering
    and the one that would otherwise be found at a customer site."""
    with pytest.raises(RuntimeError, match="cannot apply"):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert is_enabled(Module.CONSENT) is False


def test_a_failing_migration_records_no_version_either(
    failing_installed_module, seeded_admin, db_engine
) -> None:
    """The other half of "off": `set_enabled` never ran, so there is no
    entitlement row claiming a version was installed.

    Without this, `activate` could have flipped the version and not the boolean
    and the test above would still pass.

    **How much of the chain survives is a dialect difference, and both answers
    are correct.** Postgres has transactional DDL, so alembic's single
    transaction takes the whole chain back out: no `consent_documents`, no
    stamp, an install that never started. SQLite does not roll DDL back, so
    `c001`'s table and `c001`'s stamp both survive; the chain stopped one
    revision in and says so.

    What must hold on both — and what `test_a_fixed_pack_resumes_the_chain`
    then exercises — is that **the version table and the schema agree**. A
    stamp without its table, or a table without its stamp, is the state a
    fixed pack cannot resume from: the retry either dies on "table already
    exists" or silently skips a revision that never ran. This asserts the
    agreement rather than either dialect's accident, and asserts in both cases
    that the revision which RAISED was never recorded.
    """
    with pytest.raises(RuntimeError):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert current_version(Module.CONSENT) is None

    stamped = module_version(Module.CONSENT)
    table_present = "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert stamped != "c002", "the revision that raised must never be recorded"
    assert stamped in (None, "c001")
    assert table_present == (stamped == "c001"), (
        f"schema and version table disagree: stamped={stamped!r}, "
        f"consent_documents present={table_present}"
    )


def test_a_fixed_pack_resumes_the_chain(
    failing_installed_module, seeded_admin, db_engine
) -> None:
    """Inactive but *resumable* is the guarantee; this is the half that says
    resumable out loud, and it is dialect-neutral by construction.

    The vendor ships a broken `c002`, the install fails, the vendor ships a
    fixed `c002`, and the same `activate` call must now finish — on SQLite
    picking up from the `c001` that survived, on Postgres re-running a chain
    that left nothing behind. Neither path is spelled out here on purpose:
    what the customer cares about is that the second attempt works.
    """
    with pytest.raises(RuntimeError):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")

    failing_installed_module.repair()

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert is_enabled(Module.CONSENT) is True
    assert module_version(Module.CONSENT) == "c002"
    tables = set(sa.inspect(db_engine).get_table_names())
    assert {"consent_documents", "consent_signatures"} <= tables


def test_a_failing_activation_is_audited(failing_installed_module, seeded_admin) -> None:
    with pytest.raises(RuntimeError):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    kinds = _event_types()
    assert "module.migration_failed" in kinds
    assert "module.enabled" not in kinds


def test_the_failure_event_carries_the_error_under_a_redactable_key(
    failing_installed_module, seeded_admin
) -> None:
    """Raw alembic exception text cannot be vouched for, so it rides `error`
    (dropped from a redacted export) and never `detail`, which redact.py
    classifies as a fixed message and keeps."""
    from audit.redact import PII_KEYS, REVIEWED_SAFE_KEYS
    from db.models import AuditEvent
    from db.session import SessionLocal

    with pytest.raises(RuntimeError):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")

    with SessionLocal() as session:
        row = (
            session.query(AuditEvent)
            .filter(AuditEvent.event_type == "module.migration_failed")
            .one()
        )
        payload = dict(row.payload or {})
    assert "cannot apply" in payload["error"]
    assert "detail" not in payload
    assert "error" in PII_KEYS
    assert "detail" in REVIEWED_SAFE_KEYS


def test_deactivation_leaves_the_tables_alone(seeded_admin, db_engine) -> None:
    """Same rule as documents-are-removed-never-deleted: data a determination
    relied on keeps its evidence. Retention governs how long anything is kept,
    not deactivation."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    deactivate(Module.CONSENT, actor_id=seeded_admin)
    assert is_enabled(Module.CONSENT) is False
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()


def test_uninstall_leaves_tables_and_the_version_row(seeded_admin, db_engine) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    uninstall(Module.CONSENT, actor_id=seeded_admin)
    assert "consent_documents" in sa.inspect(db_engine).get_table_names()
    assert module_version(Module.CONSENT) == "c001"
    assert current_version(Module.CONSENT) == "0.1.0"


def test_uninstalling_a_bundled_module_makes_its_code_unreachable(seeded_admin) -> None:
    """Consent ships inside the release, so there is no directory to delete —
    and an uninstall must still MEAN something, because the product decision is
    that Consent really uninstalls.

    What is asserted is the observable half: the module leaves `discover()`, so
    `active()` cannot contain it, so `app.py` mounts nothing for it and its
    endpoints 404. That the release still carries the bytes is our distinction,
    not the institution's.

    Mutations, each of which fails this: drop `mark_uninstalled` from
    `uninstall` (the module stays discoverable and a re-enable would silently
    bring it back); or have `discover()` ignore the marker (same, one layer
    down).
    """
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    uninstall(Module.CONSENT, actor_id=seeded_admin)
    assert is_enabled(Module.CONSENT) is False
    assert Module.CONSENT not in discover()


def test_uninstalling_the_permanent_module_is_not_refused(seeded_admin) -> None:
    """IRB Review cannot really be removed and must not simply refuse either.

    Revoking its entitlement presents as "not installed": it leaves discovery
    like any other module, and a 409 telling an administrator that the product
    in front of them cannot be switched off is an argument, not a product.

    Mutation: restore the `bundled` refusal in `activation.uninstall` or at the
    endpoint. `is_enabled` stays True and this fails.
    """
    activate(PERMANENT_MODULE, actor_id=seeded_admin)
    uninstall(PERMANENT_MODULE, actor_id=seeded_admin)
    assert is_enabled(PERMANENT_MODULE) is False
    assert PERMANENT_MODULE not in discover()


def test_enabling_after_an_uninstall_brings_a_bundled_module_back(seeded_admin) -> None:
    """The marker is a decision, not damage. A bundled module's code is still
    in the release, so switching it on again finds it.

    Mutation: drop `clear_uninstalled` from `activate`. Enabling then raises
    "no code is installed" for a module whose code is demonstrably present, and
    an administrator has no way back at all.
    """
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    uninstall(Module.CONSENT, actor_id=seeded_admin)
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert is_enabled(Module.CONSENT) is True
    assert Module.CONSENT in discover()


def test_reinstalling_resumes_rather_than_restarting(seeded_admin) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    uninstall(Module.CONSENT, actor_id=seeded_admin)
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert module_version(Module.CONSENT) == "c001"
    assert is_enabled(Module.CONSENT) is True


def test_reinstalling_an_older_version_is_refused(seeded_admin) -> None:
    """Silently downgrading a customer's schema is how data disappears."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.2.0")
    with pytest.raises(ValueError, match="older|downgrading"):
        activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    assert current_version(Module.CONSENT) == "0.2.0"


def test_reinstalling_the_same_or_a_newer_version_is_allowed(seeded_admin) -> None:
    """The refusal is a downgrade guard, not a re-activation guard. Without
    this, `_is_older` could have been `!=` and the test above would pass."""
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.2.0")
    assert current_version(Module.CONSENT) == "0.2.0"


def test_enabling_and_disabling_are_audited(seeded_admin) -> None:
    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    deactivate(Module.CONSENT, actor_id=seeded_admin)
    kinds = _event_types()
    assert "module.enabled" in kinds
    assert "module.disabled" in kinds


def test_the_enable_event_names_the_module_the_version_and_the_actor(
    seeded_admin,
) -> None:
    """A `module.enabled` that said only "a module was enabled" would satisfy
    the test above and answer none of the questions an auditor asks."""
    from db.models import AuditEvent
    from db.session import SessionLocal

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    with SessionLocal() as session:
        row = (
            session.query(AuditEvent)
            .filter(AuditEvent.event_type == "module.enabled")
            .one()
        )
        assert row.payload["module"] == "consent"
        assert row.payload["version"] == "0.1.0"
        assert row.user_id_fk == seeded_admin
        assert row.user_name  # the 0031 attribution snapshot, resolved here


def test_module_events_are_install_scoped(seeded_admin) -> None:
    """Which products an institution has switched on is a fact about the
    install, not about the module — a Consent admin must not be the only reader
    of the record that Consent was enabled."""
    from db.models import AuditEvent
    from db.session import SessionLocal

    activate(Module.CONSENT, actor_id=seeded_admin, version="0.1.0")
    deactivate(Module.CONSENT, actor_id=seeded_admin)
    with SessionLocal() as session:
        scopes = {
            e.scope
            for e in session.query(AuditEvent).all()
            if e.event_type.startswith("module.")
        }
    assert scopes == {"install"}
