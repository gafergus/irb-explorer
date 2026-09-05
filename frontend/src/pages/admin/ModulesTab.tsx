/**
 * Admin -> Setup -> Modules.
 *
 * **Three facts, three columns.** A module runs when its code is present AND
 * an entitlement says yes; a third fact — whether this institution has the
 * module at all — is now shown beside them. All three fail independently and
 * have three different fixes: a deployment, a click, and a purchase order. One
 * combined "Active / Inactive" badge is exactly what would hide that, which is
 * why this screen refuses to compute one.
 *
 * Two further fields are read and not given columns of their own, because they
 * are about what may be DONE rather than what is true: `code_present` decides
 * whether the Code column says "Removed" or "Not installed" and whether Enable
 * is live, and `installable` decides whether the install controls appear at
 * all. Five keys, three columns; the response's key set is pinned by test.
 *
 * **Modules the institution does not have are listed on purpose.** That is a
 * reversal (2026-09-05): the list used to be system-admin-only precisely
 * because it revealed what had been bought, and the product decision is that
 * showing what has NOT been bought is the point. Being listed is not access —
 * an unentitled module is not mounted and its endpoints 404 — so the row for a
 * module they do not own offers nothing but its name and what it is.
 *
 * **An unowned module is greyed, and its action asks rather than operates.**
 * The ask was "greyed out but visible as a possible install", and an outline
 * badge saying "Available" beside a row that looked and behaved exactly like
 * the owned ones was not it: nothing on the screen distinguished a product
 * this institution runs from one it has never had. The row dims and the
 * primary button says "Add to this install" rather than "Enable" — the
 * difference between operating something you have and acquiring something you
 * do not.
 *
 * **All of that is presentation, and deliberately nothing more.** Entitlement
 * is the commercial control and it lives on the server; enabling is what
 * CREATES ownership, so the button on an unowned row has to keep working —
 * greying out a control whose whole purpose is to end the greying would be a
 * dead end of exactly the kind `code_present` was added to fix. Nothing here
 * gates on `availability`, and nothing here makes an unowned module reachable:
 * it is unentitled, so it is not in `registry.active()`, so `app.py` mounts
 * nothing for it and its endpoints 404 whatever this table draws.
 *
 * **Enable is disabled when no code is present.** Not because the server would
 * accept it — it answers 422, `activate` refuses a module it cannot find — but
 * because offering a control whose only outcome is an error message is a worse
 * way to say "this is not deployed" than saying it.
 *
 * **"Not installed" is two situations, and the screen has to tell them apart.**
 * It used to disable Enable on `!installed`, which is right for a module nobody
 * deployed and wrong for one an administrator removed: `activate` clears the
 * removal marker before it looks for code, so a module whose code is still on
 * the machine comes straight back. Removing IRB Review therefore greyed out the
 * only control that could undo it, on a module with no pack to reinstall from —
 * a one-way door out of the product, with a tooltip blaming a deployment that
 * had happened. `code_present` is the fact that distinguishes them, the Code
 * column says "Removed" rather than "Not installed" when it holds, and Enable
 * stays live with a tooltip that says what is actually true.
 *
 * **Download is offered only when the catalog pins a checksum.** A module is
 * executable code, so the server refuses an unpinned URL install outright; a
 * button that could only ever produce that refusal is not a feature. The
 * offline path — an archive the administrator already has — is offered whenever
 * this release could run the module at all (`installable`): a catalog entry a
 * later release will carry is listed so the product can be announced without a
 * release, and both install endpoints 404 for it, so an upload control on that
 * row could only ever blame a file that was fine.
 *
 * **Routes follow at the next restart, and the screen says so.** `app.py`
 * mounts `registry.active()` once at construction, because discovery imports
 * code and FastAPI has no supported unmount. An admin who enabled Consent and
 * found nothing at `/consent` would reasonably conclude the product was
 * broken.
 */

import { useRef } from "react";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  type ModuleState,
  useAdminModules,
  useInstallModule,
  useRefreshModuleCatalog,
  useSetModuleEnabled,
  useUninstallModule,
} from "@/api/modules";

function say(err: unknown) {
  toast.error(String(err instanceof Error ? err.message : err));
}

/** A product this institution has never had. Presentation only — never a gate. */
function isUnowned(m: ModuleState): boolean {
  return m.availability === "available";
}

/**
 * What the primary button says.
 *
 * "Enable" is a verb for something you own; a module nobody has ever decided
 * about is not that, and switching it on is the decision. The endpoint is the
 * same one either way — the wording is the only thing that changes, because
 * the wording is the only part that was wrong.
 */
function actionLabel(m: ModuleState): string {
  if (m.enabled) return "Disable";
  return isUnowned(m) ? "Add to this install" : "Enable";
}

/**
 * Why the button will or will not do anything, in the order the reasons
 * actually block each other: no code at all beats a removal, and a removal
 * beats "you do not have this", since a module whose code never arrived cannot
 * be acquired from this screen no matter who owns it.
 */
function actionTitle(m: ModuleState): string | undefined {
  if (m.enabled) return undefined;
  if (!m.code_present) {
    return `${m.display_name} cannot be switched on until its code is deployed.`;
  }
  if (!m.installed) {
    return `${m.display_name} was removed. Switching it on again brings it straight back — its data was never touched.`;
  }
  if (isUnowned(m)) {
    return `${m.display_name} is not part of this install yet. Adding it switches the product on — that is what makes it this institution's.`;
  }
  return undefined;
}

export function ModulesTab() {
  const modulesQ = useAdminModules();
  const setEnabled = useSetModuleEnabled();
  const install = useInstallModule();
  const remove = useUninstallModule();
  const refresh = useRefreshModuleCatalog();
  const uploadFor = useRef<Record<string, HTMLInputElement | null>>({});
  const modules = modulesQ.data ?? [];
  const busy = setEnabled.isPending || install.isPending || remove.isPending;

  async function toggle(m: ModuleState) {
    const enabled = !m.enabled;
    try {
      const result = await setEnabled.mutateAsync({ id: m.id, enabled });
      toast.success(
        result.restart_required
          ? `${m.display_name} ${enabled ? "enabled" : "disabled"} — restart the server to ${
              enabled ? "mount" : "unmount"
            } its routes.`
          : `${m.display_name} was already ${enabled ? "enabled" : "disabled"}.`,
      );
    } catch (err) {
      say(err);
    }
  }

  async function doInstall(m: ModuleState, file?: File) {
    try {
      await install.mutateAsync({ id: m.id, file });
      toast.success(
        `${m.display_name} installed and switched on — restart the server to mount its routes.`,
      );
    } catch (err) {
      say(err);
    }
  }

  async function doRemove(m: ModuleState) {
    try {
      await remove.mutateAsync(m.id);
      toast.success(
        `${m.display_name} removed. Its data is untouched — switching it on again resumes where it left off.`,
      );
    } catch (err) {
      say(err);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Modules</CardTitle>
        <CardDescription>
          Every product that exists, including the ones this institution does
          not have. A module runs only when its code is present <em>and</em> it
          is switched on — the columns below are those facts, separately, and
          any of them can be the reason a module is missing. Changes take
          effect when the server restarts.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {modulesQ.isError && (
          <p className="text-sm text-destructive">
            Couldn't read the module list: {String(modulesQ.error)}
          </p>
        )}
        <div className="mb-3 flex justify-end">
          <Button
            size="sm"
            variant="outline"
            disabled={refresh.isPending}
            onClick={async () => {
              try {
                const r = await refresh.mutateAsync();
                toast.success(`Catalog refreshed — ${r.module_count} modules.`);
              } catch (err) {
                say(err);
              }
            }}
          >
            Refresh catalog
          </Button>
        </div>
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b text-left text-muted-foreground">
              <th className="py-2 font-medium">Module</th>
              <th className="py-2 font-medium">Code</th>
              <th className="py-2 font-medium">Switched on</th>
              <th className="py-2 font-medium">Availability</th>
              <th className="py-2 font-medium">Version</th>
              <th className="py-2 font-medium sr-only">Action</th>
            </tr>
          </thead>
          <tbody>
            {modules.map((m) => (
              <tr
                key={m.id}
                data-testid={`${m.id}-row`}
                // Dimmed, not hidden and not disabled. "Greyed out but visible
                // as a possible install" is the whole ask: the institution is
                // meant to see what it does not have and want it, which needs
                // the row to read as inactive AND to stay clickable, since the
                // click is how it stops being inactive.
                className={`border-b last:border-0 align-top ${
                  isUnowned(m) ? "opacity-60" : ""
                }`}
              >
                <td className="py-3">
                  <div className="font-medium">{m.display_name}</div>
                  {m.description && (
                    <div className="max-w-md text-xs text-muted-foreground">
                      {m.description}
                    </div>
                  )}
                </td>
                <td className="py-3" data-testid={`${m.id}-installed`}>
                  <Badge variant={m.installed ? "pass" : "outline"}>
                    {m.installed
                      ? "Installed"
                      : m.code_present
                        ? "Removed"
                        : "Not installed"}
                  </Badge>
                </td>
                <td className="py-3" data-testid={`${m.id}-enabled`}>
                  <Badge variant={m.enabled ? "pass" : "neutral"}>
                    {m.enabled ? "On" : "Off"}
                  </Badge>
                </td>
                <td className="py-3" data-testid={`${m.id}-availability`}>
                  <Badge variant={m.availability === "owned" ? "neutral" : "outline"}>
                    {m.availability === "owned" ? "Owned" : "Available"}
                  </Badge>
                </td>
                <td className="py-3 text-muted-foreground">{m.version ?? "—"}</td>
                {/* No opacity override here, and it is worth saying why one is
                    not attempted: `opacity` on the row makes a stacking
                    context, so a child cannot be less transparent than its
                    parent. The offer dims with the rest of the row — which is
                    what "greyed out but visible as a possible install" asks
                    for — and stays enabled, which is the half that matters. */}
                <td className="py-3">
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button
                      size="sm"
                      // Outline for a module they do not have, filled for one
                      // they do: an offer, not the install's own primary
                      // action. Still a live control — enabling is what
                      // creates ownership, and the server has no opinion about
                      // `availability` at all.
                      variant={m.enabled || isUnowned(m) ? "outline" : "default"}
                      // `code_present`, NOT `installed`. With no code at all
                      // the server answers 422 and an error message is a poor
                      // way to say "nobody deployed this" — but a module an
                      // administrator removed whose code is still here is one
                      // the server will happily switch back on (`activate`
                      // clears the removal marker first), and disabling this
                      // on `installed` is what made Remove unrecoverable.
                      disabled={(!m.code_present && !m.enabled) || busy}
                      title={actionTitle(m)}
                      onClick={() => toggle(m)}
                    >
                      {actionLabel(m)}
                    </Button>
                    {m.installable && m.url_installable && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => doInstall(m)}
                      >
                        Download
                      </Button>
                    )}
                    {m.installable && (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          onClick={() => uploadFor.current[m.id]?.click()}
                        >
                          Install from file
                        </Button>
                        <input
                          type="file"
                          className="hidden"
                          aria-label={`Install ${m.display_name} from a pack file`}
                          title={`Install ${m.display_name} from a pack file`}
                          ref={(el) => {
                            uploadFor.current[m.id] = el;
                          }}
                          onChange={(event) => {
                            const file = event.target.files?.[0];
                            event.target.value = "";
                            if (file) void doInstall(m, file);
                          }}
                        />
                      </>
                    )}
                    {m.installed && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        title={`Remove ${m.display_name}. Its data stays; switching it on again resumes.`}
                        onClick={() => doRemove(m)}
                      >
                        Remove
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

export default ModulesTab;
