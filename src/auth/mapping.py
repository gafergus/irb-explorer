"""groups -> {Module: ModuleRole}, outside every provider.

Written once and reused by all of them. This is the half of federated login
that is genuinely ours: a provider's job ends at producing an
`ExternalIdentity`, and what an institution's group names mean is an
institution's decision, edited by an admin.

`map_groups` decides what the claims MEAN; `apply_group_map` writes that
decision to `user_module_roles`. They are separate because the first is a
pure function worth testing on its own, and because until 2026-09-04 only
one of the two places a user row can be provisioned called either.
"""

from __future__ import annotations

import logging

from sqlalchemy.orm import Session

from auth.roles import (
    LastAdminError,
    Module,
    ModuleRole,
    grant_module_role,
)

log = logging.getLogger(__name__)

#: Admin beats analyst. Without an explicit precedence, a person in both
#: groups gets whichever their IdP happened to list last.
_PRECEDENCE = {ModuleRole.ANALYST: 0, ModuleRole.ADMIN: 1}


def map_groups(groups: list[str]) -> dict[Module, ModuleRole]:
    from settings.store import SettingsGroup, get_group

    cfg = get_group(SettingsGroup.AUTH)
    table = cfg.group_map
    out: dict[Module, ModuleRole] = {}
    for group in groups:
        target = table.get(group)
        if not target or ":" not in target:
            continue
        raw_module, raw_role = target.split(":", 1)
        try:
            module, role = Module(raw_module), ModuleRole(raw_role)
        except ValueError:
            continue
        held = out.get(module)
        if held is None or _PRECEDENCE[role] > _PRECEDENCE[held]:
            out[module] = role
    return out


def apply_group_map(
    user_id: str, groups: list[str], session: Session, *, source: str = "idp"
) -> None:
    """Write what the directory's groups mean onto one person's module roles.

    **Called from both provisioning paths, which is the whole point.** A user
    row can first appear in two places — `api.auth._provision_from_identity`
    (the `/api/auth/callback` round trip) and `auth.dependency.
    _get_or_create_user` (the `Authorization: Bearer` path) — and until
    2026-09-04 only the first applied the group map. design.md §16.5 says a
    federated login is a second way to change someone's role; under the
    `oidc` provider that was true only if the client happened to walk the
    callback, and a bearer client that never does would have kept whatever
    role it was first given no matter what the institution's directory said.
    It failed closed — no privilege was ever gained from a stale map, only
    kept — but "the directory is authoritative" was a claim about one door.

    `grant_module_role` is silent when the claims agree with the role already
    held, so calling this on every bearer request costs one SELECT per mapped
    module and writes nothing. That is why it is safe to put on a per-request
    path at all.

    **An empty map revokes nothing**, here as everywhere: `map_groups`
    returning `{}` means "these claims say nothing about roles", not "this
    person has no roles". A local account has no group directory and would
    otherwise be stripped on every sign-in.

    A group edit that would demote a module's last administrator is refused
    by `grant_module_role` (which audits the refusal as
    `auth.module_role_lockout_refused`) and caught here: a directory change
    must not fail someone's login, only fail to demote them.
    """
    for module, role in map_groups(groups).items():
        try:
            grant_module_role(user_id, module, role, session=session, source=source)
        except LastAdminError:
            log.warning(
                "directory claims for user %s would demote the last admin of "
                "%s; keeping their existing role instead",
                user_id,
                module.value,
            )


__all__ = ["map_groups", "apply_group_map"]
