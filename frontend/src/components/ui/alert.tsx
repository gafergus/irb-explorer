import { cn } from "@/lib/utils";

const TONES = {
  info: "border-info/30 bg-info/5 text-foreground",
  warn: "border-warning/40 bg-warning/5 text-foreground",
  fail: "border-danger/40 bg-danger/5 text-foreground",
  pass: "border-success/40 bg-success/5 text-foreground",
} as const;

/**
 * A banner that says what happened and what to do about it.
 *
 * `title` is the fact; children are the remedy. An error with no remedy is a
 * dead end, and this shape makes the omission obvious when writing one.
 */
export function Alert({
  tone = "info",
  title,
  className,
  children,
}: {
  tone?: keyof typeof TONES;
  title?: string;
  className?: string;
  children?: React.ReactNode;
}) {
  return (
    <div
      role={tone === "fail" ? "alert" : "status"}
      className={cn("rounded-md border p-4 text-sm", TONES[tone], className)}
    >
      {title && <p className="font-medium">{title}</p>}
      {children && <div className={cn(title && "mt-1")}>{children}</div>}
    </div>
  );
}
