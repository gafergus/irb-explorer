/**
 * Admin → Calibration.
 *
 * The review queue for analyst corrections proposed as teaching examples, and
 * the published sets they become.
 *
 * The screen is deliberately blunt about what approval means, because the
 * consequence is easy to under-estimate: an approved example is injected into
 * EVERY future prompt for that check, not applied to the case it came from.
 * The reviewer needs to know that before clicking, not after.
 */

import { useState } from "react";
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
  useCandidates,
  useExampleSets,
  usePublishSet,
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
        status === "approved" && "bg-emerald-500/10 text-emerald-700",
        status === "rejected" && "bg-muted text-muted-foreground",
        status === "pending" && "bg-amber-500/10 text-amber-700",
        status === "superseded" && "bg-muted text-muted-foreground",
      )}
    >
      {status}
    </span>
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
      toast.success("Approved and de-identified.");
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
        {candidate.phi_gate_passed && (
          <span className="text-xs text-emerald-700">de-identified</span>
        )}
      </div>

      <div className="space-y-1 text-sm">
        <p>
          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Situation
          </span>
          <br />
          {candidate.situation}
        </p>
        <p>
          <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Correct assessment
          </span>
          <br />
          {candidate.correct_behavior}
        </p>
      </div>

      {candidate.phi_gate_note && (
        <p className="text-xs text-muted-foreground">{candidate.phi_gate_note}</p>
      )}

      {pending && (
        <div className="space-y-2 border-t border-border pt-3">
          <p className="text-xs text-muted-foreground">
            Approving injects this into <strong>every future prompt</strong> for
            this check — not just the case it came from. The text is
            de-identified first, and approval is refused if that cannot be
            verified.
          </p>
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

function PublishPanel() {
  const approved = useCandidates("approved");
  const publish = usePublishSet();
  const [checkId, setCheckId] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const preview = useSetPreview(checkId || null);

  const eligible = (approved.data ?? []).filter(
    (c) => c.check_id === checkId && !c.promoted_to,
  );

  async function onPublish() {
    try {
      await publish.mutateAsync({ checkId, candidateIds: selected });
      toast.success("Published. This is now what the check is given.");
      setSelected([]);
    } catch (err) {
      toast.error(String(err));
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>Publish a set</CardTitle>
        <CardDescription>
          Freezes the selected examples into the exact text the check receives.
          Publishing replaces the previous set for that check.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-col gap-1">
          <Label htmlFor="publish-check">Check</Label>
          <input
            id="publish-check"
            value={checkId}
            onChange={(e) => {
              setCheckId(e.target.value);
              setSelected([]);
            }}
            placeholder="data_monitoring"
            className="h-9 rounded-md border border-border bg-background px-2 text-sm"
          />
        </div>

        {checkId && eligible.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No approved, unpublished examples for this check.
          </p>
        )}

        {eligible.map((c) => (
          <label
            key={c.id}
            className="flex items-start gap-2 text-sm"
            htmlFor={`pick-${c.id}`}
          >
            <input
              id={`pick-${c.id}`}
              type="checkbox"
              checked={selected.includes(c.id)}
              onChange={() =>
                setSelected((prev) =>
                  prev.includes(c.id)
                    ? prev.filter((x) => x !== c.id)
                    : [...prev, c.id],
                )
              }
            />
            <span>{c.situation}</span>
          </label>
        ))}

        <Button
          disabled={!checkId || selected.length === 0 || publish.isPending}
          onClick={onPublish}
        >
          {publish.isPending ? "Publishing…" : `Publish ${selected.length}`}
        </Button>

        {preview.data?.has_active_set && (
          <details>
            <summary className="cursor-pointer text-xs text-muted-foreground">
              Currently injected for {checkId} (v
              {preview.data.example_set_version})
            </summary>
            <pre className="mt-2 max-h-72 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-3 text-xs">
              {preview.data.rendered_block}
            </pre>
          </details>
        )}
      </CardContent>
    </Card>
  );
}

export default function LearningTab() {
  const [filter, setFilter] = useState("pending");
  const candidates = useCandidates(filter === "all" ? undefined : filter);
  const sets = useExampleSets();

  return (
    <div className="space-y-4">
      <div className="rounded-md border border-border bg-muted/30 p-4 text-sm">
        <p className="font-medium">
          What is approved here is taught to the model permanently.
        </p>
        <p className="mt-1 text-muted-foreground">
          An approved example is injected into every future prompt for its
          check, until someone replaces it. Text is de-identified before
          promotion and approval is refused if that cannot be verified — but
          de-identification is not judgement. Read what it says, not just
          whether it is clean.
        </p>
      </div>

      <Card>
        <CardHeader className="pb-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <CardTitle>Review queue</CardTitle>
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
              Nothing to review. Candidates appear when an analyst proposes a
              correction as a teaching example.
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
                  <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-xs font-medium text-emerald-700">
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
