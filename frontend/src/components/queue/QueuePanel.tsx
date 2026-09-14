/**
 * Admin → Queue. The admin panel's landing page since 2026-09-14.
 *
 * Every open submission with an inline assign control. The list of people
 * offered is the Users screen's list filtered to members of IRB Review —
 * the server refuses anyone else with a 409, so offering them would only
 * produce that error. A system administrator who holds no module role is
 * still assignable (the waterfall), and is listed with that said.
 */

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Alert } from "@/components/ui/alert";
import { Skeleton } from "@/components/ui/skeleton";
import { useUsers } from "@/hooks/useAdmin";
import { useAdminQueue, useClearAssignee, useSetAssignee } from "@/hooks/useQueue";
import type { AdminUser } from "@/api/admin";

import { QueueTable, type Assignable } from "./QueueTable";

/** Who may be handed a submission: anyone with a role in IRB Review. The
 *  server is the authority (`review/assignment.py`); this only keeps the
 *  select from offering names the server will refuse. */
export function assignableUsers(users: AdminUser[]): Assignable[] {
  return users
    .filter((u) => u.module_roles.irb_review !== undefined)
    .map((u) => ({
      id: u.id,
      label: `${u.display_name?.trim() || u.email}${u.module_roles.irb_review === "admin" ? " (admin)" : ""}`,
    }))
    .sort((a, b) => a.label.localeCompare(b.label));
}

export function QueuePanel() {
  const queue = useAdminQueue();
  const users = useUsers();
  const assign = useSetAssignee();
  const clear = useClearAssignee();

  const waiting = queue.data?.filter((r) => !r.settled).length ?? 0;
  const unassigned = queue.data?.filter((r) => !r.assignee_id && !r.settled).length ?? 0;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Queue</CardTitle>
        <CardDescription>
          {queue.data
            ? `${queue.data.length} open submission${queue.data.length === 1 ? "" : "s"} · ${waiting} waiting · ${unassigned} unassigned · oldest first`
            : "Every open submission, who has it, and how long it has been there."}
        </CardDescription>
      </CardHeader>
      <CardContent className="p-0">
        {queue.error ? (
          <div className="p-6">
            <Alert tone="fail" title="Could not load the queue">
              {String(queue.error)}
            </Alert>
          </div>
        ) : queue.isLoading || !queue.data ? (
          <div className="space-y-2 p-6">
            <Skeleton className="h-4 w-2/3" />
            <Skeleton className="h-4 w-1/2" />
            <Skeleton className="h-4 w-3/5" />
          </div>
        ) : (
          <QueueTable
            rows={queue.data}
            assignables={assignableUsers(users.data ?? [])}
            onAssign={(submissionId, userId) => assign.mutateAsync({ submissionId, userId })}
            onClear={(submissionId) => clear.mutateAsync({ submissionId })}
            busy={assign.isPending || clear.isPending}
            emptyText="Nothing is open. A new study appears here the moment it is created."
          />
        )}
      </CardContent>
    </Card>
  );
}
