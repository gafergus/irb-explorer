/**
 * Admin -> Setup -> Modules.
 *
 * **Two facts, two columns.** A module runs when its code is present AND an
 * entitlement says yes, and those fail independently: a container operator can
 * switch Consent on before deploying the image that carries it, and a customer
 * can have every module's code on disk having bought one. An operator
 * debugging "why is Consent missing" needs to know which of the two is false,
 * because the fixes are a deployment and a click. One combined "Active /
 * Inactive" badge is exactly what would hide that, which is why this screen
 * refuses to compute one.
 *
 * **Enable is disabled when no code is present.** Not because the server would
 * accept it — it answers 422, `activate` refuses a module it cannot find — but
 * because offering a control whose only outcome is an error message is a worse
 * way to say "this is not deployed" than saying it.
 *
 * **There is no Remove button for a bundled module.** `uninstall` deletes an
 * installed pack's directory; a bundled module's code ships inside the release
 * and is still there afterwards, so the operation would report a removal that
 * did not happen. The server refuses it with 409 (that refusal is the control;
 * this is the courtesy), and both modules are bundled today — so the row says
 * so in words rather than offering a button that always fails.
 *
 * **Routes follow at the next restart, and the screen says so.** `app.py`
 * mounts `registry.active()` once at construction, because discovery imports
 * code and FastAPI has no supported unmount. An admin who enabled Consent and
 * found nothing at `/consent` would reasonably conclude the product was
 * broken.
 */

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
import { useAdminModules, useSetModuleEnabled } from "@/api/modules";

export function ModulesTab() {
  const modulesQ = useAdminModules();
  const setEnabled = useSetModuleEnabled();
  const modules = modulesQ.data ?? [];

  async function toggle(id: string, enabled: boolean, name: string) {
    try {
      const result = await setEnabled.mutateAsync({ id, enabled });
      toast.success(
        result.restart_required
          ? `${name} ${enabled ? "enabled" : "disabled"} — restart the server to ${
              enabled ? "mount" : "unmount"
            } its routes.`
          : `${name} was already ${enabled ? "enabled" : "disabled"}.`,
      );
    } catch (err) {
      toast.error(String(err instanceof Error ? err.message : err));
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Modules</CardTitle>
        <CardDescription>
          Which products this installation runs. A module runs only when its
          code is present <em>and</em> it is switched on — the two columns
          below are those two facts, and either can be the reason a module is
          missing. Changes to what is switched on take effect when the server
          restarts.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {modulesQ.isError && (
          <p className="text-sm text-destructive">
            Couldn't read the module list: {String(modulesQ.error)}
          </p>
        )}
        <table className="w-full text-sm">
          <thead>
            <tr className="border-b text-left text-muted-foreground">
              <th className="py-2 font-medium">Module</th>
              <th className="py-2 font-medium">Code</th>
              <th className="py-2 font-medium">Switched on</th>
              <th className="py-2 font-medium">Version</th>
              <th className="py-2 font-medium sr-only">Action</th>
            </tr>
          </thead>
          <tbody>
            {modules.map((m) => (
              <tr key={m.id} className="border-b last:border-0">
                <td className="py-3">
                  <div className="font-medium">{m.display_name}</div>
                  <div className="text-xs text-muted-foreground">
                    {m.bundled
                      ? "Ships with this release — its code is removed by updating the release, not from here."
                      : "Installed as a pack."}
                  </div>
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
                <td className="py-3 text-muted-foreground">{m.version ?? "—"}</td>
                <td className="py-3 text-right">
                  <Button
                    size="sm"
                    variant={m.enabled ? "outline" : "default"}
                    // Not merely cosmetic: with no code present the server
                    // answers 422, and an error message is a poor way to say
                    // "nobody deployed this".
                    disabled={
                      (!m.installed && !m.enabled) || setEnabled.isPending
                    }
                    title={
                      !m.installed && !m.enabled
                        ? `${m.display_name} cannot be switched on until its code is deployed.`
                        : undefined
                    }
                    onClick={() => toggle(m.id, !m.enabled, m.display_name)}
                  >
                    {m.enabled ? "Disable" : "Enable"}
                  </Button>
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
