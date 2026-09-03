"""groups -> {Module: ModuleRole}, outside every provider.

Written once and reused by all of them. This is the half of federated login
that is genuinely ours: a provider's job ends at producing an
`ExternalIdentity`, and what an institution's group names mean is an
institution's decision, edited by an admin.
"""

from __future__ import annotations

from auth.roles import Module, ModuleRole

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
