"""GET/PUT for each runtime-config group.

Read paths mask secret fields with "********" so the browser never sees a
stored credential. Write paths interpret secret fields that come back as
"********" (or empty string) as "leave unchanged" — that's how a form can
edit non-secret fields without re-entering the password.

All writes flow through src/settings/store.set_group, which emits
`settings.changed` audit events with field-name deltas only.

Governance note (auth): PUT /settings/auth has TWO gates on top of the
router's system-admin one, because the group holds two different kinds of
power and neither gate implies the other.  The router gate makes both
academic for a module admin today — they cannot reach this endpoint at all —
and both stay because neither is the router's to state: `group_map` is per
module, and a system admin passing `_authorize_group_map_change` by way of
`is_module_admin`'s waterfall is a fact about the tier, not about the route.

**``group_map`` is a standing grant**, not configuration:
`auth.mapping.apply_group_map` turns it into `user_module_roles` rows on every
federated login and — since 2026-09-04 — on every bearer request.  Writing it
therefore hands out module roles wholesale, and an install-wide gate would let
an admin of ANY module map a group they hold to ``irb_review:admin`` and hold
IRB Review admin on their next request.  (`require_install_admin` was that
gate; it is gone.)  So the field is gated per module:
:func:`_authorize_group_map_change` asks for admin of each module whose access
the change touches, and of no others.

**Everything else in the group decides who someone IS.**  Identity is keyed on
the OIDC ``sub`` alone (`api/auth.py::_provision_from_identity`,
`auth/dependency.py::_get_or_create_user`), so an admin who can repoint
``oidc_issuer`` / ``oidc_client_id`` / ``provider`` at a directory they control
can mint a token carrying any ``sub`` they like and BE that person, with every
role that person holds.  Until 2026-09-04 that was install-wide, which made it
the third escalation riding on "admin of ANY module" — after the audit trail
and the group map — and the largest: configuring the IdP is equivalent to
granting every role in the install at once.

So the principle, stated once and implemented in
:func:`_authorize_identity_change`: **anything that can change who someone is,
or how identity is established, needs authority over the whole install** — a
`system_admins` row, not admin of a module, and deliberately not the vendor
tier: an institution must be able to point its own install at its own IdP
without calling us.  Between 2026-09-04 and this change the gate asked for
admin of every module `installed_modules()` reported, which was a stand-in
for a tier that did not exist; on the single-module install every institution
runs today that stand-in was satisfied by exactly the person it meant to
exclude.

The two gates COMPOSE — both run, neither substitutes for the other.  A
system admin may edit the issuer *and* map a group to any module.  A module
admin reaches neither, because the router refuses them first.  Collapsing the
two into one would re-open one of the holes the day a module admin is let
back onto this endpoint, so `tests/auth/test_system_admin_scope.py` pins each
direction separately.

Governance note (audit trail): changes made here are recorded as
``settings.changed``, which `audit/scope.py` scopes to ``install`` — readable
by the system administrator who made the change, and by nobody below that
tier.  Nothing here is reachable without that tier anyway, so the two now
agree; before migration 0030 the whole trail belonged to IRB Review and they
did not, which is what ``OPEN-AUDIT-SCOPE`` recorded.

The residue, stated so it is not rediscovered as a bug (product owner,
2026-09-04): a module admin cannot see that somebody changed the LLM model
their reviews run on.  ``llm.*`` is install-scoped because the same gateway
serves branding vision calls.  If that becomes a real complaint the fix is a
third scope (install-config vs install-identity), not a widening of this one.

Governance note (telemetry): PUT /settings/telemetry accepts ONLY
``export_enabled``.  Consent fields (``data_rights_consent``,
``consent_recorded_by``, ``consent_recorded_at``, ``consent_clause_version``)
are settable exclusively via POST /api/admin/signal/consent, which writes the
required ``signal.consent_recorded`` audit event.  ``instance_id`` is written
only by ``telemetry.instance.get_instance_id`` on first call.  Requests that
include any of these protected fields are rejected with 422 (Pydantic
``extra="forbid"``).
"""

from __future__ import annotations

from typing import Annotated, TypeVar

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from auth.dependency import AuthUser, get_current_user, require_system_admin
from auth.roles import Module, ModuleRole
from settings.models import (
    AuthSettings,
    FeedbackSettings,
    KBSettings,
    LearningSettings,
    LLMSettings,
    RetentionSettings,
    StorageSettings,
    TelemetrySettings,
)
from settings.store import (
    SECRET_FIELDS,
    SettingsGroup,
    get_group,
    get_group_for_api,
    set_group,
)

router = APIRouter(
    prefix="/settings",
    dependencies=[Depends(require_system_admin())],
)


#: Generic so the merge preserves the model type it was handed. It used to
#: return a bare ``BaseModel``, which is why every caller followed it with an
#: ``assert isinstance(...)`` to narrow back — and an `assert` is not a check:
#: `python -O` strips it, and in `put_auth_settings` what it guarded was the
#: object two authorization gates read their fields off. Typing the function
#: honestly removes the need for the narrowing rather than making the
#: narrowing louder.
_ModelT = TypeVar("_ModelT", bound=BaseModel)


def _merge_secrets(incoming: _ModelT, existing: BaseModel) -> _ModelT:
    """Replace "********" or empty secret fields on `incoming` with the
    stored value from `existing`. Returns a new model instance."""
    patch: dict[str, object] = {}
    for field in SECRET_FIELDS:
        if field not in type(incoming).model_fields:
            continue
        in_value = getattr(incoming, field, None)
        if in_value in (None, "", "********"):
            patch[field] = getattr(existing, field, None)
    if not patch:
        return incoming
    return incoming.model_copy(update=patch)


def _module_of(target: str | None) -> Module | None:
    """The module half of a ``"module:role"`` group-map target.

    ``None`` when the target names nothing `auth.mapping.map_groups` would
    act on — that function skips a target with no colon, an unknown module or
    an unknown role, so an entry it ignores confers no access and needs no
    permission to write. Parsed here exactly the way `map_groups` parses it,
    for the obvious reason: a target this function called meaningless while
    `map_groups` acted on it would be an unguarded grant.
    """
    if not target or ":" not in target:
        return None
    raw_module, raw_role = target.split(":", 1)
    try:
        module = Module(raw_module)
        ModuleRole(raw_role)
    except ValueError:
        return None
    return module


def _modules_touched_by(
    existing: AuthSettings, incoming: AuthSettings
) -> set[Module]:
    """Every module whose access changes if `incoming`'s map replaces
    `existing`'s.

    Both sides of each differing entry count, which is what makes this
    symmetric: adding ``"x" -> "irb_review:admin"`` grants IRB Review roles
    and *removing* it revokes them, and a check that only read the incoming
    map would let a Consent-only admin quietly delete IRB Review's entire
    mapping. An entry present and identical on both sides is not a change and
    is not checked — that is what lets the admin screen GET the whole group
    and PUT it back while editing only the issuer.
    """
    touched: set[Module] = set()
    for group in set(existing.group_map) | set(incoming.group_map):
        before = existing.group_map.get(group)
        after = incoming.group_map.get(group)
        if before == after:
            continue
        for module in (_module_of(before), _module_of(after)):
            if module is not None:
                touched.add(module)
    return touched


def _authorize_group_map_change(
    existing: AuthSettings, incoming: AuthSettings, current_user: AuthUser
) -> None:
    """Writing the group map is granting module roles, so ask for the same
    thing granting one directly asks for.

    `api/admin/users.py::_must_administer` refuses a Consent-only admin the
    small privilege of naming one IRB Review analyst. Writing
    ``group_map["some-group"] = "irb_review:admin"`` is the larger version of
    the same act — it names every present and future member of a directory
    group — and until 2026-09-04 it sat behind nothing but
    :func:`require_system_admin`. Worse, it is self-serving: the writer
    picks a group they are already in, and `apply_group_map` runs on their
    very next request.

    403 rather than 404, for `_must_administer`'s reason: the caller is an
    admin here and reached the endpoint legitimately; they are simply not an
    admin of the module they are trying to hand out.
    """
    for module in sorted(_modules_touched_by(existing, incoming)):
        if not current_user.is_module_admin(module):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Admin of {module.value} required to change the group "
                    f"map for it"
                ),
            )


#: Every field on `AuthSettings` except the one with its own rule. Derived
#: from the model rather than listed by hand, so a field added to
#: `AuthSettings` tomorrow is gated by default and someone has to argue it out
#: of the set — the opposite of the failure that produced this gate, where
#: three identity-bearing fields sat install-wide because nobody enumerated
#: them. ``group_map`` is excluded because it is not identity: it is a grant,
#: gated per module by :func:`_authorize_group_map_change` just below.
IDENTITY_FIELDS: frozenset[str] = frozenset(AuthSettings.model_fields) - {"group_map"}


def _auth_group() -> AuthSettings:
    """`get_group`'s union, narrowed by a real check.

    This replaced ``assert isinstance(existing, AuthSettings)``. Under
    ``python -O`` an `assert` is not compiled at all, and what this one
    guarded is the object both authorization gates below read their fields
    off: a wrong type would surface as an `AttributeError` somewhere inside a
    permission check rather than as a refusal before it. `RuntimeError`
    because it is a broken store, not a bad request — there is no input that
    should produce it and nothing the caller could send differently.
    """
    cfg = get_group(SettingsGroup.AUTH)
    if not isinstance(cfg, AuthSettings):
        raise RuntimeError(
            f"settings group AUTH returned {type(cfg).__name__}, not AuthSettings"
        )
    return cfg


def _identity_fields_changed(
    existing: AuthSettings, incoming: AuthSettings
) -> list[str]:
    """Which identity-bearing fields this write actually moves.

    Compared field by field, for `_modules_touched_by`'s reason: the admin
    screen GETs the whole group and PUTs it back, so a write that changes only
    the group map arrives carrying every other field unchanged. Refusing on
    presence rather than on change would make the group map uneditable by
    anyone who is not admin of the whole install, which is the gate below
    swallowing the narrower gate beside it.

    Secrets are compared AFTER `_merge_secrets` has resolved "********" back
    to the stored value, so re-submitting the mask is not a change. Comparing
    before it would refuse every unrelated edit the form makes.
    """
    return sorted(
        field
        for field in IDENTITY_FIELDS
        if getattr(existing, field) != getattr(incoming, field)
    )


def _authorize_identity_change(
    existing: AuthSettings, incoming: AuthSettings, current_user: AuthUser
) -> None:
    """Changing how identity is established takes the system tier.

    Identity is keyed on the OIDC ``sub`` alone, so an admin who repoints
    `oidc_issuer` at a directory they control can issue themselves a token
    bearing any ``sub`` in the install — including the IRB Review admin's —
    and arrive as that person holding every role that person holds. That is
    strictly more than the group-map escalation
    `_authorize_group_map_change` already refuses them, and it is why this
    field group is not configuration in the ordinary sense.

    **This check used to read "admin of every module `installed_modules()`
    reports", and that was a stand-in for a tier that did not exist yet.**
    It was the closest thing to "authority over the whole install" that could
    be computed from `user_module_roles`, and it was wrong in both
    directions: on a one-module install it was satisfied by the module's
    admin (the very person it meant to exclude), and its answer moved
    whenever a module gained or lost its last grant — an install-wide
    permission that changed because somebody was hired. `system_admins`
    answers the question directly, so the derivation is gone and
    `installed_modules()` with it.

    **Redundant with the router gate today, and kept anyway.** Every route in
    this file already asks `require_system_admin`, so nothing that reaches
    here can fail this check. It stays for the reason the audit router
    declares its gate twice: the router's list is one edit away from being
    loosened for a reason that has nothing to do with identity, and this is
    the rule stated where the fields are, in the file that will still be read
    when that edit is proposed.

    403, not 404, and the refusal says which tier is missing.
    `require_module_admin` hides a module's existence behind 404 from someone
    with no role in it; there is no comparable secret here — the caller is an
    administrator of this install's Users screen and can already see who
    holds what. An unexplained refusal would just mean an administrator
    cannot tell whose help they need.
    """
    changed = _identity_fields_changed(existing, incoming)
    if not changed:
        return
    if not current_user.is_system_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Changing how identity is established ("
                + ", ".join(changed)
                + ") requires a system administrator"
            ),
        )


@router.get("/auth", response_model=dict)
def get_auth_settings() -> dict:
    """Read is install-wide; only *changing* `group_map` is module-gated.

    Seeing which directory groups mean what grants nobody anything, and an
    admin who cannot see the current map cannot round-trip the form to edit
    the issuer beside it.
    """
    return get_group_for_api(SettingsGroup.AUTH)


@router.put("/auth", response_model=dict)
def put_auth_settings(
    body: AuthSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> dict:
    """Write the auth group, behind two gates that both have to pass.

    `_authorize_identity_change` asks for the system tier for the fields that
    decide who someone is; `_authorize_group_map_change` asks for admin of
    each module whose roles the map hands out. Neither implies the other —
    see this module's docstring — and both run, in that order, so the broader
    refusal is the one a caller sees first.

    Nothing is written if either refuses: both checks run before `set_group`,
    so a request mixing something the caller may change with something they
    may not is refused whole rather than half-applied.
    """
    existing = _auth_group()
    merged = _merge_secrets(body, existing)
    _authorize_identity_change(existing, merged, current_user)
    _authorize_group_map_change(existing, merged, current_user)
    set_group(SettingsGroup.AUTH, merged, user_id=current_user.id)
    return get_group_for_api(SettingsGroup.AUTH)


@router.get("/storage", response_model=dict)
def get_storage_settings() -> dict:
    return get_group_for_api(SettingsGroup.STORAGE)


@router.put("/storage", response_model=dict)
def put_storage_settings(
    body: StorageSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> dict:
    existing = get_group(SettingsGroup.STORAGE)
    merged = _merge_secrets(body, existing)
    set_group(SettingsGroup.STORAGE, merged, user_id=current_user.id)
    return get_group_for_api(SettingsGroup.STORAGE)


@router.get("/llm", response_model=LLMSettings)
def get_llm_settings() -> LLMSettings:
    cfg = get_group(SettingsGroup.LLM)
    assert isinstance(cfg, LLMSettings)
    return cfg


@router.put("/llm", response_model=LLMSettings)
def put_llm_settings(
    body: LLMSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> LLMSettings:
    set_group(SettingsGroup.LLM, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.LLM)
    assert isinstance(cfg, LLMSettings)
    return cfg


@router.get("/retention", response_model=RetentionSettings)
def get_retention_settings() -> RetentionSettings:
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)
    return cfg


@router.put("/retention", response_model=RetentionSettings)
def put_retention_settings(
    body: RetentionSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> RetentionSettings:
    # The model itself enforces ge=1095 — Pydantic rejects shorter windows
    # at request validation time, returning 422.
    set_group(SettingsGroup.RETENTION, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.RETENTION)
    assert isinstance(cfg, RetentionSettings)
    return cfg


class TelemetryExportToggle(BaseModel):
    """Narrow write model for PUT /settings/telemetry.

    Only ``export_enabled`` may be set here.  Consent fields and
    ``instance_id`` are governed by their own dedicated endpoints and are
    explicitly excluded; any request body that includes them is rejected with
    422 by Pydantic's ``extra="forbid"`` policy.
    """

    model_config = ConfigDict(extra="forbid")

    export_enabled: bool


@router.get("/telemetry", response_model=TelemetrySettings)
def get_telemetry_settings() -> TelemetrySettings:
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    return cfg


@router.put("/telemetry", response_model=TelemetrySettings)
def put_telemetry_settings(
    body: TelemetryExportToggle,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> TelemetrySettings:
    """Toggle ``export_enabled`` only.

    Consent fields are set exclusively via POST /api/admin/signal/consent.
    ``instance_id`` is written only by ``telemetry.instance.get_instance_id``.
    """
    cfg = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(cfg, TelemetrySettings)
    updated = cfg.model_copy(update={"export_enabled": body.export_enabled})
    set_group(SettingsGroup.TELEMETRY, updated, user_id=current_user.id)
    result = get_group(SettingsGroup.TELEMETRY)
    assert isinstance(result, TelemetrySettings)
    return result

# --- Analyst feedback: dictation, and the steer cap -------------------------
#
# This group had no endpoint at all, which made both of its settings
# unreachable from the UI:
#
#   * `dictation_enabled` defaults off (SME ask 5.2 Q3 — the right default),
#     but with nothing to turn it on, dictation was off permanently. An
#     installed speech pack could never be used.
#   * `max_steer_rounds` was supposed to be admin-liftable: ask 4.1 settled on
#     a hard cap of 5 "that the institution can reverse and make unlimited in
#     the admin panel". The cap shipped; the panel did not.


@router.get("/feedback", response_model=FeedbackSettings)
def get_feedback_settings() -> FeedbackSettings:
    cfg = get_group(SettingsGroup.FEEDBACK)
    assert isinstance(cfg, FeedbackSettings)
    return cfg


@router.put("/feedback", response_model=FeedbackSettings)
def put_feedback_settings(
    body: FeedbackSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> FeedbackSettings:
    # The model enforces the ceiling (0 = unlimited, else <= 5), so a request
    # asking for 12 rounds is a 422 rather than a silent clamp.
    set_group(SettingsGroup.FEEDBACK, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.FEEDBACK)
    assert isinstance(cfg, FeedbackSettings)
    return cfg


# --- Knowledge base: the switch that decides whether it is ever consulted ----
#
# Same shape of omission the feedback group had. Every field here defaults
# off — `enabled`, `retrieval_enabled`, and an empty `stages_enabled` — which
# is the right default for injecting one institution's practice into another's
# review. But with no endpoint, "off by default" was "off permanently": an
# admin could upload an SOP, watch it parse, chunk and embed, and
# `kb.retrieve` would still return [] on every check.
#
# Validation lives on KBSettings, not here, so `set_group` is held to the same
# rule — see settings.models.KBSettings._stages_must_be_retrievable.


@router.get("/kb", response_model=KBSettings)
def get_kb_settings() -> KBSettings:
    cfg = get_group(SettingsGroup.KB)
    assert isinstance(cfg, KBSettings)
    return cfg


@router.put("/kb", response_model=KBSettings)
def put_kb_settings(
    body: KBSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> KBSettings:
    set_group(SettingsGroup.KB, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.KB)
    assert isinstance(cfg, KBSettings)
    return cfg


# --- Learning loop: whether analyst corrections are collected at all --------
#
# SME ask 4.2 (2026-08-15) declined the loop and it was hard-gated off in
# source, deliberately below this layer. The SME reversed that on 2026-09-14
# ("this should affect the BEHAVIOR of the system. They need an easy way to
# see what was done and how it will be integrated"), so the switch is now a
# setting — still off by default, and a system administrator's like every
# other group here. Curating what is taught stays with the IRB module admin on
# the Calibration screen; this only decides whether candidates are collected.
# Both decisions are recorded verbatim in `learning/policy.py`.


@router.get("/learning", response_model=LearningSettings)
def get_learning_settings() -> LearningSettings:
    cfg = get_group(SettingsGroup.LEARNING)
    assert isinstance(cfg, LearningSettings)
    return cfg


@router.put("/learning", response_model=LearningSettings)
def put_learning_settings(
    body: LearningSettings,
    current_user: Annotated[AuthUser, Depends(get_current_user)],
) -> LearningSettings:
    set_group(SettingsGroup.LEARNING, body, user_id=current_user.id)
    cfg = get_group(SettingsGroup.LEARNING)
    assert isinstance(cfg, LearningSettings)
    return cfg
