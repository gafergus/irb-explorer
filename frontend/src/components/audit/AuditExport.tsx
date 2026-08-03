import { useState } from "react";
import { auditExportUrl, useAuditExportCapability } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { Button } from "@/components/ui/button";

type Format = "csv" | "jsonl" | "pdf";

/** Region C. Format × redaction, always scoped to the current filter.
 *
 *  Every control here is a navigation link, because the response is a
 *  streamed file — which means a non-200 cannot be caught in JS. Both ways
 *  an export can fail (over the PDF cap → 413; redacted with no settings
 *  key → 503) are therefore checked BEFORE the click, and the control that
 *  would fail is disabled with the reason beside it. */
export function AuditExport({ filter, total }: { filter: AuditFilterState; total?: number }) {
  const [redaction, setRedaction] = useState<"full" | "redacted">("full");
  const capability = useAuditExportCapability();

  const redactedReason = capability.data?.redacted.available === false
    ? capability.data.redacted.reason
    : null;
  const pdfCap = capability.data?.pdf_max_events;
  // Only once the cap is actually known — while the pre-flight is in flight
  // we cannot say the export is over it, and disabling on a guess would
  // block a legal export.
  const overPdfCap = pdfCap !== undefined && total !== undefined && total > pdfCap;

  return (
    <div className="rounded-lg border p-4 space-y-3">
      <div className="text-sm font-medium">Export</div>

      <label className="text-sm block">
        <span className="block text-muted-foreground">Content</span>
        <select
          aria-label="Export redaction mode"
          title="Export redaction mode"
          className="border rounded px-2 py-1"
          value={redaction}
          onChange={(e) => setRedaction(e.target.value as "full" | "redacted")}
        >
          <option value="full">Full — the compliance record</option>
          <option value="redacted" disabled={redactedReason !== null}>
            Redacted — for sharing outside the IRB office
            {redactedReason ? " (unavailable)" : ""}
          </option>
        </select>
      </label>

      {redactedReason && (
        <p className="text-xs text-amber-700 dark:text-amber-500">
          Redacted export is unavailable: {redactedReason}
        </p>
      )}

      {/* State plainly what is about to leave the instance. */}
      <p className="text-xs text-muted-foreground">
        {total !== undefined ? `${total.toLocaleString()} events` : "…"} matching the
        current filter, {redaction === "full"
          ? "including names, emails and filenames."
          : "with identities pseudonymised and filenames removed."}{" "}
        Every export embeds the chain head so it can serve as a witness.
      </p>

      <div className="flex gap-2">
        {(["csv", "jsonl", "pdf"] as const).map((fmt) => (
          <ExportButton
            key={fmt}
            format={fmt}
            href={auditExportUrl(filter, fmt, redaction)}
            disabled={fmt === "pdf" && overPdfCap}
          />
        ))}
      </div>

      {overPdfCap && (
        <p className="text-xs text-amber-700 dark:text-amber-500">
          PDF is capped at {pdfCap!.toLocaleString()} events and this filter
          matches {total!.toLocaleString()}. Narrow the filter, or use CSV or
          JSONL — neither is capped.
        </p>
      )}
    </div>
  );
}

/** A disabled export is rendered as a real disabled `<button>`, not a greyed
 *  anchor: `pointer-events: none` on an `<a>` still leaves it keyboard- and
 *  screen-reader-reachable, and following it lands on an uncatchable 413. */
function ExportButton({
  format,
  href,
  disabled,
}: {
  format: Format;
  href: string;
  disabled: boolean;
}) {
  const label = format.toUpperCase();
  if (disabled) {
    return (
      <Button size="sm" variant="outline" disabled>
        {label}
      </Button>
    );
  }
  return (
    <Button size="sm" variant="outline" asChild>
      <a href={href} download>
        {label}
      </a>
    </Button>
  );
}
