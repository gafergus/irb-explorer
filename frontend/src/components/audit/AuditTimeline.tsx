import { useState } from "react";
import { useAuditEvents } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import type { AuditEventOut } from "@/api/admin";

export function AuditTimeline({ filter }: { filter: AuditFilterState }) {
  const { data } = useAuditEvents(filter);
  const [open, setOpen] = useState<string | null>(null);
  const events: AuditEventOut[] = data?.events ?? [];

  if (!events.length) {
    return <div className="text-sm text-muted-foreground p-4">No events match this filter.</div>;
  }

  return (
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
  );
}
