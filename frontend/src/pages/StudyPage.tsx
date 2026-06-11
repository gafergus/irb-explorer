import { useParams, Link } from "react-router-dom";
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
import { StageStepper, type Stage, type StageName } from "@/components/StageStepper";
import { useStudy, useSubmitForReview } from "@/hooks/useStudies";
import { cn } from "@/lib/utils";

const STATUS_TONE: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  active: "bg-emerald-500/10 text-emerald-700",
  closed: "bg-slate-200 text-slate-700",
};

const READY_PARSE = "done";
const READY_DEID = new Set(["done", "needs_human_review"]);

export default function StudyPage() {
  const { id } = useParams<{ id: string }>();
  const q = useStudy(id);
  const submit = useSubmitForReview(id ?? "");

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

  return (
    <div className="mx-auto max-w-5xl p-8 space-y-6">
      <header className="flex items-baseline justify-between">
        <div>
          <Link
            to="/"
            className="text-xs text-muted-foreground hover:underline"
          >
            ← Dashboard
          </Link>
          <h1 className="mt-1 text-2xl font-semibold tracking-tight">
            {study.title}
          </h1>
          <p className="text-sm text-muted-foreground">
            PI: {study.pi_name} ·{" "}
            <span className="font-mono">{study.id.slice(0, 8)}</span>
          </p>
          {study.description && (
            <p className="mt-2 max-w-xl text-sm text-muted-foreground">
              {study.description}
            </p>
          )}
        </div>
        <span
          className={cn(
            "rounded-full px-3 py-1 text-xs font-medium",
            STATUS_TONE[study.status] ?? STATUS_TONE.draft,
          )}
        >
          {study.status}
        </span>
      </header>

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
