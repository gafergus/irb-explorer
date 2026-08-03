import { useState } from "react";
import { auditExportUrl } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { Button } from "@/components/ui/button";

export function AuditExport({ filter, total }: { filter: AuditFilterState; total?: number }) {
  const [redaction, setRedaction] = useState<"full" | "redacted">("full");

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
          <option value="redacted">Redacted — for sharing outside the IRB office</option>
        </select>
      </label>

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
          <Button key={fmt} size="sm" variant="outline" asChild>
            <a href={auditExportUrl(filter, fmt, redaction)} download>
              {fmt.toUpperCase()}
            </a>
          </Button>
        ))}
      </div>
    </div>
  );
}
