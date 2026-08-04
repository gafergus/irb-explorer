/**
 * The citation margin rule — this console's signature.
 *
 * Annotated statutes are set with a marginal citation column and a hairline
 * rule. Every AI-produced element in this product is a claim tethered to a
 * source, so it is set the same way: a narrow left gutter carrying the
 * citation, outcome, and provenance; a rule; then the prose and its verbatim
 * evidence.
 *
 *   §46.111(a)(4) │ Informed consent
 *   ──────────────┼──────────────────────────────────────────
 *   fail_major     │ The consent form omits research-related
 *   conf 0.82      │ injury language required by §46.116(b)(6).
 *   KB·2           │
 *   steer·1        │ ▍ "Subjects will be told of any new findings…"
 *
 * This is structural, not decorative. The gutter is where provenance lives —
 * KB retrieval, steer rounds, example sets — so the AI features have a place
 * to surface without being bolted on afterwards.
 *
 * It collapses to a stacked layout below `sm`: a two-column rule at phone
 * width is illegible, and pretending otherwise is worse than dropping it.
 */

import { cn } from "@/lib/utils";

export function CitedBlock({
  citation,
  title,
  margin,
  children,
  className,
}: {
  /** The regulatory anchor, e.g. "§46.111(a)(4)". Rendered in mono. */
  citation?: string | null;
  /** Human label for the criterion. */
  title?: string;
  /** Badges and provenance chips for the gutter, top to bottom. */
  margin?: React.ReactNode;
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("group", className)}>
      {(citation || title) && (
        <div className="flex flex-col gap-0.5 sm:flex-row sm:items-baseline sm:gap-3">
          {citation && (
            <code className="shrink-0 text-xs text-muted-foreground sm:w-40 sm:text-right">
              {citation}
            </code>
          )}
          {title && (
            <h3 className="font-heading text-base font-semibold leading-tight">
              {title}
            </h3>
          )}
        </div>
      )}

      <div className="mt-2 flex flex-col gap-3 sm:flex-row sm:gap-0">
        {/* The gutter. Right-aligned so the rule reads as a single edge. */}
        <div className="flex shrink-0 flex-wrap items-start gap-1.5 sm:w-40 sm:flex-col sm:items-end sm:gap-1 sm:pr-3">
          {margin}
        </div>

        {/* The rule itself — a hairline, not a border on a card. */}
        <div className="hidden w-px shrink-0 self-stretch bg-rule sm:block" />

        <div className="min-w-0 flex-1 space-y-3 sm:pl-4">{children}</div>
      </div>
    </div>
  );
}

/**
 * A verbatim quotation from the submission.
 *
 * Deliberately distinct from the institutional-context block in
 * ContextDisclosure: this is what the PI wrote, and it is evidence. The
 * heavier left mark says "quoted material" the way a blockquote does in print.
 */
export function EvidenceQuote({
  children,
  className,
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <blockquote
      className={cn(
        "border-l-2 border-foreground/25 pl-3 text-sm italic text-muted-foreground",
        className,
      )}
    >
      {children}
    </blockquote>
  );
}
