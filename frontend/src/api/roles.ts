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
