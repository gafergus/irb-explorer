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
 * - `GET /api/admin/modules` — every module that EXISTS, from the release and
 *   from the vendor's catalog both, with `installed`, `code_present`,
 *   `enabled`, `availability` and `installable` as five separate facts — they
 *   fail independently, and a combined status is exactly what would hide
 *   which one is false. Readable by any administrator
 *   (2026-09-05, a deliberate reversal: showing an administrator the modules
 *   they have not bought is how they learn those modules exist), while every
 *   write on it stays with the system tier. Neither rule is decided here —
 *   the server gates both, and a module the institution does not have 404s at
 *   its own endpoints whatever this list says.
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

/** A module on the administrator's screen: three facts about what is true,
 *  two about what may be done. The key set is pinned by a server-side test. */
export interface ModuleState {
  id: string;
  display_name: string;
  /** Catalog copy — what the module is. Never customer data. */
  description: string;
  /** Code present, and not removed by an administrator. */
  installed: boolean;
  /**
   * Code reachable on the machine, whatever an administrator did about it.
   * Differs from `installed` on exactly one kind of row — one somebody removed
   * — and there it is the whole difference between a removal that needs the
   * pack back and one that needs a click. Without it this screen has to treat
   * both as terminal, which made Remove a one-way door out of IRB Review: its
   * code ships in the release, so there is no pack to reinstall from and the
   * only route back was the Enable button the screen had greyed out.
   */
  code_present: boolean;
  /** An entitlement row saying yes. False includes "nobody ever decided". */
  enabled: boolean;
  /**
   * `owned` once anybody decided about this module either way; `available`
   * otherwise — offered, and this institution does not have it. Driven by the
   * entitlement record rather than by code presence, because a module bundled
   * in the release is on disk at installs that never bought it.
   */
  availability: "owned" | "available";
  version: string | null;
  /** A download exists AND its checksum is pinned. Not the URL — a bit. */
  url_installable: boolean;
  /**
   * Whether a pack could be installed for this module here at all. False for a
   * catalog entry a later release will carry: it is listed so an administrator
   * learns the product exists, and both install endpoints answer 404 for it —
   * so offering "Install from file" on that row can only ever hand somebody a
   * 404 about a file that was fine.
   */
  installable: boolean;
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

/** Every module that exists. Any administrator may read it. */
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

/**
 * Remove a module: switch it off and take its code away. Its tables stay.
 *
 * There is no bundled/installed distinction here any more. The server used to
 * answer 409 for a module whose code ships in the release, and the screen hid
 * the button on the strength of it; what an administrator asks for is "stop
 * running this", and that is what happens for every module now. Whether the
 * bytes are still in the release is our detail, not theirs.
 */
export function useUninstallModule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (id: string) =>
      jsonOrThrow<ModuleChange>(
        await fetch(`/api/admin/modules/${id}`, { method: "DELETE" }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "modules"] });
      qc.invalidateQueries({ queryKey: ["modules"] });
    },
  });
}

/**
 * Install a module's code, then switch it on.
 *
 * Two doors to one endpoint pair. `file` is the offline path — an archive the
 * administrator already has — and is the only one that may be unpinned, since
 * somebody carried it here. Without a file, the pack is downloaded from the
 * catalog, which the server refuses unless the catalog pins its SHA-256.
 */
export function useInstallModule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, file }: { id: string; file?: File }) => {
      if (file) {
        const body = new FormData();
        body.append("file", file);
        return jsonOrThrow<ModuleChange>(
          await fetch(`/api/admin/modules/${id}/install-file`, {
            method: "POST",
            body,
          }),
        );
      }
      return jsonOrThrow<ModuleChange>(
        await fetch(`/api/admin/modules/${id}/install`, { method: "POST" }),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "modules"] });
      qc.invalidateQueries({ queryKey: ["modules"] });
    },
  });
}

/** Re-read the vendor's catalog, so a new module can appear without a release. */
export function useRefreshModuleCatalog() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<{ module_count: number }>(
        await fetch("/api/admin/modules/catalog/refresh", { method: "POST" }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "modules"] }),
  });
}
