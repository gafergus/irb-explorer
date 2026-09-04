/**
 * Admin -> People -> Users.
 *
 * One row per user, showing their REAL access — a per-module role
 * (`user_module_roles`) with grant / change / revoke controls that call
 * `PUT`/`DELETE /api/admin/users/{id}/modules/{module}` — alongside the
 * retired "Legacy role" column.
 *
 * The **System administrator** column is the install tier (`system_admins`),
 * not a third module. It is shown only to a system admin: a module admin
 * reaches this screen (`require_any_module_admin`) but not
 * `/api/admin/system-admins`, and a control that 403s is worse than no
 * control. The tier does not waterfall into this checkbox either — it IS the
 * checkbox.
 *
 * `users.role` no longer controls anything: `PATCH /api/admin/users/{id}/role`
 * refuses with 501 (see `src/api/admin/users.py::patch_role`) because
 * writing that column used to make a demotion look like it worked while
 * doing nothing. This panel is the replacement Task 10's grant/revoke
 * backend was built for and, until this file existed, had no screen calling
 * it — an administrator could not see who held real access, and could not
 * revoke anybody. The "Legacy role" column stays exactly that: read-only
 * context, never a control.
 */

import { useState } from "react";

import type { AdminUser, Module, ModuleRole } from "@/api/admin";
import { MODULE_LABELS } from "@/api/roles";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Select } from "@/components/ui/select";
import {
  useCurrentUser,
  useGrantModuleRole,
  useGrantSystemAdmin,
  useRevokeModuleRole,
  useRevokeSystemAdmin,
  useSystemAdmins,
  useUsers,
} from "@/hooks/useAdmin";
import { useIsSystemAdmin } from "@/api/roles";

/** Loading/error placeholder — the same shape `AdminPage.tsx`'s panels use,
 *  kept local rather than imported from there to avoid a circular import
 *  (`AdminPage` imports `UsersPanel`). */
function PanelLoading({ error }: { error: unknown }) {
  return (
    <Card>
      <CardContent className="p-6 text-sm text-muted-foreground">
        {error ? (
          <span className="text-destructive">{String(error)}</span>
        ) : (
          "Loading…"
        )}
      </CardContent>
    </Card>
  );
}

/** The columns this table adds beyond the legacy one — `Module`'s own two
 *  values, read off `MODULE_LABELS` rather than listed a second time. */
const MODULES = Object.keys(MODULE_LABELS) as Module[];

/** A type guard, not a cast: the native `<select>` hands back a plain
 *  `string`, and `ModuleRole` is a two-value union the compiler is meant to
 *  enforce. An `as ModuleRole` here would launder whatever the DOM sends
 *  straight past that check; this instead only ever narrows to the two
 *  values that are actually valid, and treats anything else (there is only
 *  one other option value — the empty string for "No access") as "not a
 *  role to grant". */
function isModuleRole(value: string): value is ModuleRole {
  return value === "admin" || value === "analyst";
}

interface RoleChangeError {
  email: string;
  module: Module;
  message: string;
}

export function UsersPanel() {
  const q = useUsers();
  const me = useCurrentUser();
  const grantMut = useGrantModuleRole();
  const revokeMut = useRevokeModuleRole();
  const systemAdmin = useIsSystemAdmin();
  const systemAdmins = useSystemAdmins();
  const grantSystem = useGrantSystemAdmin();
  const revokeSystem = useRevokeSystemAdmin();
  const [error, setError] = useState<RoleChangeError | null>(null);
  const [systemError, setSystemError] = useState<string | null>(null);

  if (q.isLoading) return <PanelLoading error={q.error} />;
  const users = q.data ?? [];
  const systemAdminIds = new Set(
    (systemAdmins.data ?? []).map((row) => row.user_id),
  );

  async function handleSystemAdmin(u: AdminUser, next: boolean) {
    setSystemError(null);
    try {
      if (next) await grantSystem.mutateAsync(u.id);
      else await revokeSystem.mutateAsync(u.id);
    } catch (err) {
      // The 409 carries the server's own sentence — "The install would be
      // left with no system administrator." — which is what somebody who
      // just tried to remove the last one (very possibly themselves) needs
      // to read.
      setSystemError(
        `Couldn't change system administrator for ${u.email}: ` +
          (err instanceof Error ? err.message : String(err)),
      );
    }
  }

  async function handleChange(u: AdminUser, module: Module, value: string) {
    setError(null);
    try {
      if (value === "") {
        await revokeMut.mutateAsync({ userId: u.id, module });
      } else if (isModuleRole(value)) {
        await grantMut.mutateAsync({ userId: u.id, module, role: value });
      }
    } catch (err) {
      // `jsonOrThrowDetailed` (in `useAdmin.ts`) already turned a 409 into
      // the server's own sentence — e.g. "irb_review would be left with no
      // administrator." — rather than the status code or the raw JSON
      // body. That sentence is what an admin who just tripped the
      // last-admin lockout guard needs to read, not "Request failed".
      setError({
        email: u.email,
        module,
        message: err instanceof Error ? err.message : String(err),
      });
    }
  }

  function isPending(userId: string, module: Module): boolean {
    return (
      (grantMut.isPending &&
        grantMut.variables?.userId === userId &&
        grantMut.variables?.module === module) ||
      (revokeMut.isPending &&
        revokeMut.variables?.userId === userId &&
        revokeMut.variables?.module === module)
    );
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Users</CardTitle>
        <CardDescription>
          Users are created on first OIDC sign-in. Access is granted per
          module below; system administrators run the whole install and are
          the only people who can appoint another. "Legacy role" is read-only
          — the server refuses to write that column (it no longer controls
          anything), so no control on this screen writes it either.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-0 p-0">
        {systemError && (
          <div
            role="alert"
            className="mx-4 mt-4 rounded border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            {systemError}
          </div>
        )}
        {error && (
          <div
            role="alert"
            className="mx-4 mt-4 rounded border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            Couldn't update {MODULE_LABELS[error.module]} access for{" "}
            {error.email}: {error.message}
          </div>
        )}
        <table className="w-full text-sm">
          <thead className="border-b border-border text-left text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">Email</th>
              <th className="px-4 py-2 font-medium">Institution</th>
              <th className="px-4 py-2 font-medium">Legacy role</th>
              {MODULES.map((module) => (
                <th key={module} className="px-4 py-2 font-medium">
                  {MODULE_LABELS[module]}
                </th>
              ))}
              {systemAdmin && (
                <th className="px-4 py-2 font-medium">System administrator</th>
              )}
              <th className="px-4 py-2 font-medium">Last sign-in</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {users.map((u) => {
              const isSelf = u.id === me.data?.id;
              return (
                <tr key={u.id}>
                  <td className="px-4 py-2">
                    {u.email}
                    {isSelf ? (
                      <span className="ml-2 text-xs text-muted-foreground">
                        (you)
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-2 text-muted-foreground">
                    {u.institution ?? "—"}
                  </td>
                  <td className="px-4 py-2">
                    <span
                      className={
                        u.role === "admin"
                          ? "rounded bg-success/10 px-2 py-0.5 text-xs text-success"
                          : "rounded bg-muted px-2 py-0.5 text-xs text-muted-foreground"
                      }
                    >
                      {u.role}
                    </span>
                  </td>
                  {MODULES.map((module) => {
                    const role = u.module_roles[module] ?? "";
                    const label = `${u.email} role in ${MODULE_LABELS[module]}`;
                    return (
                      <td key={module} className="px-4 py-2">
                        <Select
                          aria-label={label}
                          title={label}
                          value={role}
                          disabled={isPending(u.id, module)}
                          onChange={(e) =>
                            handleChange(u, module, e.target.value)
                          }
                        >
                          <option value="">No access</option>
                          <option value="analyst">Analyst</option>
                          <option value="admin">Admin</option>
                        </Select>
                      </td>
                    );
                  })}
                  {systemAdmin && (
                    <td className="px-4 py-2">
                      <input
                        type="checkbox"
                        aria-label={`${u.email} is a system administrator`}
                        title={`${u.email} is a system administrator`}
                        checked={systemAdminIds.has(u.id)}
                        disabled={
                          grantSystem.isPending || revokeSystem.isPending
                        }
                        onChange={(e) =>
                          handleSystemAdmin(u, e.target.checked)
                        }
                      />
                    </td>
                  )}
                  <td className="px-4 py-2 text-muted-foreground">
                    {u.last_login_at
                      ? new Date(u.last_login_at).toLocaleString()
                      : "—"}
                  </td>
                </tr>
              );
            })}
            {users.length === 0 && (
              <tr>
                <td
                  colSpan={4 + MODULES.length + (systemAdmin ? 1 : 0)}
                  className="px-4 py-6 text-center text-muted-foreground"
                >
                  No users yet. They'll appear here after first sign-in.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

export default UsersPanel;
