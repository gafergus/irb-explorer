"""Roles are scoped to a module, and super-admin is not one of them."""

import pytest

from auth.roles import Module, ModuleRole


def test_the_two_modules_are_named():
    assert set(Module) == {Module.IRB_REVIEW, Module.CONSENT}
    assert Module.IRB_REVIEW == "irb_review"
    assert Module.CONSENT == "consent"


def test_module_role_has_exactly_two_values():
    """Super-admin is deliberately absent.

    It is install-wide and temporary, not module-scoped. Adding it here would
    make "permanent vendor access" representable in the schema, which is the
    one thing `super_admin_grants.expires_at` exists to prevent.
    """
    assert set(ModuleRole) == {ModuleRole.ADMIN, ModuleRole.ANALYST}


@pytest.mark.parametrize("forbidden", ["super_admin", "superadmin", "reviewer", "user"])
def test_dead_roles_are_not_module_roles(forbidden):
    assert forbidden not in set(ModuleRole)


# --- AuthUser carries the module roles ---------------------------------------

from auth.dependency import AuthUser  # noqa: E402


def _auth_user(**kw) -> AuthUser:
    base = dict(
        id="u1",
        subject_id="mock:u1",
        email="a@x",
        module_roles={},
        is_super_admin=False,
    )
    return AuthUser(**{**base, **kw})


def test_an_analyst_on_one_module_is_not_on_another():
    """The whole point of per-module roles."""
    u = _auth_user(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert u.has_module(Module.IRB_REVIEW) is True
    assert u.has_module(Module.CONSENT) is False
    assert u.is_module_admin(Module.IRB_REVIEW) is False


def test_a_module_admin_is_an_admin_of_something_and_of_nothing_more():
    """`is_any_module_admin` is the old `is_install_admin` under an honest
    name, and the rename is the point: this caller administers Consent and
    does NOT administer the install.

    Mutation: make `is_system_admin` a property derived from `module_roles`
    (what `is_install_admin` was). The second assertion fails.
    """
    u = _auth_user(module_roles={Module.CONSENT: ModuleRole.ADMIN})
    assert u.is_module_admin(Module.CONSENT) is True
    assert u.is_any_module_admin() is True
    assert u.is_system_admin is False


def test_an_admin_of_every_module_is_still_not_a_system_admin():
    """The product owner's sentence, at the type that answers every gate.

    Mutation: define `is_system_admin` as "admin of every module" — a
    plausible-looking reading of "overall admin" — and this fails while the
    test above still passes.
    """
    u = _auth_user(
        module_roles={
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ADMIN,
        }
    )
    assert u.is_any_module_admin() is True
    assert u.is_system_admin is False


def test_an_analyst_is_not_an_admin_of_anything():
    u = _auth_user(module_roles={Module.IRB_REVIEW: ModuleRole.ANALYST})
    assert u.is_any_module_admin() is False
    assert u.is_system_admin is False


def test_a_system_admin_administers_every_module_holding_no_role():
    """The waterfall at the type level, both halves.

    Mutation: remove `self.is_system_admin or` from `has_module` or from
    `is_module_admin`. One of the first two assertions fails; the third is
    what keeps the waterfall from being written as "everyone".
    """
    u = _auth_user(module_roles={}, is_system_admin=True)
    assert u.has_module(Module.CONSENT) is True
    assert u.is_module_admin(Module.CONSENT) is True
    assert u.is_any_module_admin() is True

    plain = _auth_user(module_roles={})
    assert plain.has_module(Module.CONSENT) is False
    assert plain.is_module_admin(Module.CONSENT) is False


def test_a_super_admin_is_not_automatically_a_module_admin():
    """Vendor access is setup and diagnostics, never subject data.

    Super-admin must not silently confer analyst reach over submissions,
    findings or letters -- that should be a louder, separate decision.
    """
    u = _auth_user(is_super_admin=True)
    assert u.is_super_admin is True
    assert u.has_module(Module.IRB_REVIEW) is False
    assert u.is_module_admin(Module.IRB_REVIEW) is False
