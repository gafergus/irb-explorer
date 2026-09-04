"""What "admin of *something*" does and does not buy you.

`AuthUser.is_install_admin` is `ADMIN in module_roles.values()` — admin of
ANY module. That is deliberate for configuration surfaces and wrong for
surfaces holding one module's records, and the difference is invisible from
either half on its own: `tests/auth/test_module_role_api.py` proves a
Consent-only admin cannot staff IRB Review and stops there, which reads as
"the module boundary holds" while a much larger privilege sat open beside it.

So this file asserts BOTH directions for the same caller — a person holding
`consent:admin` and nothing else — and it is the file to change if the
`OPEN-AUDIT-SCOPE` question in `api/admin/audit.py` is ever answered.

Only one witness route is used per router. The gate is declared once on the
router (`api/admin/__init__.py`), so every route in it shares the answer;
enumerating routes here would test FastAPI's router semantics rather than
this project's access rules, which `tests/auth/test_router_scoping.py`
already holds structurally.
"""

from __future__ import annotations

import pytest

from auth.roles import Module, ModuleRole

CONSENT_ONLY = {Module.CONSENT: ModuleRole.ADMIN}
IRB_ONLY = {Module.IRB_REVIEW: ModuleRole.ADMIN}


@pytest.fixture
def consent_admin(client_factory, seeded_users):
    """Admin of Consent, and of nothing else. A real `users` row behind them,
    because the routes under test write `audit_events.user_id_fk`."""
    return client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])


@pytest.fixture
def irb_admin(client_factory, seeded_users):
    return client_factory(module_roles=IRB_ONLY, user_id=seeded_users["admin"])


# --- what a Consent-only admin can NO LONGER reach ---------------------------
#
# Mutation that must break every test in this block: revert BOTH halves of
# the change — move `audit_router` back onto the install-wide `router` in
# `api/admin/__init__.py` AND put `require_install_admin()` back on
# `api/admin/audit.py`'s own router. Each path then answers 200 instead of
# 404. Reverting either half alone leaves the block passing, which is the
# point of declaring the gate in both places: the router's own dependency
# holds even if someone re-mounts it in the wrong list, and the parent's
# holds even if someone loosens the child. Verified 2026-09-04 by running
# all three mutations.


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/audit/events",
        "/api/admin/audit/summary",
        "/api/admin/audit/verify",
        "/api/admin/audit/export-capability",
        "/api/admin/audit/export?format=csv&redaction=full",
    ],
)
def test_a_consent_only_admin_cannot_read_or_export_the_audit_trail(
    consent_admin, path
):
    """The whole audit surface, not just `/export`.

    Browse returns the same payloads the export does, one page at a time, so
    a gate on `/export` alone would move the hole rather than close it — and
    `/verify` and `/summary` still leak the shape of the trail. 404, not 403,
    because `require_module_admin` refuses someone with no role in the module
    at all without confirming the surface is there to be found.
    """
    assert consent_admin.get(path).status_code == 404


def test_an_irb_review_admin_still_reaches_the_audit_trail(irb_admin):
    """The other side of the same gate: the change must not have locked out
    the person the trail belongs to. Without this, deleting the audit router
    entirely would pass the block above."""
    assert irb_admin.get("/api/admin/audit/events").status_code == 200
    assert irb_admin.get("/api/admin/audit/export-capability").status_code == 200


def test_a_consent_only_admin_cannot_reach_irb_reviews_other_content(
    consent_admin,
):
    """The audit trail joined surfaces that were already module-owned. If it
    had been gated correctly and then mounted on the install-wide router by
    mistake, this test would still pass and the block above would fail —
    which is why both exist."""
    assert consent_admin.get("/api/admin/kb/documents").status_code == 404
    assert consent_admin.get("/api/admin/documents/removed").status_code == 404


# --- what a Consent-only admin CAN still reach, on purpose -------------------
#
# These are not leftovers. An institution that bought only Consent still has
# to configure the install it runs on, and a gate that refused them here would
# leave that install unconfigurable. Pinned so the boundary cannot drift
# quietly in EITHER direction: a later change that "tightens" these to
# `require_module_admin(Module.IRB_REVIEW)` breaks them, and has to argue why
# a Consent-only institution should not be able to set its own LLM key.
#
# Mutation that must break this block: move any of these routers onto
# `irb_router` in `api/admin/__init__.py`.


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/settings/llm",
        "/api/admin/settings/storage",
        # Reading the auth group — issuer, client id, provider, AND the
        # group map — is install-wide on purpose. Seeing which directory
        # groups mean what grants nobody anything, and an admin who cannot
        # read the group cannot round-trip the form to edit the issuer.
        # WRITING the `group_map` field is the part that is module-gated;
        # that is the block below, not this one.
        "/api/admin/settings/auth",
        "/api/admin/users",
        "/api/admin/signal/consent/clause",
        "/api/admin/mlpacks",
        "/api/admin/environment",
        "/api/admin/vendor/grants",
    ],
)
def test_a_consent_only_admin_still_configures_the_install(consent_admin, path):
    assert consent_admin.get(path).status_code == 200


def test_a_consent_only_admin_still_cannot_staff_irb_review(
    consent_admin, seeded_users
):
    """The half `test_module_role_api.py` already had, restated here so the
    two directions sit side by side rather than a file apart."""
    resp = consent_admin.put(
        f"/api/admin/users/{seeded_users['vendor']}/modules/irb_review",
        json={"role": "admin"},
    )
    assert resp.status_code == 403


def test_the_mock_idp_directory_is_unreachable_under_a_real_provider(
    consent_admin,
):
    """The self-escalation leg of the reported path, and why it is not live.

    Minting a directory user in an `irb_review:admin` group would let an
    admin of any module promote themselves past `_must_administer`. It is
    404 here — not because of the module gate, but because
    `_require_mock_provider` refuses whenever `active_provider()` is not the
    mock, and an install without `MOCK_IDP_ENABLED` falls back to `local`.
    That gate is the one holding this leg shut; this records that fact next
    to the others so the escalation path is documented where it was found.
    """
    assert consent_admin.get("/api/admin/mock-idp/users").status_code == 404


# --- /settings/auth: install-wide EXCEPT the field that grants roles ---------
#
# The leg the first pass at this file missed. Moving the audit trail to
# `irb_router` closed one write-that-confers-module-admin; `PUT
# /settings/auth` was another, and it appeared in neither this file's tables
# nor the `OPEN-AUDIT-SCOPE` note. `AuthSettings.group_map` is the table
# `auth.mapping.apply_group_map` obeys, so writing it grants module roles
# wholesale — and since the bearer path applies the map, the writer holds the
# role they just granted themselves on their NEXT REQUEST, not their next
# login.
#
# Mutation that must break this block: delete the
# `_authorize_group_map_change(...)` call from `put_auth_settings` in
# `api/admin/settings.py`. Every test below then answers 200. Verified
# 2026-09-04.

IRB_ADMIN_GROUP = {"irb-directors": "irb_review:admin"}


def _auth_body(**overrides) -> dict:
    body = {"mode": "authentik_bundled", "provider": "mock", "group_map": {}}
    body.update(overrides)
    return body


def test_a_consent_only_admin_cannot_map_a_group_to_irb_review_admin(
    consent_admin,
):
    """The escalation itself: self-promotion by settings write.

    403 rather than 409/422 — the same answer `_must_administer` gives the
    same person for the much smaller act of naming one IRB Review analyst.
    """
    resp = consent_admin.put(
        "/api/admin/settings/auth", json=_auth_body(group_map=IRB_ADMIN_GROUP)
    )
    assert resp.status_code == 403
    assert "irb_review" in resp.json()["detail"]


def test_a_consent_only_admin_cannot_map_a_group_to_irb_review_analyst(
    consent_admin,
):
    """Admin is not the only privilege worth stealing.

    `irb_review:analyst` reaches submissions, findings and determinations.
    `_must_administer` refuses a Consent admin ANY role in IRB Review, not
    only the admin one, and this gate matches it. Without this test the
    check could be narrowed to `role == "admin"` and still pass everything
    else here.
    """
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"analysts": "irb_review:analyst"}),
    )
    assert resp.status_code == 403


def test_a_consent_only_admin_cannot_delete_irb_reviews_group_mapping(
    consent_admin, settings_store
):
    """Revocation is a role change too, and the symmetric half.

    A check that read only the INCOMING map would let a Consent-only admin
    wipe every IRB Review mapping — locking an institution out of the module
    it bought — while passing both tests above.

    Mutation: drop `_module_of(before)` from `_modules_touched_by`.
    """
    settings_store.put_auth_group_map(IRB_ADMIN_GROUP)
    resp = consent_admin.put("/api/admin/settings/auth", json=_auth_body())
    assert resp.status_code == 403
    from settings.store import SettingsGroup, get_group

    assert get_group(SettingsGroup.AUTH).group_map == IRB_ADMIN_GROUP, (
        "a refused write must change nothing"
    )


def test_a_consent_only_admin_still_configures_the_idp_beside_an_untouched_map(
    consent_admin, settings_store
):
    """The other direction, and the reason this is a field gate and not a
    router move: an institution that bought only Consent still has to point
    this install at its own IdP, and the admin screen GETs the whole group and
    PUTs it back. An entry that is identical on both sides is not a change.

    Without this test, `_authorize_group_map_change` could be tightened to
    "refuse any write while the map mentions a module you do not administer"
    and every other test here would still pass — while a Consent-only
    institution could no longer set its issuer.

    `_install(consent=...)` makes this a real Consent-ONLY install rather than
    a zero-grant one. It matters since the identity gate landed: with no
    `user_module_roles` rows at all, `installed_modules()` is empty and
    `_authorize_identity_change` is vacuously satisfied, so the issuer edit
    below would succeed no matter who asked. A map naming `irb_review` is not
    the same thing as IRB Review being installed — a role may be mapped for a
    module nobody holds (see `Module`'s docstring) — which is exactly why the
    gate counts grants and not map entries.
    """
    _install(consent=ModuleRole.ADMIN)
    settings_store.put_auth_group_map(IRB_ADMIN_GROUP)
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(
            oidc_issuer="https://idp.consent-only.edu", group_map=IRB_ADMIN_GROUP
        ),
    )
    assert resp.status_code == 200
    from settings.store import SettingsGroup, get_group

    cfg = get_group(SettingsGroup.AUTH)
    assert cfg.oidc_issuer == "https://idp.consent-only.edu"
    assert cfg.group_map == IRB_ADMIN_GROUP


def test_a_consent_only_admin_may_map_a_group_to_consent(consent_admin):
    """Per-module, not "hands off the map". Administering Consent is exactly
    what buys the right to say which directory groups staff it."""
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"consent-leads": "consent:admin"}),
    )
    assert resp.status_code == 200


def test_an_irb_review_admin_may_map_a_group_to_irb_review(irb_admin):
    """And the person the module belongs to is not locked out by the fix.

    Without this, refusing every group-map write unconditionally would pass
    every other test in this block.
    """
    resp = irb_admin.put(
        "/api/admin/settings/auth", json=_auth_body(group_map=IRB_ADMIN_GROUP)
    )
    assert resp.status_code == 200
    from settings.store import SettingsGroup, get_group

    assert get_group(SettingsGroup.AUTH).group_map == IRB_ADMIN_GROUP


def test_a_map_entry_that_names_no_real_module_needs_no_module_admin(
    consent_admin,
):
    """`map_groups` skips a target with no colon or an unknown module/role, so
    such an entry confers nothing and gating it would be theatre. Pinned so
    the two parsers cannot drift: if `map_groups` ever starts acting on a
    target shaped like this, the gate has to start guarding it, and this test
    is where that argument gets had."""
    resp = consent_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"misc": "not-a-module:admin", "x": "nonsense"}),
    )
    assert resp.status_code == 200


# --- /settings/auth: the fields that decide who someone IS --------------------
#
# The third escalation on `is_install_admin`, and the one the two above make
# cheap. Identity is keyed on the OIDC `sub` alone
# (`api/auth.py::_provision_from_identity`,
# `auth/dependency.py::_get_or_create_user`), so an admin who can repoint
# `oidc_issuer` / `oidc_client_id` / `provider` at a directory they control can
# assert any `sub` in the install and arrive as that person. Until 2026-09-04
# those three fields sat behind nothing but `require_install_admin`, which a
# Consent-only admin satisfies in full — so configuring the IdP was a way to
# grant yourself every role in every module, strictly more than the group-map
# escalation directly above.
#
# The gate is `_authorize_identity_change`: admin of every module
# `auth.roles.installed_modules()` reports. Two things make that testable and
# make it mean something:
#
#   * `installed_modules()` reads `user_module_roles`, while `client_factory`
#     overrides `get_current_user`. So these tests SEED REAL GRANT ROWS with
#     `_install(...)` — a test that only named roles on the fixture would run
#     against a zero-module install where the gate is vacuously satisfied and
#     would pass with the gate deleted.
#   * Every refusal below also asserts the stored settings did not move. A
#     check that raised after `set_group` would answer 403 and repoint the IdP
#     anyway.
#
# Mutation that must break the refusals in this block: delete the
# `_authorize_identity_change(...)` call from `put_auth_settings` in
# `api/admin/settings.py`. Verified 2026-09-04.

ISSUER = "https://idp.attacker.test"


def _install(**grants: ModuleRole) -> dict[str, str]:
    """Make the install *actually* contain these modules, and return the
    user ids holding them.

    One user per module, distinct from each other, so "admin of both" has to
    be expressed as a caller holding two grants rather than falling out of
    there being only one person. Rows are written directly rather than through
    `grant_module_role`: this is the install's shape, not an act under test,
    and the last-admin guard would refuse some of the shapes a test wants.
    """
    from db.models import User, UserModuleRole
    from db.session import SessionLocal

    ids: dict[str, str] = {}
    with SessionLocal() as session:
        for module, role in grants.items():
            row = User(subject_id=f"test:holder-{module}", email=f"{module}@x.test", role="user")
            session.add(row)
            session.flush()
            session.add(
                UserModuleRole(user_id=row.id, module=module, role=role.value)
            )
            ids[module] = row.id
        session.commit()
    return ids


def _stored_auth():
    from settings.store import SettingsGroup, get_group

    return get_group(SettingsGroup.AUTH)


def test_a_single_module_admin_still_configures_identity(client_factory, seeded_users):
    """An institution running one module must not need anyone else.

    This is the whole reason the gate is "every INSTALLED module" and not
    "every module the code can name", and not the vendor tier either: an
    institution has to be able to point its own install at its own IdP
    without calling us. Today every install is this install.

    Mutations: (a) gate on `Module` rather than `installed_modules()` —
    `consent` is then always required and this 403s; (b) gate on
    `require_super_admin` — same; (c) require admin of every installed module
    *plus* a super-admin grant — same.
    """
    _install(irb_review=ModuleRole.ADMIN)
    irb = client_factory(module_roles=IRB_ONLY, user_id=seeded_users["admin"])

    resp = irb.put("/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER))
    assert resp.status_code == 200, resp.text
    assert _stored_auth().oidc_issuer == ISSUER


def test_a_consent_only_admin_cannot_repoint_the_idp_on_a_two_module_install(
    client_factory, seeded_users
):
    """The escalation itself.

    A Consent-only admin who can write `oidc_issuer` can stand up a directory
    they control, assert the IRB Review admin's `sub`, and sign in as them
    with every IRB Review privilege — which is why this is a larger hole than
    the group-map one, not a smaller one: it grants every role at once rather
    than the roles named in a map.

    Both halves asserted. 403 alone would pass if the check ran after
    `set_group`, which would refuse the caller and repoint the install anyway.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    before = _stored_auth().oidc_issuer
    consent = client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])

    resp = consent.put("/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER))
    assert resp.status_code == 403
    # The refusal names the module they lack, not the one they hold — an
    # administrator has to be able to tell whose help they need.
    detail = resp.json()["detail"]
    assert "irb_review" in detail and "oidc_issuer" in detail
    assert _stored_auth().oidc_issuer == before, "a refused write must change nothing"


def test_an_admin_of_every_installed_module_may_repoint_the_idp(
    client_factory, seeded_users
):
    """The other direction. Without it, refusing every identity change
    unconditionally would pass every refusal test in this block — and an
    institution running two modules could never configure its IdP at all.

    Mutation: change `is_module_admin` to `has_module` in
    `_authorize_identity_change`'s comprehension and this still passes, which
    is what the analyst case below is for.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    both = client_factory(
        module_roles={Module.IRB_REVIEW: ModuleRole.ADMIN, Module.CONSENT: ModuleRole.ADMIN},
        user_id=seeded_users["admin"],
    )

    resp = both.put("/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER))
    assert resp.status_code == 200, resp.text
    assert _stored_auth().oidc_issuer == ISSUER


def test_being_merely_a_member_of_the_other_module_is_not_enough(
    client_factory, seeded_users
):
    """Admin of every installed module, not "present in" every installed
    module. An IRB Review admin who was handed a Consent *analyst* seat has
    not been trusted with Consent's administration, and the setting is
    equivalent to granting every role in it.

    Mutation: `has_module` in place of `is_module_admin` in
    `_authorize_identity_change`. This is the only test that fails.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    mixed = client_factory(
        module_roles={
            Module.IRB_REVIEW: ModuleRole.ADMIN,
            Module.CONSENT: ModuleRole.ANALYST,
        },
        user_id=seeded_users["admin"],
    )

    resp = mixed.put("/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER))
    assert resp.status_code == 403
    assert "consent" in resp.json()["detail"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("provider", "oidc"),
        ("mode", "direct_oidc"),
        ("oidc_issuer", ISSUER),
        ("oidc_client_id", "attacker-client"),
        ("oidc_client_secret", "a-real-new-secret"),
        ("allowed_email_pattern", ".*@attacker\\.test$"),
    ],
)
def test_every_identity_field_is_gated_not_just_the_issuer(
    client_factory, seeded_users, field, value
):
    """`provider` and `oidc_client_id` reach the same directory swap the
    issuer does; `mode` chooses the broker; `allowed_email_pattern` decides
    who may hold an identity at all. Naming one and gating one is how three
    of these came to be install-wide in the first place.

    `oidc_client_secret` is sent as a real value, not "********" — the mask
    means "leave unchanged" (`_merge_secrets`), so submitting it would test
    nothing.

    Mutation: narrow `IDENTITY_FIELDS` to `{"oidc_issuer"}` (or to any proper
    subset). Each excluded field's case answers 200 here.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    consent = client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])

    resp = consent.put("/api/admin/settings/auth", json=_auth_body(**{field: value}))
    assert resp.status_code == 403, f"{field} was not gated"
    assert field in resp.json()["detail"]


def test_an_unchanged_identity_field_is_not_a_change(client_factory, seeded_users):
    """The admin screen GETs the whole group and PUTs it back, so every write
    carries every field. Refusing on PRESENCE rather than on CHANGE would make
    the group map — which IS this caller's to edit for their own module —
    uneditable by anyone who is not admin of the whole install: the broad gate
    swallowing the narrow one beside it.

    Mutation: drop the `!=` comparison in `_identity_fields_changed` and
    refuse whenever any identity field is non-default. This 403s.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    consent = client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])

    resp = consent.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"consent-leads": "consent:admin"}),
    )
    assert resp.status_code == 200, resp.text
    assert _stored_auth().group_map == {"consent-leads": "consent:admin"}


def test_the_two_auth_gates_compose_rather_than_replace_each_other(
    client_factory, seeded_users
):
    """Neither gate is the other's stronger form, so neither may stand in for
    it. Two directions, one test each way:

    * An admin of every installed module still may not map a group into a
      module they do not administer — impossible today (admin of all IS admin
      of each) which is exactly why it is asserted rather than assumed; the
      case that bites is an install where `installed_modules()` is narrower
      than the modules a map can name.
    * An identity change bundled with a group-map change the caller IS
      entitled to make is still refused as a whole.

    Mutation: replace the two calls in `put_auth_settings` with an `if/elif`,
    or return early from `_authorize_group_map_change` once the identity gate
    has passed. The second assertion below then answers 200 and repoints the
    IdP on the strength of an authorized map edit.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ADMIN)
    consent = client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])
    before = _stored_auth().oidc_issuer

    resp = consent.put(
        "/api/admin/settings/auth",
        json=_auth_body(
            oidc_issuer=ISSUER, group_map={"consent-leads": "consent:admin"}
        ),
    )
    assert resp.status_code == 403
    assert _stored_auth().oidc_issuer == before
    assert _stored_auth().group_map == {}, (
        "the authorized half of a refused write must not land either"
    )

    # And a map entry into a module the caller does not administer is still
    # refused for an identity-clean body — the group-map gate still runs.
    resp = consent.put(
        "/api/admin/settings/auth", json=_auth_body(group_map=IRB_ADMIN_GROUP)
    )
    assert resp.status_code == 403
    assert "irb_review" in resp.json()["detail"]


def test_a_module_with_only_analysts_still_counts_as_installed(
    client_factory, seeded_users
):
    """`installed_modules()` asks whether anyone holds a role, not whether
    anyone holds admin. A Consent module staffed entirely by analysts holds
    records just as reachable by a forged identity as an administered one, and
    counting only administered modules would let it drop out of the set the
    moment its last admin was revoked.

    Mutation: filter `installed_modules()` to admin rows. This answers 200.
    """
    _install(irb_review=ModuleRole.ADMIN, consent=ModuleRole.ANALYST)
    irb = client_factory(module_roles=IRB_ONLY, user_id=seeded_users["admin"])

    resp = irb.put("/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER))
    assert resp.status_code == 403
    assert "consent" in resp.json()["detail"]


# --- the other half of the same attack: the key it needs ---------------------


def test_the_users_list_does_not_hand_out_a_federated_subject_id(
    consent_admin, seeded_users
):
    """`sub` is the whole of how identity is established, so publishing every
    user's to every install admin is publishing the value an IdP swap needs to
    aim at a specific person. Nothing read it — not `UsersPanel`, not
    `AppShell`, no test — so removing it costs nothing and removes the aim.

    `id` must still be there: the grant/revoke endpoints are addressed by it,
    and a listing without it would be a Users screen with no controls.

    Mutation: put `subject_id` back on `UserOut` and repopulate it in
    `list_users`. The first assertion fails.
    """
    resp = consent_admin.get("/api/admin/users")
    assert resp.status_code == 200
    rows = resp.json()
    assert rows, "seeded_users should have put people in this list"
    assert all("subject_id" not in row for row in rows)
    assert all(row["id"] for row in rows)
