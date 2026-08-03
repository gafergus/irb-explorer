import { useState } from "react";
import { useAuditEvents } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import type { AuditEventOut } from "@/api/admin";
import { Button } from "@/components/ui/button";

/** Region B. Reverse-chronological browse over the shared filter.
 *
 *  Paged, and says so: the endpoint returns 100 rows at a time beneath a
 *  filter bar advertising the full match count, and a list that stops at 100
 *  with no notice reads as the whole record — the one reading a compliance
 *  screen must never invite. */
export function AuditTimeline({ filter }: { filter: AuditFilterState }) {
  const { data, fetchNextPage, hasNextPage, isFetchingNextPage } =
    useAuditEvents(filter);
  const [open, setOpen] = useState<string | null>(null);

  const pages = data?.pages ?? [];
  const events: AuditEventOut[] = pages.flatMap((p) => p.events);
  const total = pages[0]?.total;

  if (!events.length) {
    return <div className="text-sm text-muted-foreground p-4">No events match this filter.</div>;
  }

  return (
    <div className="space-y-2">
      <div className="flex items-baseline justify-between text-xs text-muted-foreground">
        {/* Timestamps are stored naive UTC. Saying so keeps the operator from
            comparing them against a local wall clock without noticing. */}
        <span>Timestamps in UTC</span>
        <span>
          Showing {events.length.toLocaleString()}
          {total !== undefined ? ` of ${total.toLocaleString()}` : ""} events
        </span>
      </div>

      <div className="rounded-lg border divide-y">
        {events.map((e) => (
          <div key={e.id} className="p-3 text-sm">
            <button className="flex w-full items-center gap-3 text-left"
                    onClick={() => setOpen(open === e.id ? null : e.id)}>
              <span className="font-mono text-xs text-muted-foreground w-44 shrink-0">
                {e.timestamp?.replace("T", " ").slice(0, 19)}
              </span>
              <span className="font-mono text-xs w-56 shrink-0 truncate">{e.event_type}</span>
              <span className="text-xs text-muted-foreground truncate">
                {e.submission_id ?? "—"}
              </span>
              <span className="ml-auto text-xs text-muted-foreground">
                #{e.seq}
              </span>
            </button>
            {open === e.id && (
              <pre className="mt-2 rounded bg-muted p-2 text-xs overflow-x-auto">
                {JSON.stringify(e.payload, null, 2)}
              </pre>
            )}
          </div>
        ))}
      </div>

      {hasNextPage && (
        <div className="flex justify-center">
          <Button
            size="sm"
            variant="outline"
            disabled={isFetchingNextPage}
            onClick={() => fetchNextPage()}
          >
            {isFetchingNextPage ? "Loading…" : "Load more"}
          </Button>
        </div>
      )}
    </div>
  );
}
