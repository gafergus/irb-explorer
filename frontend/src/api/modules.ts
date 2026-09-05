/**
 * Which modules this install runs — from the server, never from a list here.
 *
 * The frontend used to hold its own answer: `MODULE_ROUTES` in `./roles.ts`
 * mapped each module to a console path, and nav was that map filtered by the
 * caller's `module_roles`. It knew nothing about entitlement, so an analyst
 * holding a role in a module the institution had switched off was offered a
 * link to a route that 404s — and, in general, a client-side list of modules
 * is a claim about access that disagrees with the server the moment either
 * changes. "Hide the tab" must never become a lie in either direction: nav
 * hidden for something the server would allow, or offered for something it
 * would refuse.
 *
 * So there are two endpoints and they answer different questions:
 *
 * - `GET /api/modules` — what THIS caller may enter, with the nav each module
 *   contributes. Everything it returns is active; a module that is absent or
 *   switched off simply is not in it.
 * - `GET /api/admin/modules` — every module the release knows about, with
 *   `installed` and `enabled` as SEPARATE facts, for the system administrator
 *   who has to tell "not deployed" from "not bought". Gated on the system
 *   tier server-side; this file does not decide that.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { readErrorDetail } from "./client";

export interface ModuleNavItem {
  label: string;
  path: string;
}

/** An active module, as the caller who may enter it sees it. */
export interface ActiveModule {
  id: string;
  display_name: string;
  nav: ModuleNavItem[];
}

/** A module on the administrator's screen: two facts, plus what may be done. */
export interface ModuleState {
  id: string;
  display_name: string;
  /** Code present — bundled in this release or installed as a pack. */
  installed: boolean;
  /** An entitlement row saying yes. False includes "nobody ever decided". */
  enabled: boolean;
  /** Ships inside the release, so its code cannot be removed from here. */
  bundled: boolean;
  version: string | null;
}

export interface ModuleChange {
  state: ModuleState;
  restart_required: boolean;
}

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new Error(readErrorDetail(body) ?? `${res.status}: ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/**
 * The modules this session may enter, with their nav entries.
 *
 * Returns `[]` while it is loading or if the request fails, which is the
 * fail-closed direction: no destinations rather than a flash of ones the
 * caller may not have.
 */
export function useModules() {
  return useQuery({
    queryKey: ["modules"],
    queryFn: async () => jsonOrThrow<ActiveModule[]>(await fetch("/api/modules")),
  });
}

/** Every module the release knows about. System administrators only. */
export function useAdminModules() {
  return useQuery({
    queryKey: ["admin", "modules"],
    queryFn: async () =>
      jsonOrThrow<ModuleState[]>(await fetch("/api/admin/modules")),
  });
}

/**
 * Switch a module on or off.
 *
 * Invalidates the caller's own module list as well as the admin one: enabling
 * a module changes what the person doing it may reach, and leaving the nav
 * query stale would show the old answer until a reload. (The ROUTES follow at
 * the next process start — `app.py` mounts once at construction — which is
 * what `restart_required` in the response is for.)
 */
export function useSetModuleEnabled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, enabled }: { id: string; enabled: boolean }) =>
      jsonOrThrow<ModuleChange>(
        await fetch(`/api/admin/modules/${id}/${enabled ? "enable" : "disable"}`, {
          method: "POST",
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "modules"] });
      qc.invalidateQueries({ queryKey: ["modules"] });
    },
  });
}
