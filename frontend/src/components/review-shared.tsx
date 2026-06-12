/**
 * Shared primitives used by both JurisdictionalPanel and TriagePanel.
 *
 * Exports:
 *  - REASON_CODES  — 5-entry catalog (SME-owned; OPEN-B3 for additional codes)
 *  - ConfidenceBadge — low / medium / high pill
 *  - ReasonCodeSelect — accessible <select> wired to REASON_CODES
 */

import { cn } from "@/lib/utils";
import { Label } from "@/components/ui/label";

// ─── Reason code catalog ──────────────────────────────────────────────────────

export const REASON_CODES: { value: string; label: string }[] = [
  { value: "false_positive", label: "False positive" },
  { value: "evidence_insufficient", label: "Evidence insufficient" },
  { value: "local_policy", label: "Local policy" },
  { value: "duplicate", label: "Duplicate" },
  { value: "analyst_judgment", label: "Analyst judgment" },
];

// ─── Confidence badge ─────────────────────────────────────────────────────────

export function ConfidenceBadge({
  confidence,
}: {
  confidence: "low" | "medium" | "high" | null;
}) {
  if (!confidence) return null;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        confidence === "high" && "bg-emerald-500/10 text-emerald-700",
        confidence === "medium" && "bg-amber-500/10 text-amber-700",
        confidence === "low" && "bg-destructive/10 text-destructive",
      )}
    >
      {confidence} confidence
    </span>
  );
}

// ─── Reason code select ───────────────────────────────────────────────────────

/**
 * Accessible reason-code <select> shared between JurisdictionalPanel
 * (gate-namespaced ids) and TriagePanel (flat ids).
 *
 * `idSuffix` is appended to the element id so callers can produce unique ids
 * when multiple selects coexist on the same page:
 *   - JurisdictionalPanel passes the gate name, e.g. "is_research"
 *     → id="reason-code-is_research"
 *   - TriagePanel passes a fixed string, e.g. "modify"
 *     → id="reason-code-modify"
 */
export function ReasonCodeSelect({
  idSuffix,
  value,
  onChange,
}: {
  idSuffix: string;
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="flex flex-col gap-1">
      <Label htmlFor={`reason-code-${idSuffix}`}>
        Reason code <span className="text-destructive">*</span>
      </Label>
      <select
        id={`reason-code-${idSuffix}`}
        aria-label="Reason code"
        title="Reason code"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="h-9 rounded-md border border-border bg-background px-2 text-sm"
      >
        <option value="">— select a reason —</option>
        {REASON_CODES.map((rc) => (
          <option key={rc.value} value={rc.value}>
            {rc.label}
          </option>
        ))}
      </select>
    </div>
  );
}
