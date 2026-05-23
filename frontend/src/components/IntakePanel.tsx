import type { SubmissionDetail } from "@/api/client";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { cn } from "@/lib/utils";

interface Props {
  detail: SubmissionDetail;
}

const TERMINAL_PARSE = new Set(["done", "failed"]);
const TERMINAL_DEID = new Set(["done", "failed", "needs_human_review"]);

export function IntakePanel({ detail }: Props) {
  const docs = detail.documents ?? [];
  return (
    <Card>
      <CardHeader>
        <CardTitle>Stage 1 · Intake</CardTitle>
        <CardDescription>
          Parsing and PHI de-identification run in the background. Span counts
          appear once de-identification finishes.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {docs.length === 0 ? (
          <p className="text-sm text-muted-foreground">No documents.</p>
        ) : (
          docs.map((d) => {
            const parseDone = TERMINAL_PARSE.has(d.parse_status);
            const deidDone = TERMINAL_DEID.has(d.deid_status);
            return (
              <div
                key={d.id}
                className="rounded-md border border-border p-4 text-sm"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <div>
                    <div className="font-medium">{d.filename}</div>
                    <div className="text-xs text-muted-foreground">
                      {d.kind} · {new Date(d.created_at).toLocaleTimeString()}
                    </div>
                  </div>
                  <div className="flex flex-wrap gap-2 text-xs">
                    <Pill label="parse" value={d.parse_status} done={parseDone} />
                    <Pill label="de-id" value={d.deid_status} done={deidDone} />
                  </div>
                </div>

                {(d.parse_error || d.deid_error) && (
                  <div className="mt-3 rounded-md bg-destructive/10 p-2 text-xs text-destructive">
                    {d.parse_error && (
                      <div>
                        <span className="font-medium">parse:</span> {d.parse_error}
                      </div>
                    )}
                    {d.deid_error && (
                      <div>
                        <span className="font-medium">de-id:</span> {d.deid_error}
                      </div>
                    )}
                  </div>
                )}

                {(d.presidio_span_count ?? 0) > 0 || (d.llm_added_span_count ?? 0) > 0 ? (
                  <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-xs">
                    {d.presidio_span_count !== null &&
                      d.presidio_span_count !== undefined && (
                        <div>
                          <dt className="inline text-muted-foreground">
                            Presidio spans:{" "}
                          </dt>
                          <dd className="inline font-medium">
                            {d.presidio_span_count}
                          </dd>
                        </div>
                      )}
                    {d.llm_added_span_count !== null &&
                      d.llm_added_span_count !== undefined && (
                        <div>
                          <dt className="inline text-muted-foreground">
                            LLM-added spans:{" "}
                          </dt>
                          <dd className="inline font-medium">
                            {d.llm_added_span_count}
                          </dd>
                        </div>
                      )}
                  </dl>
                ) : null}
              </div>
            );
          })
        )}
      </CardContent>
    </Card>
  );
}

function Pill({
  label,
  value,
  done,
}: {
  label: string;
  value: string;
  done: boolean;
}) {
  const failed = value === "failed" || value === "needs_human_review";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2 py-1 font-medium",
        failed && "bg-destructive/10 text-destructive",
        !failed && done && "bg-emerald-500/10 text-emerald-700",
        !failed && !done && "bg-muted text-muted-foreground",
      )}
    >
      <span className="font-normal text-muted-foreground">{label}</span>
      <span>{value.replace(/_/g, " ")}</span>
    </span>
  );
}
