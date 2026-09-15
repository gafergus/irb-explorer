/**
 * Admin → Calibration.
 *
 * "They need an easy way to see what was done and how it will be integrated."
 * — the SME, 2026-09-14, asking for the learning loop to be turned on with
 * administrators in the gate. This screen is that sentence, per candidate:
 *
 *   1. what the model said          (the finding or output, quoted)
 *   2. what the analyst changed it to (the rewrite or steer, verbatim)
 *   3. what approving does           (the calibration example it becomes,
 *                                     rendered exactly as the check prompt
 *                                     will carry it, and which check)
 *
 * The third panel is the SME's whole ask, so it is text from the server —
 * rendered by the same functions the runner uses — not a description of what
 * approval means. Approval is one step and publishing is a second, so the
 * screen also counts approvals that are not live yet and offers the publish
 * per check.
 *
 * Nothing here is shown to an analyst. Calibration examples are inputs to the
 * model and material for the admin; a review surface fetching them would turn
 * transparency into influence (tests/learning/test_api_and_safety.py).
 */

import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { cn } from "@/lib/utils";
import { REASON_CODES } from "@/components/review-shared";
import {
  useApproveCandidate,
  useCandidateEffect,
  useCandidates,
  useExampleSets,
  useLearningStatus,
  usePublishApproved,
  usePublishable,
  useRejectCandidate,
  useSetPreview,
} from "@/hooks/useLearning";
import type { components } from "@/api/types.gen";

type CandidateOut = components["schemas"]["CandidateOut"];

function StatusPill({ status }: { status: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        status === "approved" && "bg-success/10 text-success",
        status === "rejected" && "bg-muted text-muted-foreground",
        status === "pending" && "bg-warning/10 text-warning",
        status === "superseded" && "bg-muted text-muted-foreground",
      )}
    >
      {status}
    </span>
  );
}

function PanelHeading({ children }: { children: ReactNode }) {
  return (
    <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
      {children}
    </p>
  );
}

/** Panel 3: the exact text approving this candidate would put in the prompt. */
function EffectPanel({ candidate }: { candidate: CandidateOut }) {
  const effect = useCandidateEffect(candidate.check_id ? candidate.id : null);

  if (!candidate.check_id) {
    return (
      <div className="space-y-1">
        <PanelHeading>What approving does</PanelHeading>
        <p className="text-sm text-muted-foreground">
          This candidate names no check, so there is nothing to inject it
          into. Reject it, or propose it again against a check.
        </p>
      </div>
    );
  }
  if (effect.isLoading) {
    return (
      <div className="space-y-1">
        <PanelHeading>What approving does</PanelHeading>
        <p className="text-sm text-muted-foreground">Rendering…</p>
      </div>
    );
  }
  if (effect.error || !effect.data) {
    return (
      <div className="space-y-1">
        <PanelHeading>What approving does</PanelHeading>
        <p className="text-sm text-destructive">{String(effect.error)}</p>
      </div>
    );
  }
  const e = effect.data;
  return (
    <div className="space-y-2" data-testid="effect-panel">
      <PanelHeading>What approving does</PanelHeading>
      <p className="text-sm">
        Becomes <b>Example {e.example_number}</b> for{" "}
        <b>{e.check_label}</b>{" "}
        <code className="rounded bg-muted px-1 py-0.5 text-xs">{e.check_id}</code>
        {e.active_example_count > 0
          ? `, alongside the ${e.active_example_count} already live (v${e.active_version})`
          : ", the first example for this check"}
        . It is injected into every future run of that check, once published.
      </p>
      {!e.de_identified && (
        <p className="text-xs text-warning">
          This text has not been de-identified yet. Approval runs that first
          and may change the wording; what is published is the cleared text.
        </p>
      )}
      <details open>
        <summary className="cursor-pointer text-xs text-muted-foreground">
          The prompt slot as the check will receive it
        </summary>
        <pre
          className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-3 text-xs"
          data-testid="prompt-slot"
        >
          {e.prompt_slot}
        </pre>
      </details>
    </div>
  );
}

function CandidateCard({ candidate }: { candidate: CandidateOut }) {
  const approve = useApproveCandidate();
  const reject = useRejectCandidate();
  const [reasonCode, setReasonCode] = useState("");
  const [rejecting, setRejecting] = useState(false);
  const pending = candidate.status === "pending";

  async function onApprove() {
    try {
      await approve.mutateAsync(candidate.id);
      toast.success("Approved. Publish it below to make it live.");
    } catch (err) {
      // The PHI gate refusing is the expected failure here, and its message
      // tells the reviewer what to do. Surface it whole.
      toast.error(String(err), { duration: 10000 });
    }
  }

  async function onReject() {
    try {
      await reject.mutateAsync({ candidateId: candidate.id, reasonCode });
      toast.success("Rejected. The text goes no further.");
      setRejecting(false);
    } catch (err) {
      toast.error(String(err));
    }
  }

  const source = candidate.source_feedback_id
    ? "from an analyst steer"
    : candidate.element_type === "finding"
      ? "from an analyst rewrite"
      : "proposed by hand";

  return (
    <div className="space-y-3 rounded-md border border-border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={candidate.status} />
        <span className="rounded bg-muted px-1.5 py-0.5 text-xs">
          {candidate.kind.replace(/_/g, " ")}
        </span>
        {candidate.check_id && (
          <code className="rounded bg-muted px-1 py-0.5 text-xs">
            {candidate.check_id}
          </code>
        )}
        <span className="text-xs text-muted-foreground">{source}</span>
        {candidate.created_by_name && (
          <span className="text-xs text-muted-foreground">
            · {candidate.created_by_name}
          </span>
        )}
        {candidate.phi_gate_passed && (
          <span className="text-xs text-success">de-identified</span>
        )}
      </div>

      <div className="grid gap-4 md:grid-cols-3">
        <div className="space-y-1">
          <PanelHeading>What the model said</PanelHeading>
          <p className="whitespace-pre-wrap text-sm">{candidate.situation}</p>
        </div>
        <div className="space-y-1">
          <PanelHeading>What the analyst changed it to</PanelHeading>
          <p className="whitespace-pre-wrap text-sm">
            {candidate.correct_behavior}
          </p>
        </div>
        {pending ? (
          <EffectPanel candidate={candidate} />
        ) : (
          <div className="space-y-1">
            <PanelHeading>Outcome</PanelHeading>
            <p className="text-sm text-muted-foreground">
              {candidate.status}
              {candidate.review_reason_code
                ? ` (${candidate.review_reason_code.replace(/_/g, " ")})`
                : ""}
              {candidate.reviewed_by_name ? ` by ${candidate.reviewed_by_name}` : ""}
              {candidate.promoted_to ? " · published" : ""}
            </p>
          </div>
        )}
      </div>

      {candidate.phi_gate_note && (
        <p className="text-xs text-muted-foreground">{candidate.phi_gate_note}</p>
      )}

      {pending && (
        <div className="space-y-2 border-t border-border pt-3">
          {!rejecting ? (
            <div className="flex gap-2">
              <Button size="sm" disabled={approve.isPending} onClick={onApprove}>
                {approve.isPending ? "Checking…" : "Approve"}
              </Button>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setRejecting(true)}
              >
                Reject
              </Button>
            </div>
          ) : (
            <div className="flex flex-wrap items-end gap-2">
              <div className="flex flex-col gap-1">
                <Label htmlFor={`reason-${candidate.id}`}>Reason</Label>
                <select
                  id={`reason-${candidate.id}`}
                  aria-label="Rejection reason"
                  title="Rejection reason"
                  value={reasonCode}
                  onChange={(e) => setReasonCode(e.target.value)}
                  className="h-9 rounded-md border border-border bg-background px-2 text-sm"
                >
                  <option value="">— select —</option>
                  {REASON_CODES.map((rc) => (
                    <option key={rc.value} value={rc.value}>
                      {rc.label}
                    </option>
                  ))}
                </select>
              </div>
              <Button
                size="sm"
                variant="destructive"
                disabled={!reasonCode || reject.isPending}
                onClick={onReject}
              >
                Confirm reject
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setRejecting(false)}>
                Cancel
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

/** One check with approvals waiting: the count, and the button that makes
 *  them live. Publishing keeps what is already live and adds the new. */
function PublishRow({
  row,
}: {
  row: components["schemas"]["PublishableOut"];
}) {
  const publish = usePublishApproved();
  const preview = useSetPreview(row.check_id);

  async function onPublish() {
    try {
      await publish.mutateAsync(row.check_id);
      toast.success(`Published. ${row.check_label} now runs with these examples.`);
    } catch (err) {
      toast.error(String(err));
    }
  }

  return (
    <li className="space-y-2 py-3" data-testid={`publish-${row.check_id}`}>
      <div className="flex flex-wrap items-center gap-3">
        <code className="rounded bg-muted px-1 py-0.5 text-xs">{row.check_id}</code>
        <span className="text-sm">{row.check_label}</span>
        <span className="rounded-full bg-warning/10 px-2 py-0.5 text-xs font-medium text-warning">
          {row.unpublished_approved} approved, not yet live
        </span>
        <span className="text-xs text-muted-foreground">
          {row.active_version
            ? `v${row.active_version} live with ${row.active_example_count}`
            : "nothing live yet"}
        </span>
        <Button size="sm" disabled={publish.isPending} onClick={onPublish}>
          {publish.isPending
            ? "Publishing…"
            : `Publish ${row.unpublished_approved} to this check`}
        </Button>
      </div>
      {preview.data?.has_active_set && (
        <details>
          <summary className="cursor-pointer text-xs text-muted-foreground">
            Currently injected (v{preview.data.example_set_version})
          </summary>
          <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-3 text-xs">
            {preview.data.rendered_block}
          </pre>
        </details>
      )}
    </li>
  );
}

function PublishPanel() {
  const publishable = usePublishable();
  const waiting = (publishable.data ?? []).reduce(
    (n, r) => n + r.unpublished_approved,
    0,
  );

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>
          Publish{" "}
          {waiting > 0 && (
            <span className="ml-1 rounded-full bg-warning/10 px-2 py-0.5 text-sm font-medium text-warning">
              {waiting} unpublished
            </span>
          )}
        </CardTitle>
        <CardDescription>
          Approval is your judgement; publishing is what the model sees. A
          publish freezes the check's examples — what is already live plus the
          new approvals — into the exact text every future run of that check
          receives.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {publishable.isLoading && (
          <p className="text-sm text-muted-foreground">Loading…</p>
        )}
        {publishable.data?.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nothing waiting. Every approved example is live.
          </p>
        )}
        <ul className="divide-y divide-border">
          {publishable.data?.map((row) => (
            <PublishRow key={row.check_id} row={row} />
          ))}
        </ul>
      </CardContent>
    </Card>
  );
}

export default function LearningTab() {
  const [filter, setFilter] = useState("pending");
  const status = useLearningStatus();
  const candidates = useCandidates(filter === "all" ? undefined : filter);
  const sets = useExampleSets();

  return (
    <div className="space-y-4">
      {status.data && !status.data.enabled && (
        <div
          className="rounded-md border border-warning/40 bg-warning/10 p-4 text-sm"
          data-testid="learning-off"
        >
          <p className="font-medium">The learning loop is off.</p>
          <p className="mt-1 text-muted-foreground">{status.data.reason}</p>
        </div>
      )}

      <div className="rounded-md border border-border bg-muted/30 p-4 text-sm">
        <p className="font-medium">
          What is approved and published here is taught to the model.
        </p>
        <p className="mt-1 text-muted-foreground">
          Each pending item shows what the model said, what the analyst
          changed it to, and — as the exact prompt text — what approving it
          does. An approved example is injected into every future run of its
          check once published, until someone replaces it. Text is
          de-identified before it can be published, but de-identification is
          not judgement: read what it says, not just whether it is clean.
        </p>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Analyst corrections</CardTitle>
            <select
              aria-label="Filter by status"
              title="Filter by status"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              className="h-8 rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="pending">Pending</option>
              <option value="approved">Approved</option>
              <option value="rejected">Rejected</option>
              <option value="all">All</option>
            </select>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {candidates.isLoading && (
            <p className="text-sm text-muted-foreground">Loading queue…</p>
          )}
          {candidates.data?.length === 0 && (
            <p className="text-sm text-muted-foreground">
              Nothing to review. Corrections arrive here when an analyst
              rewrites a finding or steers a check while the loop is on.
            </p>
          )}
          {candidates.data?.map((c) => (
            <CandidateCard key={c.id} candidate={c} />
          ))}
        </CardContent>
      </Card>

      <PublishPanel />

      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Published sets</CardTitle>
        </CardHeader>
        <CardContent>
          {sets.data?.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No sets published. Checks run on the shipped prompts alone.
            </p>
          )}
          <ul className="divide-y divide-border">
            {sets.data?.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-3 py-2">
                <code className="rounded bg-muted px-1 py-0.5 text-xs">
                  {s.check_id}
                </code>
                <span className="text-sm">v{s.version}</span>
                <span className="text-xs text-muted-foreground">
                  {s.example_count} example{s.example_count === 1 ? "" : "s"}
                </span>
                <code className="text-xs text-muted-foreground">
                  {s.content_sha256.slice(0, 8)}
                </code>
                {s.active && (
                  <span className="rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">
                    active
                  </span>
                )}
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
