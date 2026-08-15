/**
 * "What was this check actually given?" — the analyst-facing provenance view.
 *
 * Two rules this component exists to enforce, neither cosmetic:
 *
 * 1. **Institutional context never renders as a citation.** Different border,
 *    different label, a permanent "local practice — not regulation" tag, and
 *    it is never given the badge shape a CFR citation uses. An analyst who
 *    confuses precedent for regulation once will do it again, and the letter
 *    goes out.
 *
 * 2. **The analyst reads the proposal first, then the inputs.** This panel
 *    starts closed and opens when asked. Showing what the model was given is
 *    how an analyst checks it; putting it first would tell them what to think
 *    before they had read the finding.
 *
 * Ask 6.3 Q1 (2026-08-15) had engineering's description of rule 2 — "collapsed,
 * inspectable, never summarized as a recommendation" — and the SME's reply was
 * "sounds ridiculous and exactly like it came from an LLM". They were right,
 * and it is worth being precise about what was wrong with it: three adjectives
 * describing a control, none of them naming who the control is for. The
 * behaviour was never in question and has not changed; the sentence has.
 */

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { useCallContext } from "@/hooks/useKB";

/** A pinned CFR section. Authoritative, and styled to look it. */
function SectionBlock({
  citation,
  body,
}: {
  citation: string;
  body: string;
}) {
  return (
    <div className="rounded-md border-l-4 border-primary bg-muted/20 p-3">
      <p className="text-xs font-semibold uppercase tracking-wide text-primary">
        {citation}
      </p>
      <p className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap text-xs text-muted-foreground">
        {body}
      </p>
    </div>
  );
}

/**
 * A retrieved institutional passage.
 *
 * Deliberately does NOT reuse SectionBlock, and deliberately does not look
 * like it: dashed amber border, an explicit not-regulation tag, and no
 * citation-shaped label anywhere.
 */
function InstitutionalBlock({
  title,
  heading,
  text,
  verifiable,
  note,
}: {
  title: string | null;
  heading: string | null;
  text: string | null;
  verifiable: boolean;
  note: string | null;
}) {
  return (
    <div className="rounded-md border-2 border-dashed border-warning/50 bg-warning/5 p-3">
      <div className="flex flex-wrap items-baseline gap-2">
        <span className="rounded bg-warning/15 px-1.5 py-0.5 text-[11px] font-medium uppercase tracking-wide text-warning">
          Institutional practice — not regulation
        </span>
        <span className="text-xs text-muted-foreground">
          {title ?? "Unknown document"}
          {heading ? ` — ${heading}` : ""}
        </span>
      </div>
      {text ? (
        <p className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap text-xs">
          {text}
        </p>
      ) : (
        <p className="mt-2 text-xs italic text-muted-foreground">
          {note ?? "This passage is no longer available."}
        </p>
      )}
      {!verifiable && text && (
        <p className="mt-1 text-xs italic text-muted-foreground">{note}</p>
      )}
    </div>
  );
}

export function ContextDisclosure({
  llmCallId,
  className,
}: {
  llmCallId: string | null;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const context = useCallContext(open ? llmCallId : null);

  if (!llmCallId) return null;

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={cn(
          "text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground",
          className,
        )}
      >
        What was this check given?
      </button>
    );
  }

  const data = context.data;
  const kbChunks = data?.kb_chunks ?? [];

  return (
    <div className={cn("mt-3 space-y-3 rounded-md border border-border p-4", className)}>
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">What this check was given</span>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Hide
        </Button>
      </div>

      {context.isLoading && (
        <p className="text-sm text-muted-foreground">Loading…</p>
      )}

      {data && (
        <>
          <div className="space-y-2">
            <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
              Regulation (pinned, authoritative)
            </p>
            {data.sections.length === 0 ? (
              <p className="text-xs text-muted-foreground">None recorded.</p>
            ) : (
              data.sections.map((s) => (
                <SectionBlock
                  key={s.section_id}
                  citation={s.citation}
                  body={s.body}
                />
              ))
            )}
          </div>

          {kbChunks.length > 0 && (
            <div className="space-y-2">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Institutional context
              </p>
              {kbChunks.map((c) => (
                <InstitutionalBlock
                  key={c.chunk_id}
                  title={c.doc_title ?? null}
                  heading={c.heading ?? null}
                  text={c.text ?? null}
                  verifiable={c.verifiable ?? true}
                  note={c.note ?? null}
                />
              ))}
            </div>
          )}

          <dl className="grid grid-cols-2 gap-x-4 gap-y-1 border-t border-border pt-3 text-xs text-muted-foreground">
            <dt>Prompt</dt>
            <dd className="font-mono">
              {data.prompt_id} {data.prompt_version}
            </dd>
            {data.house_style_version && (
              <>
                <dt>House style</dt>
                <dd className="font-mono">{data.house_style_version}</dd>
              </>
            )}
            {data.steer_round !== null && data.steer_round !== undefined && (
              <>
                <dt>Analyst review</dt>
                <dd className="font-mono">round {data.steer_round}</dd>
              </>
            )}
          </dl>
        </>
      )}
    </div>
  );
}
