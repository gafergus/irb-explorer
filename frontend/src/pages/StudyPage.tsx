import { useParams, Link } from "react-router-dom";
import { PageHeader } from "@/components/AppShell";
import { Badge, type BadgeVariant } from "@/components/ui/badge";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { DocumentsPanel } from "@/components/DocumentsPanel";
import { JurisdictionalPanel } from "@/components/JurisdictionalPanel";
import { TriagePanel } from "@/components/TriagePanel";
import { ReviewPanel } from "@/components/ReviewPanel";
import { DeterminationPanel } from "@/components/DeterminationPanel";
import { StageStepper, type Stage, type StageName } from "@/components/StageStepper";
import { AuditPanel } from "@/components/audit/AuditPanel";
import { ProtocolNumber } from "@/components/ProtocolNumber";
import { useIsAnyModuleAdmin } from "@/api/roles";
import { useCurrentUser } from "@/hooks/useAdmin";
import { useSetAssignee } from "@/hooks/useQueue";
import { useStudy, useSubmitForReview } from "@/hooks/useStudies";

/** Study status → semantic badge. Never a raw colour: see tailwind.config.ts. */
const STATUS_VARIANT: Record<string, BadgeVariant> = {
  draft: "neutral",
  active: "pass",
  closed: "info",
};

const READY_PARSE = "done";
const READY_DEID = new Set(["done", "needs_human_review"]);

export default function StudyPage() {
  const { id } = useParams<{ id: string }>();
  const q = useStudy(id);
  const submit = useSubmitForReview(id ?? "");
  const me = useCurrentUser();
  // The audit trail is `require_any_module_admin` on the server; offering
  // the panel to an analyst would render a 403. Same rule as the admin tab.
  const canReadAudit = useIsAnyModuleAdmin();
  const claim = useSetAssignee();

  if (q.isLoading)
    return <div className="p-8 text-muted-foreground">Loading…</div>;
  if (q.error || !q.data)
    return (
      <div className="p-8">
        <p className="text-sm text-destructive">
          {q.error ? String(q.error) : "Study not found."}
        </p>
        <Link to="/" className="mt-2 inline-block text-sm underline">
          Back to dashboard
        </Link>
      </div>
    );

  const study = q.data;
  const isDraft = study.status === "draft";
  const submission = study.submissions[0];
  const readyDocs = (submission?.documents ?? []).filter(
    (d) => d.parse_status === READY_PARSE && READY_DEID.has(d.deid_status),
  );
  const canSubmit = readyDocs.length >= 1 && !submit.isPending;

  const stages: Stage[] = (submission?.stages ?? []).map((s) => ({
    name: s.stage_name as StageName,
    applicability: s.applicability as Stage["applicability"],
    completedAt: s.completed_at ?? null,
  }));

  // Intake is complete when the intake stage has a completed_at timestamp.
  const intakeStage = (submission?.stages ?? []).find(
    (s) => s.stage_name === "intake",
  );
  const intakeComplete = !!intakeStage?.completed_at;

  // Show the jurisdictional panel once the study is no longer a draft (has a submission).
  const showJurisdictional = !isDraft && !!submission;

  // Triage stage applicability — derive from the submission's stages array.
  // The panel is shown whenever the triage stage is applicable (i.e. the
  // jurisdictional gates passed).  When the stage is not_applicable (short-
  // circuited by Stage 2) the panel hides itself entirely.
  const triageStage = (submission?.stages ?? []).find(
    (s) => s.stage_name === "triage",
  );
  const triageApplicable =
    !isDraft &&
    !!submission &&
    triageStage?.applicability === "applicable";
  // Show the TriagePanel when the submission exists and the triage stage is
  // tracked (present) — the panel itself gates on triageApplicable to hide
  // when not_applicable; we render it whenever the stage row exists so it can
  // surface a loading state correctly.
  const showTriage = !isDraft && !!submission && !!triageStage;

  // Review stage applicability — derive from the submission's stages array,
  // mirroring the triage derivation. The review stage becomes `applicable`
  // only after triage is confirmed; it is `not_applicable` when short-
  // circuited at Stage 2. The panel itself gates on `reviewApplicable` to hide
  // when not applicable; we render it whenever the stage row exists so it can
  // surface its loading state correctly.
  const reviewStage = (submission?.stages ?? []).find(
    (s) => s.stage_name === "review",
  );
  const reviewApplicable =
    !isDraft &&
    !!submission &&
    reviewStage?.applicability === "applicable";
  const showReview = !isDraft && !!submission && !!reviewStage;

  // Determination (Stage 5) — reachable once the review stage is complete or the
  // determination stage has already been activated.
  const determinationStage = (submission?.stages ?? []).find(
    (s) => s.stage_name === "determination",
  );
  const reviewComplete = !!reviewStage?.completed_at;
  const showDetermination =
    !isDraft &&
    !!submission &&
    !!determinationStage &&
    (reviewComplete || determinationStage.applicability === "applicable");

  return (
    <div className="space-y-6">
      <PageHeader
        title={study.title}
        description={`PI: ${study.pi_name} · ${study.id.slice(0, 8)}`}
        back={{ to: "/", label: "Studies" }}
        actions={
          <Badge variant={STATUS_VARIANT[study.status] ?? "neutral"}>
            {study.status}
          </Badge>
        }
      />
      {/* The office's own facts about the study: its protocol number, and
          who is working it. Both live on the header because they are how
          IRB staff refer to a study — "who has 0412?" — not in a panel. */}
      <div className="-mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <span className="inline-flex items-center gap-1">
          <span className="text-muted-foreground">Protocol #</span>
          <ProtocolNumber
            studyId={study.id}
            value={study.protocol_number}
            editable={study.status !== "closed"}
          />
        </span>
        {submission && (
          <span className="inline-flex items-center gap-1">
            <span className="text-muted-foreground">Assigned to</span>
            {submission.assignee_name ? (
              <span data-testid="study-assignee">{submission.assignee_name}</span>
            ) : (
              <span className="text-muted-foreground" data-testid="study-assignee">
                nobody
              </span>
            )}
            {/* Self-claim, the analyst's one door (decision D3). Reassigning
                what a colleague holds is an administrator's act, on the
                queue. */}
            {!submission.assignee_id && me.data && study.status !== "closed" && (
              <Button
                size="sm"
                variant="outline"
                className="h-6 px-2 text-xs"
                disabled={claim.isPending}
                onClick={() =>
                  claim.mutate(
                    { submissionId: submission.id, userId: me.data!.id },
                    {
                      onSuccess: () => {
                        toast.success("Claimed.");
                        q.refetch();
                      },
                      onError: (err) =>
                        toast.error(err instanceof Error ? err.message : "Could not claim"),
                    },
                  )
                }
              >
                Claim
              </Button>
            )}
          </span>
        )}
      </div>
      {study.description && (
        <p className="max-w-prose text-sm text-muted-foreground">
          {study.description}
        </p>
      )}

      {!isDraft && submission && stages.length > 0 && (
        <StageStepper stages={stages} />
      )}

      <DocumentsPanel study={study} />

      {showJurisdictional && (
        <JurisdictionalPanel
          submissionId={submission.id}
          studyId={study.id}
          intakeComplete={intakeComplete}
        />
      )}

      {showTriage && (
        <TriagePanel
          submissionId={submission.id}
          studyId={study.id}
          triageApplicable={triageApplicable}
        />
      )}

      {showReview && (
        <ReviewPanel
          submissionId={submission.id}
          studyId={study.id}
          reviewApplicable={reviewApplicable}
        />
      )}

      {showDetermination && (
        <DeterminationPanel
          submissionId={submission.id}
          studyId={study.id}
          reviewComplete={reviewComplete}
        />
      )}

      {/* This submission's own trail — the audit panel pinned to it (SME
          round two, item 4). Reachable from the record it describes rather
          than only from Admin → Records → Audit. */}
      {canReadAudit && submission && (
        <Card>
          <CardHeader>
            <CardTitle>Audit trail</CardTitle>
          </CardHeader>
          <CardContent>
            <AuditPanel submissionId={submission.id} />
          </CardContent>
        </Card>
      )}

      {isDraft && (
        <Card>
          <CardHeader>
            <CardTitle>Submit for review</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-wrap items-center gap-4">
            <p className="text-sm text-muted-foreground">
              {readyDocs.length} document{readyDocs.length === 1 ? "" : "s"} ready
              (parsed + de-identified). At least one is required to submit.
            </p>
            <Button
              disabled={!canSubmit}
              onClick={() =>
                submit.mutate(undefined, {
                  onSuccess: () => toast.success("Submitted for review."),
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Submit failed",
                    ),
                })
              }
            >
              {submit.isPending ? "Submitting…" : "Submit for review"}
            </Button>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
