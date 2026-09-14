import { useState } from "react";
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
import { GettingStarted } from "@/components/GettingStarted";
import { MyQueue } from "@/components/queue/MyQueue";
import { useArchiveStudy, useStudies } from "@/hooks/useStudies";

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
  const [showArchived, setShowArchived] = useState(false);
  const studies = useStudies(showArchived);
  const archive = useArchiveStudy();

  return (
    <>
      <PageHeader
        title="Studies"
        description="Every submission under review, and the stage it has reached."
        actions={
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              onClick={() => setShowArchived((v) => !v)}
              title={
                showArchived
                  ? "Back to the active studies"
                  : "Studies you have archived. Archiving only hides a study; it changes nothing about its record."
              }
            >
              {showArchived ? "Active studies" : "Archive"}
            </Button>
            <Button asChild>
              <Link to="/studies/new">New study</Link>
            </Button>
          </div>
        }
      />

      {/* Above the study list on purpose: someone who cannot run a review yet
       *  needs to know that before they scroll a list of studies. It hides
       *  itself once nothing is outstanding. */}
      {!showArchived && <GettingStarted />}

      {/* The analyst's own queue, and the pool they may claim from. Renders
          nothing for a caller with no role in IRB Review. */}
      {!showArchived && <MyQueue />}

      <Card>
        <CardHeader>
          <CardTitle>{showArchived ? "Archived studies" : "All studies"}</CardTitle>
          <CardDescription>
            {studies.data
              ? `${studies.data.length} ${showArchived ? "archived" : "total"} · refreshing every 5s`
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
              {showArchived ? (
                <EmptyState
                  title="Nothing archived"
                  description="Archiving tidies a study out of the list without changing its record. Anything you archive appears here, and can be restored in one click."
                />
              ) : (
                <EmptyState
                  title="No studies yet"
                  description="Start one to begin intake — upload the application and protocol, and the pipeline picks it up from there."
                  action={
                    <Button asChild>
                      <Link to="/studies/new">New study</Link>
                    </Button>
                  }
                />
              )}
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {studies.data.map((s) => (
                <li
                  key={s.id}
                  className="flex items-center gap-2 pr-3 transition-colors hover:bg-muted/60"
                >
                  {/* The archive control sits OUTSIDE the link. A <button>
                      nested in an <a> is ambiguous to click and invalid HTML;
                      keeping them siblings means neither steals the other's
                      target. */}
                  <Link
                    to={`/studies/${s.id}`}
                    className="flex min-w-0 flex-1 items-center justify-between gap-4 p-4"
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
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={archive.isPending}
                    onClick={() =>
                      archive.mutate({ id: s.id, archived: !showArchived })
                    }
                    title={
                      showArchived
                        ? "Restore this study to the active list"
                        : "Hide this study from the list. Reversible, and it changes nothing about the study itself."
                    }
                  >
                    {showArchived ? "Restore" : "Archive"}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </>
  );
}
