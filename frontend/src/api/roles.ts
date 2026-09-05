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
import {
  isAnyModuleAdmin,
  isSystemAdmin,
  type Module,
  type ModuleRole,
} from "./admin";

export type { Module, ModuleRole };

/** Display labels for the two modules — for the screens that talk about a
 *  module the caller does not necessarily have: the Users panel grants roles
 *  per module, and a role may be held in a module that is switched off.
 *
 *  NOT a nav source, and no longer the basis of one. `Module`'s two values are
 *  the list of what can be *granted*; what this install actually RUNS comes
 *  from `GET /api/modules` (`@/api/modules`), because entitlement is a fact
 *  the frontend cannot know. */
export const MODULE_LABELS: Record<Module, string> = {
  irb_review: "IRB Review",
  consent: "Consent",
};

/*
 * `MODULE_ROUTES` and `navItemsForModules` used to live here, and building nav
 * from them was a client-side answer to a server question. They mapped each
 * module to a console path and filtered by the caller's `module_roles`, which
 * knew nothing about entitlement: an analyst holding a role in a module the
 * institution had switched off was offered a link to a route that 404s. Since
 * `app.py` mounts only what is switched on, that gap widened rather than
 * closed.
 *
 * Nav is now `GET /api/modules` — the descriptor's own `nav` entries, narrowed
 * to the modules this caller may enter — so there is one list, on the side
 * that owns it. See `@/api/modules` and `AppShell.useNav`.
 */

/** This session's role in `module`, or `null` if it has none (not a member,
 *  or `/auth/me` hasn't resolved yet). */
export function useModuleRole(module: Module): ModuleRole | null {
  const { data } = useCurrentUser();
  return data?.module_roles?.[module] ?? null;
}

/** Administrator of the whole install — the install-wide surfaces' question
 *  (`require_system_admin` on the server). `false` while `/auth/me` is
 *  still loading or failed, which is also the fail-closed answer: a screen
 *  gated on this gets a moment of "not admin", never a moment of "admin". */
export function useIsSystemAdmin(): boolean {
  const { data } = useCurrentUser();
  return data ? isSystemAdmin(data) : false;
}

/** Admin of *something*, system admins included — whether the admin panel
 *  opens at all (`require_any_module_admin` on the server, which gates the
 *  Users screen inside it). Same fail-closed default as above.
 *
 *  Two hooks rather than one because they answer different questions and the
 *  single hook that used to stand for both answered the wrong one: it was
 *  named for the install and computed from module roles. */
export function useIsAnyModuleAdmin(): boolean {
  const { data } = useCurrentUser();
  return data ? isAnyModuleAdmin(data) : false;
}
