import { EMPTY_AUDIT_FILTER, useAuditFacets } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { Button } from "@/components/ui/button";

type Props = {
  value: AuditFilterState;
  onChange: (next: AuditFilterState) => void;
  total?: number;
};

/** The filter is the screen's spine: it drives all three regions AND the
 *  export scope, which is what lets one screen serve three jobs. */
export function AuditFilterBar({ value, onChange, total }: Props) {
  const facets = useAuditFacets();
  const namespaces = Array.from(
    new Set<string>((facets.data?.event_types ?? []).map((t) => t.split(".")[0])),
  ).sort();

  const set = (patch: Partial<AuditFilterState>) => onChange({ ...value, ...patch });

  const toggleNamespace = (ns: string) => {
    const glob = `${ns}.*`;
    set({
      event_types: value.event_types.includes(glob)
        ? value.event_types.filter((t) => t !== glob)
        : [...value.event_types, glob],
    });
  };

  return (
    <div className="rounded-lg border p-4 space-y-3">
      <div className="flex flex-wrap gap-2">
        {namespaces.map((ns) => (
          <Button
            key={ns}
            size="sm"
            variant={value.event_types.includes(`${ns}.*`) ? "default" : "outline"}
            onClick={() => toggleNamespace(ns)}
          >
            {ns}
          </Button>
        ))}
      </div>

      <div className="flex flex-wrap gap-3 items-end">
        <label className="text-sm">
          <span className="block text-muted-foreground">From</span>
          <input
            type="date"
            aria-label="Filter from date"
            title="Filter from date"
            className="border rounded px-2 py-1"
            value={value.start?.slice(0, 10) ?? ""}
            onChange={(e) => set({ start: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">To</span>
          <input
            type="date"
            aria-label="Filter to date"
            title="Filter to date"
            className="border rounded px-2 py-1"
            value={value.end?.slice(0, 10) ?? ""}
            onChange={(e) => set({ end: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">Submission</span>
          <input
            aria-label="Filter by submission id"
            title="Filter by submission id"
            className="border rounded px-2 py-1"
            value={value.submission_id ?? ""}
            onChange={(e) => set({ submission_id: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">Payload contains</span>
          <input
            aria-label="Search payload text"
            title="Search payload text"
            className="border rounded px-2 py-1"
            value={value.payload_contains ?? ""}
            onChange={(e) => set({ payload_contains: e.target.value || undefined })}
          />
        </label>

        <Button size="sm" variant="ghost" onClick={() => onChange(EMPTY_AUDIT_FILTER)}>
          Clear
        </Button>
        {total !== undefined && (
          <span className="text-sm text-muted-foreground ml-auto">
            {total.toLocaleString()} events
          </span>
        )}
      </div>
    </div>
  );
}
