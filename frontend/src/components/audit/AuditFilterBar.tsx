import { EMPTY_AUDIT_FILTER, useAuditFacets } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { Button } from "@/components/ui/button";

type Props = {
  value: AuditFilterState;
  onChange: (next: AuditFilterState) => void;
  total?: number;
  /** The panel is pinned to one submission (the study record's audit panel):
   *  the field is shown, read-only, and Clear leaves it alone. */
  lockedSubmission?: boolean;
};

/** Widen a `<input type="date">` value to the whole day it names.
 *
 *  The API's contract is unambiguous — `end` is a datetime and the bound is
 *  `timestamp <= end` — so a bare "2026-08-02" means midnight, and this
 *  control is the side losing information: From = To returned ZERO events,
 *  and exporting "July" (Jul 1 → Jul 31) silently omitted all of July 31
 *  while the export manifest claimed the full range. On a compliance record
 *  a silent truncation is the worst available failure, so the UI sends what
 *  the operator meant: the end of that day.
 *
 *  Fixed here rather than server-side deliberately: a datetime endpoint that
 *  quietly rounded some inputs up to midnight would be the ambiguous one. */
export function endOfDay(date: string): string | undefined {
  return date ? `${date}T23:59:59.999` : undefined;
}

/** The filter is the screen's spine: it drives all three regions AND the
 *  export scope, which is what lets one screen serve three jobs. */
export function AuditFilterBar({ value, onChange, total, lockedSubmission = false }: Props) {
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
        {/* Both bounds are compared against naive-UTC timestamps in the
            database, while `<input type="date">` is a local wall-clock date.
            Labelled UTC so the operator is not silently comparing two
            clocks; the timeline labels its column the same way. */}
        <label className="text-sm">
          <span className="block text-muted-foreground">From (UTC)</span>
          <input
            type="date"
            aria-label="Filter from date"
            title="Filter from date (UTC)"
            className="border rounded px-2 py-1"
            value={value.start?.slice(0, 10) ?? ""}
            onChange={(e) => set({ start: e.target.value || undefined })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">To (inclusive, UTC)</span>
          <input
            type="date"
            aria-label="Filter to date"
            title="Filter to date (inclusive, UTC)"
            className="border rounded px-2 py-1"
            value={value.end?.slice(0, 10) ?? ""}
            onChange={(e) => set({ end: endOfDay(e.target.value) })}
          />
        </label>
        <label className="text-sm">
          <span className="block text-muted-foreground">Submission</span>
          <input
            aria-label="Filter by submission id"
            title={
              lockedSubmission
                ? "This panel shows one submission's trail; open Admin → Records → Audit to search across submissions"
                : "Filter by submission id"
            }
            className="border rounded px-2 py-1 disabled:opacity-60"
            value={value.submission_id ?? ""}
            disabled={lockedSubmission}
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

        <Button
          size="sm"
          variant="ghost"
          onClick={() =>
            onChange(
              // Clearing must not clear the one field this panel is pinned to.
              lockedSubmission
                ? { ...EMPTY_AUDIT_FILTER, submission_id: value.submission_id }
                : EMPTY_AUDIT_FILTER,
            )
          }
        >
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
