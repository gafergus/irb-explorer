"""`ExternalIdentity` is the entire contract between a provider and the app.

Nothing provider-specific may escape past it -- that is what makes the SAML
slot cheap later: a SAML provider will have exactly one job, producing one of
these, with no changes to sessions, roles or gates.
"""

import pytest
from pydantic import ValidationError

from auth.mapping import map_groups
from auth.providers import ExternalIdentity, active_provider
from auth.roles import Module, ModuleRole
from settings.models import AuthSettings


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
def test_every_configured_provider_resolves(settings_store, monkeypatch, provider):
    """The mock needs its env opt-in to resolve at all -- see
    `tests/mockidp/test_oidc_roundtrip.py::test_without_the_env_opt_in_there_is_no_mock_idp`
    for the other half. Set here so this test stays about the seam."""
    monkeypatch.setenv("MOCK_IDP_ENABLED", "true")
    settings_store.put_auth_provider(provider)
    assert active_provider().name == provider


def test_an_unknown_provider_is_refused_at_settings_read_time(settings_store):
    """The primary guard against an unrecognized provider name is
    `AuthSettings.provider`'s `Literal`, not the `raise ValueError` inside
    `active_provider()`.

    `settings_store.put_auth_provider` writes "saml" via `model_copy`, which
    -- unlike normal construction -- does not validate, so the write itself
    succeeds. But `settings.store.get_group` reads every row back through
    `model_validate_json`, and *that* is where the `Literal` fires: the
    moment anything asks for `AuthSettings` again, pydantic refuses the
    stored value before `active_provider()` gets a chance to look at
    `cfg.provider`. This is a stronger guard than a runtime check inside one
    function, because it fires on every read of `AuthSettings` anywhere, not
    only inside `active_provider()`.
    """
    settings_store.put_auth_provider("saml")
    with pytest.raises(ValidationError, match="saml"):
        active_provider()


def test_active_provider_refuses_an_unknown_name_reaching_it_directly(monkeypatch):
    """Defence-in-depth for `active_provider()`'s own `raise ValueError`.

    The Literal on `AuthSettings.provider` normally catches an unknown name
    before `active_provider()` ever sees it (see the test above), so that
    branch cannot be reached through the settings store. To exercise it
    directly, bypass validation the same way a future caller might --
    `AuthSettings.model_construct` builds the model without running field
    validators -- and hand that instance to `active_provider()` by
    monkeypatching the settings-store read it uses. This keeps the runtime
    check honest as a second guard rather than dead code no test can reach.
    """
    bypassed = AuthSettings.model_construct(provider="saml", group_map={})
    monkeypatch.setattr("settings.store.get_group", lambda group: bypassed)
    with pytest.raises(ValueError, match="saml"):
        active_provider()
