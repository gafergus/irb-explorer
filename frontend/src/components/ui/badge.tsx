import { cn } from "@/lib/utils";

/**
 * The pill that ~15 components were each re-declaring as
 * `rounded-full px-2 py-0.5 text-xs font-medium`.
 *
 * Variants map to MEANING, not to colour: `pass` rather than `green`. That is
 * what lets dark mode and a brand kit change the palette without anyone
 * revisiting call sites.
 */
const VARIANTS = {
  neutral: "bg-muted text-muted-foreground",
  pass: "bg-success/10 text-success",
  warn: "bg-warning/10 text-warning",
  fail: "bg-danger/10 text-danger",
  info: "bg-info/10 text-info",
  outline: "border border-border text-foreground",
  /** Draft-until-confirmed — the product's most recurring state. */
  draft: "border border-dashed border-warning text-warning",
} as const;

export type BadgeVariant = keyof typeof VARIANTS;

export function Badge({
  variant = "neutral",
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { variant?: BadgeVariant }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        VARIANTS[variant],
        className,
      )}
      {...props}
    >
      {children}
    </span>
  );
}
