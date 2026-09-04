"""What each admin tier does and does not buy you.

This file was `test_install_admin_scope.py` and it encoded the meaning that
turned out to be the bug: `AuthUser.is_install_admin` was
`ADMIN in module_roles.values()` — admin of ANY module — and every test here
described what that bought. Left alone it would have pinned the bug in place
while the tier that fixes it was added beside it, so it is re-pointed rather
than translated. The single sentence it now exists to hold is the product
owner's:

    "One person can be [admin of] more than one module WITHOUT being an
    overall admin."

So the caller these tests are built around is not the Consent-only admin any
more. It is **an admin of BOTH modules** — the strongest thing anyone can be
without holding the system tier — and the assertion is that they still reach
nothing install-wide. A Consent-only admin fails that for the boring reason
that they administer one module; an admin of everything fails it only if the
tier is real.

Both directions are asserted throughout, for the reason the old file already
gave: "the module boundary holds" and "a much larger privilege sat open
beside it" are indistinguishable if you only look at one half.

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
BOTH_MODULES = {
    Module.IRB_REVIEW: ModuleRole.ADMIN,
    Module.CONSENT: ModuleRole.ADMIN,
}

#: One witness route per install-wide router — `api/admin/__init__.py`'s
#: system-admin `router` AND `web/brand_routes.py`'s `admin_router`, which
#: made the same move separately and is mounted straight onto the app. Every
#: one of these answered 200 to an admin of any single module until
#: 2026-09-04.
#:
#: `(method, path)` rather than bare paths because two of the ten routers have
#: no GET to witness them with, and leaving them out is exactly how they went
#: unpinned: `retention` is a single `POST /sweep`, and `brand` is the tenth
#: wrong call site — under the old gate a Consent-only admin could re-skin the
#: institution and confirm brand kits. The structural check in
#: `tests/auth/test_router_scoping.py` accepts ANY of the three admin gates,
#: so a silent downgrade of either file to `require_any_module_admin` would
#: leave the whole suite green. This list is what makes that a failure.
INSTALL_WIDE_WITNESSES = [
    ("GET", "/api/admin/settings/llm"),
    ("GET", "/api/admin/settings/storage"),
    ("GET", "/api/admin/settings/auth"),
    ("GET", "/api/admin/signal/consent/clause"),
    ("GET", "/api/admin/mlpacks"),
    ("GET", "/api/admin/environment"),
    ("GET", "/api/admin/vendor/grants"),
    ("GET", "/api/admin/system-admins"),
    ("POST", "/api/admin/retention/sweep"),
    ("GET", "/api/admin/brand/versions"),
]


@pytest.fixture(autouse=True)
def brand_wizard_enabled(monkeypatch):
    """`BRAND_ADMIN_ENABLED=true` for every test in this file.

    `web/brand_routes.py::_require_wizard_enabled` is declared BEFORE the role
    check and 404s when the flag is off — for everyone, admin included, so
    that a 403 cannot be used to confirm the route exists while the wizard is
    disabled. With the flag off the brand witness would answer 404 to both the
    module admin and the system admin, and the pair would pass while saying
    nothing about who may use the wizard.

    Autouse rather than requested by name: the flag has no bearing on any
    other test here, and a witness that silently stops witnessing because
    somebody forgot a fixture is the failure this whole file is about.
    """
    monkeypatch.setenv("BRAND_ADMIN_ENABLED", "true")


@pytest.fixture
def consent_admin(client_factory, seeded_users):
    """Admin of Consent, and of nothing else. A real `users` row behind them,
    because the routes under test write `audit_events.user_id_fk`."""
    return client_factory(module_roles=CONSENT_ONLY, user_id=seeded_users["admin"])


@pytest.fixture
def irb_admin(client_factory, seeded_users):
    return client_factory(module_roles=IRB_ONLY, user_id=seeded_users["admin"])


@pytest.fixture
def both_modules_admin(client_factory, seeded_users):
    """Admin of EVERY module this code can name, and not a system admin.

    The caller this file is about. `is_system_admin` is left at its default
    False on purpose: `client_factory` takes it as a separate keyword
    precisely so that "holds both module admin roles" cannot accidentally
    imply it, which is the implication the whole tier exists to break.
    """
    return client_factory(module_roles=BOTH_MODULES, user_id=seeded_users["admin"])


@pytest.fixture
def system_admin(client_factory, seeded_users):
    """The install's administrator, holding NO module role at all.

    Deliberately empty `module_roles`: everything they reach below, they
    reach through the tier and the waterfall, not through a grant. A fixture
    that also named module roles would let a waterfall-free implementation
    pass every test here.
    """
    return client_factory(
        module_roles={}, is_system_admin=True, user_id=seeded_users["admin"]
    )


# --- the sentence this file exists for ---------------------------------------
#
# Mutation that must break this block wholesale: define
# `AuthUser.is_system_admin` as `ADMIN in module_roles.values()` (the old
# `is_install_admin`), or have `require_system_admin` fall back to
# `is_any_module_admin()`. Every witness answers 200 instead of 403.
#
# Per-router mutations, and what running them taught:
#
#   * **brand** — change `web/brand_routes.py`'s `admin_router` gate to
#     `require_any_module_admin`. One edit, and the wizard is open: that
#     router is mounted straight onto the app in `app.py`, so its own
#     dependency is the ONLY thing holding it. Verified 2026-09-04: this
#     single edit fails `[GET-/api/admin/brand/versions]` and nothing else in
#     the suite. It is why brand is the more exposed of the two routers that
#     were unpinned.
#   * **retention** — the same one edit to `api/admin/retention.py` changes
#     nothing, because the router is ALSO mounted under
#     `api/admin/__init__.py`'s system-admin parent, and a FastAPI child
#     cannot loosen a parent's dependency. It takes both edits — downgrade
#     the file's own gate AND move `retention_router` onto
#     `any_admin_router` — and then this block catches it. Verified the same
#     way. Recorded because "one edit is not enough" is a real property of
#     the double declaration, not an accident, and a reader who tries the
#     obvious mutation and sees green should know why.


@pytest.mark.parametrize("method,path", INSTALL_WIDE_WITNESSES)
def test_an_admin_of_every_module_is_still_not_a_system_admin(
    both_modules_admin, method, path
):
    """Two module administrations do not add up to one install.

    403 rather than 404: `/api/admin` is this install's own configuration
    surface, not a fact about which products were bought, and the caller
    already has an account here. See `require_system_admin`'s docstring.
    """
    resp = both_modules_admin.request(method, path)
    assert resp.status_code == 403, f"{method} {path} was reachable"
    assert "System administrator" in resp.json()["detail"]


@pytest.mark.parametrize("method,path", INSTALL_WIDE_WITNESSES)
def test_a_system_admin_reaches_every_install_wide_surface(
    system_admin, method, path
):
    """The other direction, and without it "refuse everyone" would pass the
    block above — leaving an install nobody can configure.

    `POST /retention/sweep` really runs a sweep here. That is the point: a
    witness that stopped short of doing the thing would not prove the caller
    may do it.
    """
    resp = system_admin.request(method, path)
    assert resp.status_code == 200, f"{method} {path}: {resp.text}"


def test_a_single_module_admin_is_refused_the_same_way(irb_admin, consent_admin):
    """The weaker cases, restated so the refusal is not read as a two-module
    special case. An IRB Review admin on a single-module install — every
    install today — is a module admin like any other."""
    assert irb_admin.get("/api/admin/settings/llm").status_code == 403
    assert consent_admin.get("/api/admin/settings/llm").status_code == 403


# --- what a module admin CAN still reach, on purpose -------------------------
#
# Mutation that must break this block: mount `users_router` on `router`
# instead of `any_admin_router` in `api/admin/__init__.py`. The staffing test
# then answers 403 — a module admin who cannot name their own module's
# analysts is not an administrator of it.


def test_a_module_admin_still_reaches_the_users_screen(consent_admin):
    """Staffing is the one admin surface below the system tier.

    Somebody has to be able to name their own module's people, and
    `_must_administer` is what stops them naming anyone else's — see the
    test two below for that half.
    """
    assert consent_admin.get("/api/admin/users").status_code == 200


def test_an_irb_review_admin_still_reaches_irb_reviews_own_content(irb_admin):
    """The module-owned router is untouched by the split.

    The audit trail used to be witnessed here and moved to
    `any_admin_router` when migration 0030 gave the rows a scope — WHO may
    open it stopped being the question. What a caller sees through it is
    `tests/auth/test_audit_scope_visibility.py`.
    """
    assert irb_admin.get("/api/admin/kb/documents").status_code == 200
    assert irb_admin.get("/api/admin/documents/removed").status_code == 200


def test_a_consent_only_admin_still_cannot_staff_irb_review(
    consent_admin, seeded_users
):
    """`_must_administer`, unchanged: reaching the screen is not the same as
    being allowed to write on it."""
    resp = consent_admin.put(
        f"/api/admin/users/{seeded_users['vendor']}/modules/irb_review",
        json={"role": "admin"},
    )
    assert resp.status_code == 403


# --- the waterfall, and what it does to 404-vs-403 ---------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/kb/documents",
        "/api/admin/documents/removed",
        "/api/admin/learning/candidates",
    ],
)
def test_a_system_admin_reaches_a_module_they_hold_no_role_in(system_admin, path):
    """404 hides a module from someone with no role in it. It must not hide
    one from the person who administers the install.

    The rule protects a fact about what an institution bought from people who
    should not learn it; the system admin is not one of those people, and a
    404 here would be their own install lying to them. This caller's
    `module_roles` is empty, so a 200 can only come from the waterfall in
    `AuthUser.is_module_admin`.

    Mutation: remove `self.is_system_admin or` from `AuthUser.has_module` (or
    from `is_module_admin`). Each path answers 404 (or 403).
    """
    assert system_admin.get(path).status_code == 200, path


def test_a_consent_only_admin_still_gets_the_404(consent_admin):
    """The rule itself, still in force for everyone below the tier — so the
    three 200s above are the waterfall and not a deleted gate.

    Not the audit trail any more: that surface admits any admin and filters
    the rows, so a Consent-only admin gets a 200 there and sees Consent's
    events. The 404 rule is about modules, and it still applies to the
    routers that genuinely serve one module's content.
    """
    assert consent_admin.get("/api/admin/kb/documents").status_code == 404
    assert consent_admin.get("/api/admin/kb/documents").status_code == 404
    assert consent_admin.get("/api/admin/documents/removed").status_code == 404


def test_a_system_admin_may_staff_a_module_they_hold_no_role_in(
    system_admin, seeded_users
):
    """The waterfall reaches inside route bodies too, not just the gates.

    `_must_administer` asks `is_module_admin` directly. If the waterfall had
    been written into the two gate factories instead of into `AuthUser`, this
    would 403 — the install's administrator unable to appoint an
    administrator for a module whose last one left, which is exactly the
    situation the tier is for.
    """
    resp = system_admin.put(
        f"/api/admin/users/{seeded_users['vendor']}/modules/consent",
        json={"role": "admin"},
    )
    assert resp.status_code == 200, resp.text


def test_the_mock_idp_directory_is_unreachable_under_a_real_provider(system_admin):
    """The self-escalation leg of the original report, and why it is shut.

    Minting a directory user in an `irb_review:admin` group would grant
    module roles by way of `map_groups`. It is 404 even for a system admin —
    not because of any tier, but because `_require_mock_provider` refuses
    whenever `active_provider()` is not the mock, and an install without
    `MOCK_IDP_ENABLED` falls back to `local`. Asserted for the strongest
    caller in the system precisely so the answer cannot be mistaken for a
    permissions one.
    """
    assert system_admin.get("/api/admin/mock-idp/users").status_code == 404


# --- /settings/auth: the fields that decide who someone IS --------------------
#
# The third escalation on `is_install_admin`. Identity is keyed on the OIDC
# `sub` alone (`api/auth.py::_provision_from_identity`,
# `auth/dependency.py::_get_or_create_user`), so whoever can repoint
# `oidc_issuer` / `oidc_client_id` / `provider` at a directory they control can
# assert any `sub` in the install and arrive as that person. That is strictly
# more than the group-map escalation: it grants every role at once.
#
# It was patched on 2026-09-04 with `_authorize_identity_change`, gated on
# "admin of every module `installed_modules()` reports" — a stand-in for a
# tier that did not exist. The stand-in was wrong in both directions: on the
# single-module install every institution actually runs, it was satisfied by
# the module's own admin, i.e. by the very person it meant to exclude. The
# gate is now the system tier and `installed_modules()` is gone.
#
# Every refusal below also asserts the stored settings did not move: a check
# that raised AFTER `set_group` would answer 403 and repoint the IdP anyway.

ISSUER = "https://idp.attacker.test"

IRB_ADMIN_GROUP = {"irb-directors": "irb_review:admin"}


def _auth_body(**overrides) -> dict:
    body = {"mode": "authentik_bundled", "provider": "mock", "group_map": {}}
    body.update(overrides)
    return body


def _stored_auth():
    from settings.store import SettingsGroup, get_group

    return get_group(SettingsGroup.AUTH)


def test_an_admin_of_every_module_cannot_repoint_the_idp(both_modules_admin):
    """The escalation, against the strongest non-system caller there is.

    The old gate — admin of every installed module — let this caller through,
    and on a one-module install it let a single module's admin through. This
    is the test the previous version of this file could not have written,
    because under the old meaning it would have been asserting that admin of
    everything is not admin of everything.

    Mutation: restore `_authorize_identity_change` to the `installed_modules()`
    comprehension, or delete the router's `require_system_admin`. Answers 200.
    """
    before = _stored_auth().oidc_issuer
    resp = both_modules_admin.put(
        "/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER)
    )
    assert resp.status_code == 403
    assert _stored_auth().oidc_issuer == before, "a refused write must change nothing"


def test_a_system_admin_may_repoint_the_idp(system_admin):
    """The other direction: an institution must be able to point its own
    install at its own IdP without calling the vendor. Without this, refusing
    every identity change unconditionally would pass every refusal here."""
    resp = system_admin.put(
        "/api/admin/settings/auth", json=_auth_body(oidc_issuer=ISSUER)
    )
    assert resp.status_code == 200, resp.text
    assert _stored_auth().oidc_issuer == ISSUER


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
def test_every_identity_field_is_still_gated_not_just_the_issuer(
    system_admin, field, value
):
    """`IDENTITY_FIELDS` is derived from `AuthSettings` rather than listed by
    hand, so a field added tomorrow is gated by default. That derivation is
    still load-bearing even though the router gate now stands in front of it:
    the router's dependency list is one edit away from being loosened for a
    reason that has nothing to do with identity, and this check is the rule
    stated where the fields are.

    Asserted from the allowed direction, because the refusing direction can no
    longer distinguish the two gates — a module admin is refused by the router
    before `_authorize_identity_change` runs. What this pins is that a system
    admin may write every one of them, so the derived set has not silently
    started refusing its own tier.

    `oidc_client_secret` is sent as a real value, not "********" — the mask
    means "leave unchanged" (`_merge_secrets`), so submitting it would test
    nothing.

    Mutation: make `_authorize_identity_change` refuse unconditionally (or
    invert its check). Every case here answers 403.
    """
    resp = system_admin.put("/api/admin/settings/auth", json=_auth_body(**{field: value}))
    assert resp.status_code == 200, f"{field}: {resp.text}"


def test_an_unchanged_identity_field_is_not_a_change(system_admin):
    """The admin screen GETs the whole group and PUTs it back, so every write
    carries every field. `_identity_fields_changed` compares rather than
    detecting presence, which is what lets a group-map-only edit through.

    Mutation: drop the `!=` comparison and refuse whenever an identity field
    is non-default.
    """
    resp = system_admin.put(
        "/api/admin/settings/auth",
        json=_auth_body(group_map={"consent-leads": "consent:admin"}),
    )
    assert resp.status_code == 200, resp.text
    assert _stored_auth().group_map == {"consent-leads": "consent:admin"}


# --- /settings/auth: group_map, the field that hands out module roles --------
#
# `AuthSettings.group_map` is the table `auth.mapping.apply_group_map` obeys,
# so writing it grants module roles wholesale — and since the bearer path
# applies the map, the writer holds the role they just granted themselves on
# their NEXT REQUEST, not their next login. `_authorize_group_map_change`
# gates it per module.
#
# The router now refuses a module admin before either field gate runs, which
# makes the per-module check unreachable from outside today. It stays, and is
# tested from the direction that is still reachable, for the reason recorded
# in `settings.py`: the router's list is not the place that rule lives.


def test_a_system_admin_may_map_a_group_to_any_module(system_admin):
    """Per-module authority, satisfied for every module by the waterfall.

    Mutation: make `_authorize_group_map_change` read `module_roles` directly
    instead of `is_module_admin`. A system admin holds none, so this 403s and
    the install's administrator cannot configure its directory.
    """
    resp = system_admin.put(
        "/api/admin/settings/auth", json=_auth_body(group_map=IRB_ADMIN_GROUP)
    )
    assert resp.status_code == 200, resp.text
    assert _stored_auth().group_map == IRB_ADMIN_GROUP


def test_the_group_map_gate_is_still_per_module_at_the_function(seeded_users):
    """The unit the router now hides, asserted where it still lives.

    A module admin cannot reach `PUT /settings/auth` at all, so the only
    honest way to hold `_authorize_group_map_change`'s per-module rule is to
    call it. Without this the function could be reduced to `pass` and every
    HTTP test in this file would still be green — which is precisely how a
    check that once mattered becomes decoration.

    Mutation: delete the `is_module_admin` condition from
    `_authorize_group_map_change`. The first assertion stops raising.
    """
    from fastapi import HTTPException

    from api.admin.settings import _authorize_group_map_change
    from auth.dependency import AuthUser
    from settings.models import AuthSettings

    consent_admin = AuthUser(
        id=seeded_users["admin"],
        subject_id="test:consent",
        email="consent@example.test",
        module_roles=CONSENT_ONLY,
    )
    before = AuthSettings(group_map={})
    into_irb = AuthSettings(group_map=IRB_ADMIN_GROUP)
    into_consent = AuthSettings(group_map={"consent-leads": "consent:admin"})

    with pytest.raises(HTTPException) as caught:
        _authorize_group_map_change(before, into_irb, consent_admin)
    assert caught.value.status_code == 403
    assert "irb_review" in caught.value.detail

    # Their own module is theirs to map — otherwise "refuse everything" would
    # pass the assertion above.
    _authorize_group_map_change(before, into_consent, consent_admin)


# --- the other half of the same attack: the key it needs ---------------------


def test_the_users_list_does_not_hand_out_a_federated_subject_id(
    consent_admin, seeded_users
):
    """`sub` is the whole of how identity is established, so publishing every
    user's to every admin is publishing the value an IdP swap needs to aim at
    a specific person. Nothing read it, so removing it costs nothing.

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


def test_the_system_admin_list_does_not_hand_one_out_either(system_admin):
    """The same rule on the endpoint where it matters most: this list names
    the highest-value accounts on the install, so a `subject_id` here would
    hand an attacker both the target and the key.

    Mutation: add `subject_id` to `SystemAdminOut` and populate it.
    """
    resp = system_admin.get("/api/admin/system-admins")
    assert resp.status_code == 200
    assert all("subject_id" not in row for row in resp.json())
