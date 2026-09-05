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
 * **Modules the institution does not have are listed on purpose.** That is a
 * reversal (2026-09-05): the list used to be system-admin-only precisely
 * because it revealed what had been bought, and the product decision is that
 * showing what has NOT been bought is the point. Being listed is not access —
 * an unentitled module is not mounted and its endpoints 404 — so the row for a
 * module they do not own offers nothing but its name and what it is.
 *
 * **Enable is disabled when no code is present.** Not because the server would
 * accept it — it answers 422, `activate` refuses a module it cannot find — but
 * because offering a control whose only outcome is an error message is a worse
 * way to say "this is not deployed" than saying it.
 *
 * **Download is offered only when the catalog pins a checksum.** A module is
 * executable code, so the server refuses an unpinned URL install outright; a
 * button that could only ever produce that refusal is not a feature. The
 * offline path — an archive the administrator already has — is always there,
 * because somebody carried that file here themselves.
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
              <tr key={m.id} className="border-b last:border-0 align-top">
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
                    {m.installed ? "Installed" : "Not installed"}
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
                <td className="py-3">
                  <div className="flex flex-wrap justify-end gap-2">
                    <Button
                      size="sm"
                      variant={m.enabled ? "outline" : "default"}
                      // Not merely cosmetic: with no code present the server
                      // answers 422, and an error message is a poor way to say
                      // "nobody deployed this".
                      disabled={(!m.installed && !m.enabled) || busy}
                      title={
                        !m.installed && !m.enabled
                          ? `${m.display_name} cannot be switched on until its code is deployed.`
                          : undefined
                      }
                      onClick={() => toggle(m)}
                    >
                      {m.enabled ? "Disable" : "Enable"}
                    </Button>
                    {m.url_installable && (
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy}
                        onClick={() => doInstall(m)}
                      >
                        Download
                      </Button>
                    )}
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
