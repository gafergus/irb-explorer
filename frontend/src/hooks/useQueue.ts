/**
 * The queue and the assignee — SME round two, item 4 (2026-09-14).
 *
 * Three lists, one row shape (`QueueRowOut`, built by `review/queue.py` for
 * all of them, so an admin's queue and an analyst's "mine" cannot disagree
 * about a row):
 *
 * - `/api/admin/queue`      every open submission — the module admin's view;
 * - `/api/queue/mine`       the caller's own rows;
 * - `/api/queue/unassigned` the pool nobody holds — what an analyst may claim.
 *
 * One write, two doors: `PUT /api/submissions/{id}/assignee` is an
 * administrator assigning anyone, or an analyst claiming an unassigned
 * submission for themself. The server decides which door was used and
 * refuses the rest (403 for a colleague's name, 409 for a submission
 * someone holds). `DELETE` is admin-only.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { components } from "@/api/types.gen";
import { readErrorDetail } from "@/api/client";

export type QueueRow = components["schemas"]["QueueRowOut"];
export type Assignee = components["schemas"]["AssigneeOut"];

async function jsonOrThrowDetailed<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = readErrorDetail(body);
    throw new Error(detail ?? `${res.status}: ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/** Refetched on a short interval: `live_run` is an in-process fact that
 *  changes without anybody clicking, and a queue that says "no run" while a
 *  review is mid-flight is the screen this exists to replace. */
const POLL_MS = 5000;

export function useAdminQueue() {
  return useQuery({
    queryKey: ["queue", "admin"],
    queryFn: async () => jsonOrThrowDetailed<QueueRow[]>(await fetch("/api/admin/queue")),
    refetchInterval: POLL_MS,
  });
}

export function useMyQueue(enabled = true) {
  return useQuery({
    queryKey: ["queue", "mine"],
    enabled,
    queryFn: async () => jsonOrThrowDetailed<QueueRow[]>(await fetch("/api/queue/mine")),
    refetchInterval: POLL_MS,
  });
}

export function useUnassignedQueue(enabled = true) {
  return useQuery({
    queryKey: ["queue", "unassigned"],
    enabled,
    queryFn: async () =>
      jsonOrThrowDetailed<QueueRow[]>(await fetch("/api/queue/unassigned")),
    refetchInterval: POLL_MS,
  });
}

/** Assign, reassign, or (as an analyst) claim. `userId` is who gets it. */
export function useSetAssignee() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ submissionId, userId }: { submissionId: string; userId: string }) =>
      jsonOrThrowDetailed<Assignee>(
        await fetch(`/api/submissions/${submissionId}/assignee`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ user_id: userId }),
        }),
      ),
    // Every list moves: a claim leaves the pool and joins "mine"; an admin's
    // reassignment changes a row all three may show.
    onSuccess: () => qc.invalidateQueries({ queryKey: ["queue"] }),
  });
}

export function useClearAssignee() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ submissionId }: { submissionId: string }) =>
      jsonOrThrowDetailed<Assignee>(
        await fetch(`/api/submissions/${submissionId}/assignee`, { method: "DELETE" }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["queue"] }),
  });
}

/** "3d 4h", "2h 10m", "under a minute" — for time-in-stage and time-since-intake.
 *  Coarse on purpose: a queue is read for "which of these has sat longest",
 *  not for seconds. */
export function formatAge(fromIso: string, now: Date = new Date()): string {
  const from = new Date(fromIso.endsWith("Z") || /[+-]\d\d:\d\d$/.test(fromIso) ? fromIso : `${fromIso}Z`);
  const ms = Math.max(0, now.getTime() - from.getTime());
  const minutes = Math.floor(ms / 60_000);
  if (minutes < 1) return "under a minute";
  const days = Math.floor(minutes / 1440);
  const hours = Math.floor((minutes % 1440) / 60);
  const mins = minutes % 60;
  if (days > 0) return hours > 0 ? `${days}d ${hours}h` : `${days}d`;
  if (hours > 0) return mins > 0 ? `${hours}h ${mins}m` : `${hours}h`;
  return `${mins}m`;
}
