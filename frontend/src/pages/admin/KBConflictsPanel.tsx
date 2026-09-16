/**
 * Where one knowledge-base document's policy contradicts the regulation.
 *
 * SME round two, item 2 (2026-09-14): "if policies/KB conflict with the regs,
 * VIA will call out the inconsistencies — perhaps during onboarding as part
 * of building the KB." Each row is one passage the ingest-time check flagged
 * against one pinned section, with both quotes side by side so an
 * administrator can judge it without opening either document.
 *
 * Confirm keeps the notice in every retrieval that carries the passage;
 * Dismiss (with a reason) removes it. Neither hides the passage — the SME
 * asked for the inconsistency called out, not for the policy to disappear.
 */

import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  useConfirmKBConflict,
  useDismissKBConflict,
  useKBConflicts,
} from "@/hooks/useKB";
import type { components } from "@/api/types.gen";

type KBConflictOut = components["schemas"]["KBConflictOut"];

const KIND_LABEL: Record<string, string> = {
  permits_forbidden: "Permits what the regulation forbids",
  forbids_required: "Forbids what the regulation requires",
  misstates: "Misstates a threshold, definition or timeline",
};

const STATUS_COPY: Record<string, string> = {
  pending: "The regulation check has not run on this document yet.",
  running: "The regulation check is running.",
  unavailable:
    "The regulation check could not run. This is a configuration problem, not a clean result:",
  capped:
    "The regulation check stopped at the per-document cap, so the list below may be incomplete:",
  failed:
    "The regulation check did not finish, so the list below may be incomplete:",
};

export function ConflictCheckStatus({
  status,
  detail,
  onRun,
  running = false,
}: {
  status: string;
  detail: string | null;
  /** Run the check now. Offered from every stopped state — `pending` after
   *  an import that predates the check, `unavailable` once the embedding
   *  pack is installed, `capped` after raising the cap, `failed` to retry. */
  onRun?: () => void;
  running?: boolean;
}) {
  if (status === "done") return null;
  const copy = STATUS_COPY[status] ?? `Regulation check: ${status}.`;
  const attention = ["unavailable", "capped", "failed"].includes(status);
  const canRun = onRun !== undefined && status !== "running";
  return (
    <p
      role={attention ? "alert" : undefined}
      className={cn(
        "mt-1 text-xs",
        attention ? "text-warning" : "text-muted-foreground",
      )}
    >
      {copy}
      {attention && detail ? ` ${detail}` : ""}
      {canRun && (
        <>
          {" "}
          <button
            type="button"
            className="underline underline-offset-4 hover:no-underline disabled:opacity-50"
            disabled={running}
            onClick={onRun}
          >
            {running ? "Queued…" : "Run the regulation check now"}
          </button>
        </>
      )}
    </p>
  );
}

function DispositionPill({ disposition }: { disposition: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        disposition === "open" && "bg-warning/10 text-warning",
        disposition === "confirmed" && "bg-destructive/10 text-destructive",
        disposition === "dismissed" && "bg-muted text-muted-foreground",
      )}
    >
      {disposition}
    </span>
  );
}

function ConflictRow({
  documentId,
  conflict,
}: {
  documentId: string;
  conflict: KBConflictOut;
}) {
  const confirm = useConfirmKBConflict();
  const dismiss = useDismissKBConflict();
  const [dismissing, setDismissing] = useState(false);
  const [reason, setReason] = useState("");
  const busy = confirm.isPending || dismiss.isPending;
  const detected = conflict.detected_at.slice(0, 10);

  const fail = (err: unknown) =>
    toast.error(err instanceof Error ? err.message : String(err));

  return (
    <li className="space-y-2 rounded-md border border-border bg-muted/20 p-3">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <DispositionPill disposition={conflict.disposition} />
        <span className="font-medium text-foreground">{conflict.citation}</span>
        <span>· {KIND_LABEL[conflict.kind] ?? conflict.kind}</span>
        <span>· flagged {detected}</span>
        {conflict.chunk_heading && <span>· {conflict.chunk_heading}</span>}
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        <blockquote className="border-l-2 border-warning pl-2 text-sm">
          <p className="text-xs text-muted-foreground">This institution's policy says</p>
          <p>“{conflict.policy_quote}”</p>
        </blockquote>
        <blockquote className="border-l-2 border-primary pl-2 text-sm">
          <p className="text-xs text-muted-foreground">{conflict.citation} says</p>
          <p>“{conflict.regulation_quote}”</p>
        </blockquote>
      </div>

      <p className="text-sm">{conflict.rationale}</p>

      {conflict.disposition !== "open" && (
        <p className="text-xs text-muted-foreground">
          {conflict.disposition === "confirmed" ? "Confirmed" : "Dismissed"}
          {conflict.dispositioned_by_name ? ` by ${conflict.dispositioned_by_name}` : ""}
          {conflict.dispositioned_at ? ` on ${conflict.dispositioned_at.slice(0, 10)}` : ""}
          {conflict.dismissal_reason ? ` — ${conflict.dismissal_reason}` : ""}
        </p>
      )}

      <div className="flex flex-wrap items-center gap-2">
        {conflict.disposition !== "confirmed" && (
          <Button
            size="sm"
            disabled={busy}
            onClick={() =>
              confirm.mutate(
                { documentId, conflictId: conflict.id },
                {
                  onSuccess: () =>
                    toast.success(
                      "Confirmed. The passage is still retrieved, with a notice that the regulation governs.",
                    ),
                  onError: fail,
                },
              )
            }
          >
            Confirm
          </Button>
        )}
        {conflict.disposition !== "dismissed" && !dismissing && (
          <Button
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => setDismissing(true)}
          >
            Dismiss…
          </Button>
        )}
      </div>

      {dismissing && (
        <div className="flex flex-col gap-2">
          <label
            htmlFor={`dismiss-${conflict.id}`}
            className="text-xs text-muted-foreground"
          >
            Why is this not a conflict? (Being stricter than the regulation is
            not one.)
          </label>
          <textarea
            id={`dismiss-${conflict.id}`}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            rows={2}
            className="rounded-md border border-border bg-background px-2 py-1 text-sm"
          />
          <div className="flex gap-2">
            <Button
              size="sm"
              disabled={busy || !reason.trim()}
              onClick={() =>
                dismiss.mutate(
                  { documentId, conflictId: conflict.id, reason: reason.trim() },
                  {
                    onSuccess: () => {
                      setDismissing(false);
                      setReason("");
                      toast.success("Dismissed. The notice no longer renders.");
                    },
                    onError: fail,
                  },
                )
              }
            >
              Dismiss
            </Button>
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => setDismissing(false)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}
    </li>
  );
}

export function KBConflictsPanel({ documentId }: { documentId: string }) {
  const conflicts = useKBConflicts(documentId);

  if (conflicts.isLoading) {
    return <p className="text-sm text-muted-foreground">Loading conflicts…</p>;
  }
  if (conflicts.error) {
    return (
      <p className="text-sm text-destructive">
        Could not load conflicts: {String(conflicts.error)}
      </p>
    );
  }
  const rows = conflicts.data ?? [];
  if (rows.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No conflicts with the regulation were found in this document.
      </p>
    );
  }
  return (
    <ul className="space-y-2">
      {rows.map((c) => (
        <ConflictRow key={c.id} documentId={documentId} conflict={c} />
      ))}
    </ul>
  );
}

/** "3 conflicts" / "1 open conflict" — the badge on a document row. */
export function conflictSummary(doc: {
  open_conflict_count: number;
  confirmed_conflict_count: number;
}): string | null {
  const open = doc.open_conflict_count;
  const confirmed = doc.confirmed_conflict_count;
  const total = open + confirmed;
  if (total === 0) return null;
  const noun = total === 1 ? "conflict" : "conflicts";
  if (open === total) return `${open} ${noun} found`;
  if (open === 0) return `${confirmed} confirmed ${noun}`;
  return `${total} ${noun} found (${open} open)`;
}
