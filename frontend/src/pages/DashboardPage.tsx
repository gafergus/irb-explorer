import { Link } from "react-router-dom";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useStudies } from "@/hooks/useStudies";
import { cn } from "@/lib/utils";

const STATUS_TONE: Record<string, string> = {
  draft: "bg-muted text-muted-foreground",
  active: "bg-emerald-500/10 text-emerald-700",
  closed: "bg-slate-200 text-slate-700",
};

export default function DashboardPage() {
  const studies = useStudies();

  return (
    <div className="mx-auto max-w-5xl p-8">
      <header className="mb-8 flex items-baseline justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">IRB Explorer</h1>
          <p className="text-sm text-muted-foreground">
            6-stage advisory pipeline · v0.3
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button asChild variant="outline">
            <Link to="/docs">Docs</Link>
          </Button>
          <Button asChild variant="outline">
            <Link to="/admin">Admin</Link>
          </Button>
          <Button asChild>
            <Link to="/studies/new">New Study</Link>
          </Button>
        </div>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Studies</CardTitle>
          <CardDescription>
            {studies.data
              ? `${studies.data.length} total · refreshing every 5s`
              : "Loading…"}
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {studies.error ? (
            <div className="p-6 text-sm text-destructive">
              {String(studies.error)}
            </div>
          ) : !studies.data || studies.data.length === 0 ? (
            <div className="p-6 text-sm text-muted-foreground">
              No studies yet. Click <strong>New Study</strong> to begin.
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {studies.data.map((s) => (
                <li key={s.id}>
                  <Link
                    to={`/studies/${s.id}`}
                    className={cn(
                      "flex items-center justify-between gap-4 p-4 hover:bg-accent",
                    )}
                  >
                    <div>
                      <div className="text-base font-medium">{s.title}</div>
                      <div className="mt-1 text-xs text-muted-foreground">
                        {s.pi_name} ·{" "}
                        <span className="font-mono">{s.id.slice(0, 8)}</span> ·{" "}
                        {s.document_count} document
                        {s.document_count === 1 ? "" : "s"} ·{" "}
                        {new Date(s.created_at).toLocaleString()}
                      </div>
                    </div>
                    <div className="flex gap-2 text-xs">
                      <span
                        className={cn(
                          "rounded-full px-2 py-1 font-medium",
                          STATUS_TONE[s.status] ?? STATUS_TONE.draft,
                        )}
                      >
                        {s.status}
                      </span>
                      <span className="rounded-full border border-border px-2 py-1">
                        stage: {s.current_stage ?? "—"}
                      </span>
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
