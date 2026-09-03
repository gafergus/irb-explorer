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
