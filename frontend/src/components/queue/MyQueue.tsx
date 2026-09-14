/**
 * "My queue" — the analyst's home, above the studies list.
 *
 * Two lists: what is mine, and what nobody holds. The second is what makes
 * self-claim (decision D3, 2026-09-14) possible at all — an analyst cannot
 * claim what they cannot see. Both come from the member router, so a caller
 * with no role in IRB Review gets a 404 and this renders nothing rather than
 * an error: the surface does not exist for them.
 */

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useCurrentUser } from "@/hooks/useAdmin";
import { useMyQueue, useSetAssignee, useUnassignedQueue } from "@/hooks/useQueue";

import { QueueTable } from "./QueueTable";

export function MyQueue() {
  const me = useCurrentUser();
  const mine = useMyQueue(Boolean(me.data));
  const pool = useUnassignedQueue(Boolean(me.data));
  const claim = useSetAssignee();
  const [showPool, setShowPool] = useState(false);

  // A 404 is "not a member of IRB Review", not a failure — say nothing.
  if (!me.data || mine.error || pool.error) return null;
  if (!mine.data || !pool.data) return null;

  const onClaim = (submissionId: string) =>
    claim.mutateAsync({ submissionId, userId: me.data!.id });

  return (
    <Card>
      <CardHeader>
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <div>
            <CardTitle>My queue</CardTitle>
            <CardDescription>
              {mine.data.length} assigned to you
              {pool.data.length > 0
                ? ` · ${pool.data.length} unassigned ${pool.data.length === 1 ? "submission" : "submissions"} you could claim`
                : " · nothing unassigned"}
            </CardDescription>
          </div>
          {pool.data.length > 0 && (
            <Button variant="outline" size="sm" onClick={() => setShowPool((v) => !v)}>
              {showPool ? "Hide unassigned" : "Show unassigned"}
            </Button>
          )}
        </div>
      </CardHeader>
      <CardContent className="p-0">
        <QueueTable
          rows={mine.data}
          onClaim={onClaim}
          currentUserId={me.data.id}
          busy={claim.isPending}
          emptyText="Nothing is assigned to you."
        />
        {showPool && pool.data.length > 0 && (
          <div className="border-t border-border">
            <p className="px-3 pt-3 text-xs font-medium text-muted-foreground">Unassigned</p>
            <QueueTable
              rows={pool.data}
              onClaim={onClaim}
              currentUserId={me.data.id}
              busy={claim.isPending}
            />
          </div>
        )}
      </CardContent>
    </Card>
  );
}
