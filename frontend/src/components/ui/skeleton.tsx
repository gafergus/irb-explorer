import { cn } from "@/lib/utils";

/**
 * A loading placeholder shaped like the thing that is coming.
 *
 * Replaces "Loading…" strings: a shimmer the size of the eventual content
 * tells an analyst how much is arriving, where a centred word does not.
 */
export function Skeleton({
  className,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        "relative overflow-hidden rounded-md bg-muted",
        "after:absolute after:inset-0 after:-translate-x-full after:animate-shimmer",
        "after:bg-gradient-to-r after:from-transparent after:via-foreground/5 after:to-transparent",
        className,
      )}
      aria-hidden="true"
      {...props}
    />
  );
}

/** A stack of skeleton lines, for text-shaped content. */
export function SkeletonText({ lines = 3 }: { lines?: number }) {
  return (
    <div className="space-y-2" role="status" aria-label="Loading">
      {Array.from({ length: lines }).map((_, i) => (
        <Skeleton
          key={i}
          className="h-3"
          style={{ width: `${100 - i * 12}%` }}
        />
      ))}
    </div>
  );
}
