/**
 * House-voice lint display.
 *
 * Advisory only. Nothing here rewrites text — the rules are regular
 * expressions over natural language and they will false-positive, so the
 * analyst is shown a suggestion and decides. `onApply` is optional; when it is
 * absent the flag is informational.
 *
 * Two pieces:
 *  - <LintBadge>      — a compact count for a panel header
 *  - <LintFlagList>   — the flags themselves, with rule + suggestion
 *
 * Flag spans index the exact string the server linted, so <LintMarkedText>
 * can highlight in place without re-deriving anything.
 */

import { cn } from "@/lib/utils";
import type { components } from "@/api/types.gen";

type LintFlagOut = components["schemas"]["LintFlagOut"];

function errorCount(flags: LintFlagOut[]): number {
  return flags.filter((f) => f.severity === "error").length;
}

// ─── Count badge ──────────────────────────────────────────────────────────────

export function LintBadge({ flags }: { flags: LintFlagOut[] }) {
  if (!flags.length) return null;
  const errors = errorCount(flags);
  const label =
    errors > 0
      ? `${errors} vocabulary ${errors === 1 ? "issue" : "issues"}`
      : `${flags.length} style ${flags.length === 1 ? "note" : "notes"}`;
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        errors > 0
          ? "bg-destructive/10 text-destructive"
          : "bg-amber-500/10 text-amber-700",
      )}
      title={
        errors > 0
          ? "Controlled-vocabulary terms that this office does not use"
          : "Register suggestions — advisory"
      }
    >
      {label}
    </span>
  );
}

// ─── Highlighted text ─────────────────────────────────────────────────────────

/**
 * Renders `text` with each flagged span underlined.
 *
 * Spans come from the server and index this exact string. They are sorted and
 * non-overlapping in practice; anything that would overlap a span already
 * emitted is skipped rather than allowed to corrupt the output.
 */
export function LintMarkedText({
  text,
  flags,
  className,
}: {
  text: string;
  flags: LintFlagOut[];
  className?: string;
}) {
  if (!flags.length) return <span className={className}>{text}</span>;

  const parts: React.ReactNode[] = [];
  let cursor = 0;
  flags
    .slice()
    .sort((a, b) => a.start - b.start)
    .forEach((flag, i) => {
      if (flag.start < cursor || flag.end > text.length) return;
      if (flag.start > cursor) parts.push(text.slice(cursor, flag.start));
      parts.push(
        <mark
          key={`${flag.code}-${i}`}
          title={`${flag.rationale} → ${flag.suggestion}`}
          className={cn(
            "bg-transparent underline decoration-dotted decoration-2 underline-offset-2",
            flag.severity === "error"
              ? "decoration-destructive text-inherit"
              : "decoration-amber-600 text-inherit",
          )}
        >
          {text.slice(flag.start, flag.end)}
        </mark>,
      );
      cursor = flag.end;
    });
  if (cursor < text.length) parts.push(text.slice(cursor));

  return <span className={className}>{parts}</span>;
}

// ─── Flag list ────────────────────────────────────────────────────────────────

export function LintFlagList({
  flags,
  onApply,
}: {
  flags: LintFlagOut[];
  onApply?: (flag: LintFlagOut) => void;
}) {
  if (!flags.length) return null;
  return (
    <ul className="flex flex-col gap-2 rounded-md border border-border bg-muted/20 p-3">
      {flags.map((flag, i) => (
        <li key={`${flag.code}-${i}`} className="flex flex-col gap-0.5 text-xs">
          <div className="flex flex-wrap items-baseline gap-2">
            <span
              className={cn(
                "font-medium",
                flag.severity === "error"
                  ? "text-destructive"
                  : "text-amber-700",
              )}
            >
              “{flag.matched}”
            </span>
            <span className="text-muted-foreground">→</span>
            <span className="font-medium">{flag.suggestion}</span>
            {onApply && (
              <button
                type="button"
                onClick={() => onApply(flag)}
                className="rounded border border-border px-1.5 py-0.5 text-[11px] hover:bg-muted"
              >
                Apply suggestion
              </button>
            )}
          </div>
          <p className="text-muted-foreground">{flag.rationale}</p>
        </li>
      ))}
    </ul>
  );
}
