import { Link } from "react-router-dom";

import { PageHeader } from "@/components/AppShell";
import { Badge, type BadgeVariant } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Alert } from "@/components/ui/alert";
import { Skeleton } from "@/components/ui/skeleton";
import { useStudies } from "@/hooks/useStudies";

/** Study status → semantic badge. Never a raw colour: see tailwind.config.ts. */
const STATUS_VARIANT: Record<string, BadgeVariant> = {
  draft: "neutral",
  active: "pass",
  closed: "info",
};

function StudyRowSkeleton() {
  return (
    <li className="flex items-center justify-between gap-4 p-4">
      <div className="w-full space-y-2">
        <Skeleton className="h-4 w-1/3" />
        <Skeleton className="h-3 w-2/3" />
      </div>
      <Skeleton className="h-6 w-16 shrink-0 rounded-full" />
    </li>
  );
}

export default function DashboardPage() {
  const studies = useStudies();

  return (
    <>
      <PageHeader
        title="Studies"
        description="Every submission under review, and the stage it has reached."
        actions={
          <Button asChild>
            <Link to="/studies/new">New study</Link>
          </Button>
        }
      />

      <Card>
        <CardHeader>
          <CardTitle>All studies</CardTitle>
          <CardDescription>
            {studies.data
              ? `${studies.data.length} total · refreshing every 5s`
              : "Loading…"}
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {studies.error ? (
            <div className="p-6">
              <Alert tone="fail" title="Could not load studies">
                {String(studies.error)}. Check that the backend is running, then
                reload.
              </Alert>
            </div>
          ) : studies.isLoading ? (
            <ul className="divide-y divide-border">
              <StudyRowSkeleton />
              <StudyRowSkeleton />
              <StudyRowSkeleton />
            </ul>
          ) : !studies.data || studies.data.length === 0 ? (
            <div className="p-6">
              <EmptyState
                title="No studies yet"
                description="Start one to begin intake — upload the application and protocol, and the pipeline picks it up from there."
                action={
                  <Button asChild>
                    <Link to="/studies/new">New study</Link>
                  </Button>
                }
              />
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {studies.data.map((s) => (
                <li key={s.id}>
                  <Link
                    to={`/studies/${s.id}`}
                    className="flex items-center justify-between gap-4 p-4 transition-colors hover:bg-muted/60"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-base font-medium">
                        {s.title}
                      </div>
                      <div className="mt-1 text-xs text-muted-foreground">
                        {s.pi_name} · <code>{s.id.slice(0, 8)}</code> ·{" "}
                        {s.document_count} document
                        {s.document_count === 1 ? "" : "s"} ·{" "}
                        {new Date(s.created_at).toLocaleString()}
                      </div>
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Badge variant={STATUS_VARIANT[s.status] ?? "neutral"}>
                        {s.status}
                      </Badge>
                      <Badge variant="outline">
                        {s.current_stage ?? "not started"}
                      </Badge>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </>
  );
}
