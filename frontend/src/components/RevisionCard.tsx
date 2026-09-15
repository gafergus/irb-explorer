/** One PI revision cycle: what arrived, and what VIA made of it.
 *
 *  The re-review runs in the background (see src/review/revision_runner.py),
 *  so the card shows the same two facts the Stage 4 panel does — is a worker
 *  on it right now, and how many checks have landed — and then the checks
 *  and findings the re-review wrote. Those are a second set linked to this
 *  revision; the Stage 4 set above is untouched.
 */
import type { components } from "@/api/types.gen";
import { RunProgress } from "@/components/RunProgress";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type RevisionOut = components["schemas"]["RevisionOut"];

const CHECK_LABELS: Record<string, string> = {
  risks_minimized: "Risks minimized (§46.111(a)(1))",
  risks_reasonable_to_benefits: "Risks reasonable to benefits (§46.111(a)(2))",
  equitable_selection: "Equitable selection (§46.111(a)(3))",
  informed_consent: "Informed consent (§46.111(a)(4))",
  documentation_of_consent: "Documentation of consent (§46.111(a)(5))",
  data_monitoring: "Data monitoring (§46.111(a)(6))",
  privacy_confidentiality: "Privacy & confidentiality (§46.111(a)(7))",
  vulnerable_populations_protections: "Vulnerable populations protections (§46.111(b))",
  exempt_eligibility: "Exempt eligibility (§46.104)",
  expedited_eligibility: "Expedited eligibility (§46.110)",
  limited_irb_review: "Limited IRB review (§46.111(a)(7)–(a)(8))",
  required_docs: "Required documents",
};

export function checkLabel(checkId: string): string {
  return CHECK_LABELS[checkId] ?? checkId.replace(/_/g, " ");
}

const OUTCOME_TONE: Record<string, string> = {
  pass: "bg-success/10 text-success",
  not_applicable: "bg-muted text-muted-foreground",
  complete: "bg-success/10 text-success",
  missing_conditional: "bg-warning/10 text-warning",
  fail_minor: "bg-warning/10 text-warning",
  fail_major: "bg-destructive/10 text-destructive",
  missing_required: "bg-destructive/10 text-destructive",
};

interface Props {
  revision: RevisionOut;
  /** Only the latest cycle can be reviewed. */
  isLatest: boolean;
  /** How many checks the re-review is expected to produce (the distinct
   *  originating checks of the open stipulations). 0 when unknown. */
  expectedChecks: number;
  onReview: (revisionId: string) => void;
  reviewPending: boolean;
}

export function RevisionCard({ revision, isLatest, expectedChecks, onReview, reviewPending }: Props) {
  const r = revision.review;
  const canReview =
    isLatest &&
    revision.kind === "pi_response" &&
    !r.running &&
    !r.documents_processing &&
    r.documents_readable > 0;
  return (
    <div className="space-y-3 rounded-md border border-border p-3" data-testid={`revision-${revision.cycle}`}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">PI response · cycle {revision.cycle}</span>
        <span className="rounded-full bg-muted px-2 py-0.5 text-xs">
          {revision.kind === "pi_response" ? "documents" : "summary only"}
        </span>
        {r.reviewed_at && (
          <span className="rounded-full bg-success/10 px-2 py-0.5 text-xs text-success">
            Reviewed by VIA
          </span>
        )}
      </div>
      {revision.pi_response && (
        <p className="whitespace-pre-wrap text-sm text-muted-foreground">{revision.pi_response}</p>
      )}

      {revision.documents.length > 0 && (
        <ul className="space-y-1 text-xs">
          {revision.documents.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-2">
              <span className="rounded bg-muted px-1.5 py-0.5 font-mono">{d.kind}</span>
              <span className="truncate">{d.filename}</span>
              <span className="text-muted-foreground">
                parse: {d.parse_status} · de-id: {d.deid_status}
              </span>
            </li>
          ))}
        </ul>
      )}

      {revision.kind === "pi_response" && isLatest && (
        <div className="flex flex-wrap items-center gap-3">
          <Button
            variant="outline"
            disabled={!canReview || reviewPending}
            onClick={() => onReview(revision.id)}
          >
            {r.running ? "Reviewing…" : r.reviewed_at ? "Review again" : "Ask VIA to review the response"}
          </Button>
          {r.documents_processing && (
            <span className="text-xs text-muted-foreground">
              The response documents are being parsed and de-identified…
            </span>
          )}
          {!r.documents_processing && r.documents_readable === 0 && (
            <span className="text-xs text-destructive">
              None of the response documents could be read; VIA cannot review this response.
            </span>
          )}
        </div>
      )}

      <RunProgress
        running={r.running}
        currentStep={r.current_step ? checkLabel(r.current_step) : null}
        done={r.checks.length}
        total={expectedChecks}
        unit="checks"
      />

      {r.checks.length > 0 && (
        <div className="space-y-2">
          <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Checks re-run against the response
          </div>
          {r.checks.map((c) => (
            <div key={c.check_id} className="rounded-md border border-border/60 p-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{checkLabel(c.check_id)}</span>
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 text-xs font-medium",
                    OUTCOME_TONE[c.outcome] ?? "bg-muted",
                  )}
                >
                  {c.outcome.replace(/_/g, " ")}
                </span>
              </div>
              {c.reasoning && (
                <p className="mt-1 text-xs text-muted-foreground">{c.reasoning}</p>
              )}
            </div>
          ))}
        </div>
      )}

      {r.findings.length > 0 && (
        <div className="space-y-2">
          <div className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
            Findings still open after the response
          </div>
          {r.findings.map((f) => (
            <div key={f.id} className="rounded-md border border-destructive/30 p-2 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-medium">{checkLabel(f.check_id)}</span>
                <span className="rounded-full bg-destructive/10 px-2 py-0.5 text-xs text-destructive">
                  {f.severity}
                </span>
              </div>
              <p className="mt-1">{f.modified_text ?? f.finding_text}</p>
              {f.evidence_excerpt && (
                <blockquote className="mt-1 border-l-2 border-border pl-2 text-xs text-muted-foreground">
                  {f.evidence_excerpt}
                </blockquote>
              )}
            </div>
          ))}
        </div>
      )}
      {r.reviewed_at && r.findings.length === 0 && r.checks.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Every re-run check passed. Confirm each stipulation below to issue the final
          approval.
        </p>
      )}
    </div>
  );
}
