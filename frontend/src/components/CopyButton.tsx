/** One click to take a finding, a stipulation or a letter somewhere else.
 *
 *  SME round two, item 5: "copy paste should be added as a feature." Text on
 *  these screens selected fine, but an analyst moving a finding into an email
 *  or a letter into Word was doing it by drag, and nothing on the page said
 *  that was the way.
 *
 *  `navigator.clipboard` needs a secure context. The desktop app serves from
 *  127.0.0.1, which is one, so the API is present in WKWebView; a plain-http
 *  deployment on some other host would not have it, and the button says so
 *  rather than silently doing nothing.
 */
import { Check, Copy, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Phase = "idle" | "copied" | "failed";

/** How long "Copied" stays on the button before it reads "Copy" again. */
export const COPIED_STATE_MS = 2000;

interface Props {
  /** What lands on the clipboard. A function defers composing it until the click. */
  text: string | (() => string);
  /** Visible label in the idle state. Default "Copy". */
  label?: string;
  /** What is being copied, for the tooltip and accessible name: "Copy finding". */
  title?: string;
  disabled?: boolean;
  className?: string;
}

export function CopyButton({ text, label = "Copy", title, disabled, className }: Props) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    [],
  );

  function settle(next: Phase, message: string | null) {
    setPhase(next);
    setError(message);
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      setPhase("idle");
      setError(null);
    }, COPIED_STATE_MS);
  }

  async function copy() {
    const value = typeof text === "function" ? text() : text;
    const clipboard = typeof navigator !== "undefined" ? navigator.clipboard : undefined;
    if (!clipboard?.writeText) {
      settle("failed", "Clipboard is not available here — select the text and copy it instead.");
      return;
    }
    try {
      await clipboard.writeText(value);
      settle("copied", null);
    } catch (err) {
      settle(
        "failed",
        err instanceof Error && err.message
          ? `Copy failed: ${err.message}`
          : "Copy failed — select the text and copy it instead.",
      );
    }
  }

  const Icon = phase === "copied" ? Check : phase === "failed" ? X : Copy;
  const caption = phase === "copied" ? "Copied" : phase === "failed" ? "Copy failed" : label;

  return (
    <span className={cn("inline-flex items-center gap-2", className)}>
      <Button
        type="button"
        size="sm"
        variant="ghost"
        aria-label={title ?? label}
        title={title ?? label}
        disabled={disabled}
        onClick={copy}
        className={cn(
          "h-7 px-2 text-xs",
          phase === "copied" && "text-success",
          phase === "failed" && "text-destructive",
        )}
      >
        <Icon className="h-3.5 w-3.5" aria-hidden="true" />
        <span aria-live="polite">{caption}</span>
      </Button>
      {error && (
        <span role="alert" className="text-xs text-destructive">
          {error}
        </span>
      )}
    </span>
  );
}
