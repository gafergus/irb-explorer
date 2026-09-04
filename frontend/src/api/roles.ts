/**
 * The two vocabulary types the component layer is allowed to know about, and
 * the two hooks that answer "what can this session do" from them.
 *
 * `Module` and `ModuleRole` already exist in `./admin.ts` (the hand-typed
 * mirror of `/api/admin/*`, kept until `npm run gen:api` picks up
 * `AuthUser.module_roles`) — re-exported here rather than redeclared, so
 * there is exactly one definition of each union for the compiler to check
 * component props against.
 *
 * Both hooks derive from `useCurrentUser()` (`@/hooks/useAdmin`), which is
 * the one place that calls `GET /api/auth/me`. Neither issues its own
 * request: a page that renders three of these should cost one fetch, not
 * three, and TanStack Query already dedupes `["auth", "me"]` for that reason
 * — these just read the same cached result differently.
 */

import { useCurrentUser } from "@/hooks/useAdmin";
import { isInstallAdmin, type Module, type ModuleRole } from "./admin";

export type { Module, ModuleRole };

/** Display labels for the two modules. Not a second list of "which modules
 *  exist" — `Module` is that list, and this only supplies the string a human
 *  reads for each of its two values. Nav itself is built from the caller's
 *  `module_roles`, never from this map's keys. */
export const MODULE_LABELS: Record<Module, string> = {
  irb_review: "IRB Review",
  consent: "Consent",
};

/** Where each module's console lives, for the two places (`AppShell`,
 *  `LandingPage`) that turn `module_roles` into a link. A module missing
 *  here (Consent, in this branch — no frontend surface exists yet) is
 *  simply not linked, rather than linked to a page that doesn't exist. This
 *  is *not* a second "which modules exist" list: `Module`'s two values are
 *  that list, and a caller holding a role in a module absent from this map
 *  still has it — nav just has nowhere to send them yet. */
export const MODULE_ROUTES: Partial<Record<Module, string>> = {
  irb_review: "/studies",
};

export interface NavItem {
  module: Module;
  to: string;
  label: string;
}

/**
 * The module-scoped half of nav, as data: one item per module the caller
 * holds *any* role in, resolved against `routes` (defaults to the real
 * `MODULE_ROUTES`, but callers may pass a synthetic map — see
 * `components/__tests__/AppShell.test.tsx`'s `useNav` block — so the "is
 * this genuinely driven by module_roles, not a hardcoded list" property is
 * provable independent of which modules currently ship a page).
 *
 * Deliberately does not know about "Documentation" or "Administration" —
 * those are install-wide, not module-scoped, and stay the caller's problem
 * (`AppShell`, `LandingPage`'s `ConsoleNav`).
 */
export function navItemsForModules(
  moduleRoles: Partial<Record<Module, ModuleRole>> | undefined,
  routes: Partial<Record<Module, string>> = MODULE_ROUTES,
): NavItem[] {
  const modules = Object.keys(moduleRoles ?? {}) as Module[];
  const items: NavItem[] = [];
  for (const module of modules) {
    const to = routes[module];
    if (to) items.push({ module, to, label: MODULE_LABELS[module] });
  }
  return items;
}

/** This session's role in `module`, or `null` if it has none (not a member,
 *  or `/auth/me` hasn't resolved yet). */
export function useModuleRole(module: Module): ModuleRole | null {
  const { data } = useCurrentUser();
  return data?.module_roles?.[module] ?? null;
}

/** Admin of *something* — the install-wide surfaces' question
 *  (`require_install_admin` on the server). `false` while `/auth/me` is
 *  still loading or failed, which is also the fail-closed answer: a screen
 *  gated on this gets a moment of "not admin", never a moment of "admin". */
export function useIsInstallAdmin(): boolean {
  const { data } = useCurrentUser();
  return data ? isInstallAdmin(data) : false;
}
