/**
 * Admin -> People -> Vendor access.
 *
 * The institution's admin picks a user, types a reason, and chooses a
 * duration from a bounded set — 1 hour, 8 hours, 7 days. There is no "never
 * expires" option: an elevation able to renew itself has no expiry in
 * practice, whatever the column says (design.md §6).
 *
 * What this buys is deliberately narrow — install-wide setup and
 * diagnostics, never submissions, findings, determinations or letters — and
 * this screen says so, because "vendor access" without that sentence reads
 * as broader than it is.
 */

import { useState } from "react";
import { toast } from "sonner";

import type { VendorGrantDuration } from "@/api/admin";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import {
  useGrantVendorAccess,
  useRevokeVendorAccess,
  useUsers,
  useVendorGrants,
} from "@/hooks/useAdmin";

const DURATIONS: { value: VendorGrantDuration; label: string }[] = [
  { value: "1h", label: "1 hour" },
  { value: "8h", label: "8 hours" },
  { value: "7d", label: "7 days" },
];

export function VendorAccessTab() {
  const usersQ = useUsers();
  const grantsQ = useVendorGrants();
  const grantMut = useGrantVendorAccess();
  const revokeMut = useRevokeVendorAccess();

  const users = usersQ.data ?? [];
  const grants = grantsQ.data ?? [];
  const emailFor = (userId: string) =>
    users.find((u) => u.id === userId)?.email ?? userId;

  const [userId, setUserId] = useState("");
  const [reason, setReason] = useState("");
  const [duration, setDuration] = useState<VendorGrantDuration>("1h");

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!userId || !reason.trim()) return;
    try {
      await grantMut.mutateAsync({ user_id: userId, reason, duration });
      toast.success(`Vendor access granted to ${emailFor(userId)}`);
      setReason("");
    } catch (err) {
      toast.error(String(err instanceof Error ? err.message : err));
    }
  }

  async function revoke(grantId: string) {
    try {
      await revokeMut.mutateAsync(grantId);
      toast.success("Vendor access revoked");
    } catch (err) {
      toast.error(String(err instanceof Error ? err.message : err));
    }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader>
          <CardTitle>Grant vendor access</CardTitle>
          <CardDescription>
            Install-wide setup and diagnostics only — never submissions,
            findings, determinations, or letters. A vendor cannot extend
            their own access; only the institution can, and every grant and
            revoke is audited.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="vendor-user">User</Label>
              <Select
                id="vendor-user"
                aria-label="User to grant vendor access to"
                title="User to grant vendor access to"
                value={userId}
                onChange={(e) => setUserId(e.target.value)}
                required
              >
                <option value="">Select a user…</option>
                {users.map((u) => (
                  <option key={u.id} value={u.id}>
                    {u.email}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1">
              <Label htmlFor="vendor-duration">Duration</Label>
              <Select
                id="vendor-duration"
                aria-label="Grant duration"
                title="Grant duration"
                value={duration}
                onChange={(e) =>
                  setDuration(e.target.value as VendorGrantDuration)
                }
              >
                {DURATIONS.map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.label}
                  </option>
                ))}
              </Select>
            </div>

            <div className="space-y-1 sm:col-span-2">
              <Label htmlFor="vendor-reason">Reason</Label>
              <Input
                id="vendor-reason"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                placeholder="Why this access is needed right now"
                required
              />
            </div>

            <div className="sm:col-span-2">
              <Button type="submit" disabled={grantMut.isPending}>
                {grantMut.isPending ? "Granting…" : "Grant access"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Grants</CardTitle>
          <CardDescription>
            Every grant ever made, live or not — an expired or revoked row
            stays, because "who has had vendor access" is a question that
            outlives the grant itself.
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {grants.length === 0 ? (
            <div className="p-6">
              <EmptyState
                title="No vendor access has been granted"
                description="Grants made above will appear here."
              />
            </div>
          ) : (
            <table className="w-full text-sm">
              <thead className="border-b border-border text-left text-muted-foreground">
                <tr>
                  <th className="px-4 py-2 font-medium">Granted to</th>
                  <th className="px-4 py-2 font-medium">Reason</th>
                  <th className="px-4 py-2 font-medium">Granted by</th>
                  <th className="px-4 py-2 font-medium">Expires</th>
                  <th className="px-4 py-2 font-medium">Status</th>
                  <th className="px-4 py-2" />
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {grants.map((g) => (
                  <tr key={g.id}>
                    <td className="px-4 py-2">{emailFor(g.user_id)}</td>
                    <td className="max-w-xs truncate px-4 py-2 text-muted-foreground" title={g.reason}>
                      {g.reason}
                    </td>
                    <td className="px-4 py-2 text-muted-foreground">
                      {g.granted_by_name ?? emailFor(g.granted_by)}
                    </td>
                    <td className="px-4 py-2 text-muted-foreground">
                      {new Date(g.expires_at).toLocaleString()}
                    </td>
                    <td className="px-4 py-2">
                      {g.active ? (
                        <Badge variant="pass">Active</Badge>
                      ) : g.revoked_at ? (
                        <Badge variant="neutral">Revoked</Badge>
                      ) : (
                        <Badge variant="neutral">Expired</Badge>
                      )}
                    </td>
                    <td className="px-4 py-2 text-right">
                      {g.active && (
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          disabled={revokeMut.isPending}
                          onClick={() => revoke(g.id)}
                        >
                          Revoke
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

export default VendorAccessTab;
