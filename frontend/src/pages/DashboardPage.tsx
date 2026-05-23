import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useCreateSubmission, useSubmissions } from "@/hooks/useSubmissions";
import { cn } from "@/lib/utils";

export default function DashboardPage() {
  const submissions = useSubmissions();
  const create = useCreateSubmission();
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<string>("protocol");

  return (
    <div className="mx-auto max-w-5xl p-8">
      <header className="mb-8 flex items-baseline justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">IRB Explorer</h1>
          <p className="text-sm text-muted-foreground">
            6-stage advisory pipeline · v0.2 rebuild · R2
          </p>
        </div>
      </header>

      <Card className="mb-8">
        <CardHeader>
          <CardTitle>New submission</CardTitle>
          <CardDescription>
            Upload a protocol PDF to start the intake stage. Parse and PHI
            de-identification run in the background.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (!file) {
                toast.error("Choose a file first.");
                return;
              }
              create.mutate(
                { file, kind },
                {
                  onSuccess: (s) => {
                    toast.success(`Submission ${s.id.slice(0, 8)} created.`);
                    setFile(null);
                  },
                  onError: (err) =>
                    toast.error(err instanceof Error ? err.message : "Upload failed"),
                },
              );
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">File</span>
              <input
                type="file"
                accept=".pdf,.docx"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="text-sm"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Kind</span>
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
              >
                <option value="protocol">Protocol</option>
                <option value="application">Application</option>
                <option value="attachment">Attachment</option>
              </select>
            </label>
            <Button type="submit" disabled={!file || create.isPending}>
              {create.isPending ? "Uploading…" : "Upload"}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Submissions</CardTitle>
          <CardDescription>
            {submissions.data
              ? `${submissions.data.length} total · refreshing every 5s`
              : "Loading…"}
          </CardDescription>
        </CardHeader>
        <CardContent className="p-0">
          {submissions.error ? (
            <div className="p-6 text-sm text-destructive">
              {String(submissions.error)}
            </div>
          ) : !submissions.data || submissions.data.length === 0 ? (
            <div className="p-6 text-sm text-muted-foreground">
              No submissions yet. Upload a protocol above.
            </div>
          ) : (
            <ul className="divide-y divide-border">
              {submissions.data.map((s) => (
                <li key={s.id}>
                  <Link
                    to={`/submissions/${s.id}`}
                    className={cn(
                      "flex items-center justify-between gap-4 p-4 hover:bg-accent",
                    )}
                  >
                    <div>
                      <div className="font-mono text-xs text-muted-foreground">
                        {s.id}
                      </div>
                      <div className="mt-1 text-sm">
                        <span className="font-medium">
                          {s.document_count} document{s.document_count === 1 ? "" : "s"}
                        </span>
                        <span className="mx-2 text-muted-foreground">·</span>
                        <span className="text-muted-foreground">
                          {new Date(s.created_at).toLocaleString()}
                        </span>
                      </div>
                    </div>
                    <div className="flex gap-2 text-xs">
                      <span className="rounded-full bg-muted px-2 py-1 text-muted-foreground">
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
