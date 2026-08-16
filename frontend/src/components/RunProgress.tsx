/** Progress for a stage that runs in the background.
 *
 *  A review is eight to eleven LLM calls; a jurisdictional run is three. The
 *  run endpoint returns `{status: "queued"}` immediately and the work happens
 *  in a BackgroundTask, so until now the screen after clicking Run looked
 *  exactly like the screen before it. Analysts clicked again.
 *
 *  Two facts, from two different places, because they answer two different
 *  questions (see src/review/progress.py):
 *    • `running`      — is a worker alive right now? In-process; only the
 *                       process doing the work knows, and a restart correctly
 *                       reports "no".
 *    • `done`/`total` — how far has it got? From the database, so it survives
 *                       a restart and cannot drift from the rows on disk.
 */
import { cn } from "@/lib/utils";

export interface RunProgressProps {
  /** True while a worker is actually running this stage. */
  running: boolean;
  /** The step in flight, already humanised for display. */
  currentStep?: string | null;
  /** Steps that have produced a row. */
  done: number;
  /** Steps this run expects to produce. */
  total: number;
  /** e.g. "checks" — what the counts are counting. */
  unit?: string;
  className?: string;
}

export function RunProgress({
  running,
  currentStep,
  done,
  total,
  unit = "checks",
  className,
}: RunProgressProps) {
  if (!running) return null;

  // `total` is 0 before the review type is known. Show an indeterminate bar
  // rather than a bogus 0/0 — "something is happening" is the whole point,
  // and a wrong denominator is worse than none.
  const known = total > 0;
  const pct = known ? Math.min(100, Math.round((done / total) * 100)) : null;

  return (
    <div
      className={cn("rounded-md border bg-muted/40 px-3 py-2.5", className)}
      // Announce arrival and each step change, without stealing focus.
      role="status"
      aria-live="polite"
    >
      <div className="flex items-baseline justify-between gap-3">
        <p className="text-xs font-medium">
          <span
            aria-hidden="true"
            className="mr-2 inline-block h-2 w-2 animate-pulse rounded-full bg-primary align-middle"
          />
          {currentStep ? `Running: ${currentStep}` : "Starting…"}
        </p>
        {known && (
          <p className="shrink-0 text-xs tabular-nums text-muted-foreground">
            {done} of {total} {unit}
          </p>
        )}
      </div>

      <div
        className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-border"
        role="progressbar"
        aria-label="Run progress"
        // An indeterminate progressbar omits aria-valuenow; screen readers
        // then announce it as busy rather than reading a made-up percentage.
        {...(pct === null
          ? {}
          : { "aria-valuenow": pct, "aria-valuemin": 0, "aria-valuemax": 100 })}
      >
        <div
          className={cn(
            "h-full rounded-full bg-primary transition-[width] duration-500",
            pct === null && "w-1/3 animate-pulse",
          )}
          style={pct === null ? undefined : { width: `${pct}%` }}
        />
      </div>

      <p className="mt-1.5 text-[11px] text-muted-foreground">
        This runs in the background — you can leave this page and come back.
      </p>
    </div>
  );
}
