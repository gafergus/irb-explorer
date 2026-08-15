/**
 * Reading-size control. **Not currently mounted.**
 *
 * SME ask 7.6 Q4 (2026-08-15) asked whether an independent text-size control
 * was worth having or clutter, and the answer was "Clutter." So
 * `TypeScaleControl` is no longer rendered in `AppShell`.
 *
 * Flagged rather than silently dropped, because this was the only in-app
 * text-size affordance: an analyst who wants larger type now uses browser or
 * OS zoom, which scales the whole layout including chrome. That is a real
 * reduction, and it is the SME's call to make.
 *
 * The component is kept, working and tested, so re-mounting it is one import
 * and one line — this is not a decision that needs rebuilding to revisit.
 *
 * What it does when mounted: an analyst reads long protocol text for hours, on
 * whatever screen the institution issued. Browser zoom scales the whole layout
 * including chrome; this scales the TYPE, so more text fits at a comfortable
 * size rather than everything simply getting bigger. Implemented as a root
 * font-size multiplier, which works because the token layer and Tailwind sizes
 * are in rem. Persisted per user, and announced to screen readers on change.
 */

import { useEffect, useState } from "react";

import { cn } from "@/lib/utils";

const KEY = "irb-explorer-type-scale";

/** 100% is 16px. Bounded: below 88% the mono identifiers stop being legible,
 *  above 125% the citation margin rule runs out of room and stacks. */
const STEPS = [88, 94, 100, 112, 125] as const;
const DEFAULT_INDEX = 2;

export function useTypeScale() {
  const [index, setIndex] = useState(() => {
    const stored = Number(localStorage.getItem(KEY));
    const found = STEPS.indexOf(stored as (typeof STEPS)[number]);
    return found === -1 ? DEFAULT_INDEX : found;
  });

  useEffect(() => {
    document.documentElement.style.fontSize = `${STEPS[index]}%`;
    localStorage.setItem(KEY, String(STEPS[index]));
  }, [index]);

  return {
    percent: STEPS[index],
    canDecrease: index > 0,
    canIncrease: index < STEPS.length - 1,
    decrease: () => setIndex((i) => Math.max(0, i - 1)),
    increase: () => setIndex((i) => Math.min(STEPS.length - 1, i + 1)),
    reset: () => setIndex(DEFAULT_INDEX),
  };
}

export function TypeScaleControl({ className }: { className?: string }) {
  const scale = useTypeScale();
  const btn =
    "flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground " +
    "transition-colors hover:bg-muted hover:text-foreground " +
    "disabled:cursor-not-allowed disabled:opacity-35";

  return (
    <div
      className={cn(
        "flex items-center gap-0.5 rounded-md border border-border px-0.5",
        className,
      )}
      role="group"
      aria-label="Text size"
    >
      <button
        type="button"
        className={btn}
        onClick={scale.decrease}
        disabled={!scale.canDecrease}
        aria-label="Decrease text size"
        title="Decrease text size"
      >
        <span className="text-[11px] font-semibold">A</span>
      </button>

      <button
        type="button"
        onClick={scale.reset}
        className="px-1 text-[11px] tabular-nums text-muted-foreground transition-colors hover:text-foreground"
        aria-label={`Text size ${scale.percent}%. Reset to default.`}
        title="Reset text size"
      >
        {scale.percent}%
      </button>

      <button
        type="button"
        className={btn}
        onClick={scale.increase}
        disabled={!scale.canIncrease}
        aria-label="Increase text size"
        title="Increase text size"
      >
        <span className="text-[15px] font-semibold">A</span>
      </button>

      {/* Announced to screen readers; the visual value is already on screen. */}
      <span aria-live="polite" className="sr-only">
        Text size {scale.percent} percent
      </span>
    </div>
  );
}
