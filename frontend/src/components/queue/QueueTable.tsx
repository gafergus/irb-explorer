/**
 * The queue as a table — every open submission, who has it, where it is, how
 * long it has been there, and whether a run is live on it right now.
 *
 * SME round two, item 4 (2026-09-14): "the audit page is useless right now."
 * The trail answers "what happened"; this answers "what is waiting, and on
 * whom", which is the question an IRB office actually opens the product to
 * ask. Sortable by any column, oldest-first by default, because the row that
 * has waited longest is the one that must not be buried.
 *
 * `assign` is optional. With it (the admin queue) each row carries an inline
 * select of IRB Review members and a Clear control; without it (an analyst's
 * own queue) the assignee is text. `claim` is the analyst's one write: a
 * Claim button on rows nobody holds.
 */

import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { cn } from "@/lib/utils";
import { formatAge, type QueueRow } from "@/hooks/useQueue";

export type SortKey =
  | "study_title"
  | "protocol_number"
  | "pi_name"
  | "assignee_name"
  | "current_stage"
  | "stage_since"
  | "created_at";

export interface SortState {
  key: SortKey;
  dir: "asc" | "desc";
}

export const DEFAULT_SORT: SortState = { key: "created_at", dir: "asc" };

/** A member of IRB Review, for the assign control. */
export interface Assignable {
  id: string;
  label: string;
}

const COLUMNS: { key: SortKey; label: string; title: string }[] = [
  { key: "study_title", label: "Study", title: "Sort by study title" },
  { key: "protocol_number", label: "Protocol #", title: "Sort by protocol number" },
  { key: "pi_name", label: "PI", title: "Sort by principal investigator" },
  { key: "assignee_name", label: "Assigned to", title: "Sort by assignee" },
  { key: "current_stage", label: "Stage", title: "Sort by current stage" },
  { key: "stage_since", label: "In stage", title: "Sort by time in the current stage" },
  { key: "created_at", label: "Since intake", title: "Sort by time since intake" },
];

const STAGE_ORDER = ["intake", "jurisdictional", "triage", "review", "determination", "post_approval"];

function compare(a: QueueRow, b: QueueRow, key: SortKey): number {
  if (key === "current_stage") {
    return STAGE_ORDER.indexOf(a.current_stage ?? "") - STAGE_ORDER.indexOf(b.current_stage ?? "");
  }
  return String(a[key]).localeCompare(String(b[key]), undefined, {
    numeric: true,
    sensitivity: "base",
  });
}

/** Exported so the sort is a function and can be tested as one.
 *
 *  Nulls last in EITHER direction: an unassigned row or a missing protocol
 *  number is "no value", which is not smaller than every value — and a plain
 *  `reverse()` under `desc` would float them to the top. */
export function sortRows(rows: QueueRow[], sort: SortState): QueueRow[] {
  const out = [...rows];
  out.sort((a, b) => {
    if (sort.key !== "current_stage") {
      const av = a[sort.key];
      const bv = b[sort.key];
      if (av == null && bv == null) return 0;
      if (av == null) return 1;
      if (bv == null) return -1;
    }
    const c = compare(a, b, sort.key);
    return sort.dir === "asc" ? c : -c;
  });
  return out;
}

export function QueueTable({
  rows,
  assignables,
  onAssign,
  onClear,
  onClaim,
  currentUserId,
  busy = false,
  emptyText = "Nothing is waiting.",
}: {
  rows: QueueRow[];
  /** Present for the admin queue: enables the inline assign select. */
  assignables?: Assignable[];
  onAssign?: (submissionId: string, userId: string) => Promise<unknown>;
  onClear?: (submissionId: string) => Promise<unknown>;
  /** Present for an analyst: a Claim button on unassigned rows. */
  onClaim?: (submissionId: string) => Promise<unknown>;
  currentUserId?: string;
  busy?: boolean;
  emptyText?: string;
}) {
  const [sort, setSort] = useState<SortState>(DEFAULT_SORT);
  const sorted = useMemo(() => sortRows(rows, sort), [rows, sort]);
  const canAssign = Boolean(assignables && onAssign);

  const toggle = (key: SortKey) =>
    setSort((s) => (s.key === key ? { key, dir: s.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }));

  if (rows.length === 0) {
    return <p className="p-6 text-sm text-muted-foreground">{emptyText}</p>;
  }

  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground">
            {COLUMNS.map((c) => (
              <th key={c.key} scope="col" className="px-3 py-2 font-medium">
                <button
                  type="button"
                  onClick={() => toggle(c.key)}
                  title={c.title}
                  aria-sort={sort.key === c.key ? (sort.dir === "asc" ? "ascending" : "descending") : undefined}
                  className={cn(
                    "inline-flex items-center gap-1 hover:text-foreground",
                    sort.key === c.key && "text-foreground",
                  )}
                >
                  {c.label}
                  {sort.key === c.key && (
                    <span aria-hidden="true">{sort.dir === "asc" ? "▲" : "▼"}</span>
                  )}
                </button>
              </th>
            ))}
            {(canAssign || onClaim) && (
              <th scope="col" className="px-3 py-2 font-medium">
                <span className="sr-only">Actions</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody className="divide-y divide-border">
          {sorted.map((r) => (
            <tr
              key={r.submission_id}
              data-testid={`queue-row-${r.submission_id}`}
              className={cn("align-top transition-colors hover:bg-muted/40", r.live_run && "bg-info/5")}
            >
              <td className="px-3 py-2">
                <Link to={`/studies/${r.study_id}`} className="font-medium underline-offset-2 hover:underline">
                  {r.study_title}
                </Link>
                <div className="mt-0.5 flex flex-wrap gap-1 text-xs text-muted-foreground">
                  <span>{r.submission_kind.replace(/_/g, " ")}</span>
                  {r.live_run && (
                    <Badge variant="info" title="A run is in progress on this submission right now">
                      run in progress
                    </Badge>
                  )}
                  {r.settled && <Badge variant="pass">done</Badge>}
                </div>
              </td>
              <td className="px-3 py-2">
                {r.protocol_number ? <code>{r.protocol_number}</code> : <span className="text-muted-foreground">—</span>}
              </td>
              <td className="px-3 py-2">{r.pi_name}</td>
              <td className="px-3 py-2">
                {canAssign ? (
                  <div className="flex items-center gap-1">
                    <Select
                      aria-label={`Assignee for ${r.study_title}`}
                      title="Assign this submission"
                      className="h-8 min-w-[10rem]"
                      value={r.assignee_id ?? ""}
                      disabled={busy}
                      onChange={(e) => {
                        const userId = e.target.value;
                        const action = userId ? onAssign!(r.submission_id, userId) : onClear?.(r.submission_id);
                        action
                          ?.then(() => toast.success(userId ? "Assigned." : "Unassigned."))
                          .catch((err: unknown) =>
                            toast.error(err instanceof Error ? err.message : "Could not assign"),
                          );
                      }}
                    >
                      <option value="">unassigned</option>
                      {assignables!.map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.label}
                        </option>
                      ))}
                      {/* A snapshot name for someone no longer in the list —
                          deleted, or no longer in IRB Review — still shows. */}
                      {r.assignee_id && !assignables!.some((a) => a.id === r.assignee_id) && (
                        <option value={r.assignee_id}>{r.assignee_name ?? r.assignee_id}</option>
                      )}
                    </Select>
                  </div>
                ) : r.assignee_name ? (
                  <span>{r.assignee_name}</span>
                ) : (
                  <span className="text-muted-foreground">unassigned</span>
                )}
              </td>
              <td className="px-3 py-2">
                <Badge variant="outline">{r.current_stage ?? "not started"}</Badge>
              </td>
              <td className="px-3 py-2" title={new Date(r.stage_since).toLocaleString()}>
                {formatAge(r.stage_since)}
              </td>
              <td className="px-3 py-2" title={new Date(r.created_at).toLocaleString()}>
                {formatAge(r.created_at)}
              </td>
              {(canAssign || onClaim) && (
                <td className="px-3 py-2 text-right">
                  {onClaim && !r.assignee_id && (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={busy}
                      onClick={() =>
                        onClaim(r.submission_id)
                          .then(() => toast.success("Claimed."))
                          .catch((err: unknown) =>
                            toast.error(err instanceof Error ? err.message : "Could not claim"),
                          )
                      }
                    >
                      Claim
                    </Button>
                  )}
                  {onClaim && r.assignee_id && r.assignee_id === currentUserId && (
                    <span className="text-xs text-muted-foreground">yours</span>
                  )}
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
