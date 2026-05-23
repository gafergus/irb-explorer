import { Link, useParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { StageStepper, type Stage, type StageName } from "@/components/StageStepper";
import { IntakePanel } from "@/components/IntakePanel";
import { useSubmission } from "@/hooks/useSubmissions";

export default function SubmissionPage() {
  const { id } = useParams<{ id: string }>();
  const { data, error, isLoading } = useSubmission(id);

  if (isLoading) {
    return (
      <div className="mx-auto max-w-5xl p-8">
        <p className="text-sm text-muted-foreground">Loading…</p>
      </div>
    );
  }
  if (error || !data) {
    return (
      <div className="mx-auto max-w-5xl p-8 space-y-4">
        <Card>
          <CardHeader>
            <CardTitle>Submission not found</CardTitle>
            <CardDescription>{String(error ?? "Unknown error")}</CardDescription>
          </CardHeader>
          <CardContent>
            <Button asChild variant="outline">
              <Link to="/">Back to dashboard</Link>
            </Button>
          </CardContent>
        </Card>
      </div>
    );
  }

  const stages: Stage[] = (data.stages ?? []).map((s) => ({
    name: s.stage_name as StageName,
    applicability: s.applicability as Stage["applicability"],
    completedAt: s.completed_at ?? null,
  }));

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-8">
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-mono text-sm text-muted-foreground">{data.id}</h1>
          <p className="mt-1 text-sm">
            <span className="font-medium">{data.status}</span>
            <span className="mx-2 text-muted-foreground">·</span>
            <span className="text-muted-foreground">
              created {new Date(data.created_at).toLocaleString()}
            </span>
          </p>
        </div>
        <Button asChild variant="outline" size="sm">
          <Link to="/">All submissions</Link>
        </Button>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Pipeline progress</CardTitle>
          <CardDescription>
            Click any stage to inspect. Skipped stages remain clickable so the
            analyst can see why they were short-circuited.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <StageStepper stages={stages} currentStage={data.current_stage as StageName | undefined} />
        </CardContent>
      </Card>

      <IntakePanel detail={data} />
    </div>
  );
}
