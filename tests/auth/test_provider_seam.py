"""`ExternalIdentity` is the entire contract between a provider and the app.

Nothing provider-specific may escape past it -- that is what makes the SAML
slot cheap later: a SAML provider will have exactly one job, producing one of
these, with no changes to sessions, roles or gates.
"""

import pytest

from auth.mapping import map_groups
from auth.providers import ExternalIdentity, active_provider
from auth.roles import Module, ModuleRole


def test_external_identity_carries_no_provider_details():
    assert set(ExternalIdentity.model_fields) == {
        "subject_id",
        "email",
        "display_name",
        "groups",
    }


def test_groups_map_to_module_roles(settings_store):
    settings_store.put_auth_group_map(
        {"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}
    )
    assert map_groups(["irb-analysts"]) == {Module.IRB_REVIEW: ModuleRole.ANALYST}


def test_an_unmapped_group_grants_nothing(settings_store):
    """A directory has groups we know nothing about. Silence, not a crash,
    and certainly not a default role."""
    settings_store.put_auth_group_map({"irb-analysts": "irb_review:analyst"})
    assert map_groups(["finance-team", "all-staff"]) == {}


def test_admin_wins_when_a_user_is_in_both_groups(settings_store):
    """Someone in irb-analysts and irb-admins is an admin.

    The alternative -- last-wins on dict order -- makes a person's access
    depend on the order their IdP happened to list their groups.
    """
    settings_store.put_auth_group_map(
        {"irb-analysts": "irb_review:analyst", "irb-admins": "irb_review:admin"}
    )
    assert map_groups(["irb-analysts", "irb-admins"]) == {
        Module.IRB_REVIEW: ModuleRole.ADMIN
    }
    assert map_groups(["irb-admins", "irb-analysts"]) == {
        Module.IRB_REVIEW: ModuleRole.ADMIN
    }


@pytest.mark.parametrize("provider", ["mock", "oidc", "local"])
def test_every_configured_provider_resolves(settings_store, provider):
    settings_store.put_auth_provider(provider)
    assert active_provider().name == provider


def test_an_unknown_provider_is_refused(settings_store):
    settings_store.put_auth_provider("saml")
    with pytest.raises(ValueError, match="saml"):
        active_provider()
