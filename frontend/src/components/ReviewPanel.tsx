/**
 * Stage 4 ReviewPanel.
 *
 * Renders:
 *  - Nothing when the review stage is not_applicable (short-circuited at
 *    Stage 2, or triage not yet confirmed).
 *  - Pre-run: explainer + "Run review" button.
 *  - Check cards: one per LLM-backed §46.111 / eligibility check, in API
 *    (ROUTING) order — outcome badge, confidence badge, evidence, citation,
 *    reasoning, prompt_version.
 *  - Findings: each failing check carries a pending Finding, matched by
 *    check_id and rendered under its check card. Disposition controls
 *    (Accept / Modify / Reject / Needs PI clarification) when actionable;
 *    a read-only summary when terminal.
 *  - Required-docs card: advisory document-completeness gap (dual vocabulary:
 *    complete | missing_required | missing_conditional). Does NOT block review.
 *  - Completion banner: complete / N checks did not run (re-run) / N findings
 *    awaiting disposition.
 *
 * Vocabulary: check OUTCOMES read "Pass" / "Fail (major)" / "Fail (minor)" /
 * "Not applicable" — these describe the criterion result, not the workflow.
 * "Convened" never "Full Board". The finding-disposition verb "Reject" is the
 * analyst rejecting the system's finding — a disposition action, not a
 * workflow failure.
 */

import { useState } from "react";
import { cn } from "@/lib/utils";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { RunProgress } from "@/components/RunProgress";
import { ClarificationLetterCard } from "@/components/ClarificationLetterCard";
import {
  useReview,
  useRunReview,
  useDisposeFinding,
  useReopenFinding,
} from "@/hooks/useReview";
import type { components } from "@/api/types.gen";
import { LintBadge, LintFlagList, LintMarkedText } from "@/components/LintFlags";
import {
  FeedbackControl,
  RevisionCompare,
  SteeredBadge,
} from "@/components/ElementFeedback";
import { useElementHistory } from "@/hooks/useFeedback";
import { ContextDisclosure } from "@/components/ContextDisclosure";
import { useCallContext } from "@/hooks/useKB";
import { CitedBlock, EvidenceQuote } from "@/components/CitedBlock";
import { ConfidenceBadge, ReasonCodeSelect } from "@/components/review-shared";
import { CopyButton } from "@/components/CopyButton";
import { findingClipboardText } from "@/lib/clipboardText";

type ReviewState = components["schemas"]["ReviewState"];
type ReviewCheckOut = components["schemas"]["ReviewCheckOut"];
type RequiredDocsOut = components["schemas"]["RequiredDocsOut"];
type FindingOut = components["schemas"]["FindingOut"];
type CheckOutcome = ReviewCheckOut["outcome"];
type Severity = FindingOut["severity"];

// ─── Constants ────────────────────────────────────────────────────────────────

/** check_id → human label (with the governing citation). The eight §46.111
 *  checks, the two pathway-eligibility checks, and limited IRB review. Source
 *  of truth for which ids exist: src/review/routing.py ROUTING — where, since
 *  2026-08-15, EVERY review type walks the eight §46.111 checks. */
const CHECK_LABELS: Record<string, string> = {
  risks_minimized: "Risks minimized (§46.111(a)(1))",
  risks_reasonable_to_benefits:
    "Risks reasonable to benefits (§46.111(a)(2))",
  equitable_selection: "Equitable selection (§46.111(a)(3))",
  informed_consent: "Informed consent (§46.111(a)(4))",
  documentation_of_consent:
    "Documentation of consent (§46.111(a)(5))",
  data_monitoring: "Data monitoring (§46.111(a)(6))",
  privacy_confidentiality:
    "Privacy & confidentiality (§46.111(a)(7))",
  vulnerable_populations_protections:
    "Vulnerable populations protections (§46.111(b))",
  exempt_eligibility: "Exempt eligibility (§46.104)",
  expedited_eligibility: "Expedited eligibility (§46.110)",
  limited_irb_review: "Limited IRB review (§46.111(a)(7)–(a)(8))",
};

/** "45_CFR_46.111(a)(4)" → "§46.111(a)(4)" for the margin. */
function humanCitation(sectionId: string | null | undefined): string | null {
  if (!sectionId) return null;
  return "§" + sectionId.replace(/^45_CFR_/, "").replace(/_/g, " ");
}

function checkLabel(checkId: string): string {
  return CHECK_LABELS[checkId] ?? checkId.replace(/_/g, " ");
}

// ─── Badges ───────────────────────────────────────────────────────────────────

const OUTCOME_LABEL: Record<CheckOutcome, string> = {
  pass: "Pass",
  fail_major: "Fail (major)",
  fail_minor: "Fail (minor)",
  not_applicable: "Not applicable",
};

function OutcomeBadge({ outcome }: { outcome: CheckOutcome }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold",
        outcome === "pass" && "bg-success/10 text-success",
        outcome === "fail_major" && "bg-destructive/10 text-destructive",
        outcome === "fail_minor" && "bg-warning/10 text-warning",
        outcome === "not_applicable" && "bg-muted text-muted-foreground",
      )}
    >
      {OUTCOME_LABEL[outcome]}
    </span>
  );
}

/**
 * "This check also read some of your own documents."
 *
 * SME ask 6.3 Q2 (2026-08-15) asked whether it would help or hurt for a
 * finding to note that institutional precedent informed it — "Helps." So it
 * sits in the gutter beside the outcome rather than being something an
 * analyst has to open the provenance panel to discover.
 *
 * What it deliberately does NOT do is say what the documents said. That would
 * be summarising local practice as though it were a recommendation, which is
 * the one thing this whole disclosure surface is built to avoid. It says
 * "look", not "and therefore".
 */
function InstitutionalContextChip({ count }: { count: number }) {
  if (count < 1) return null;
  return (
    <span
      className="inline-flex items-center rounded-full bg-muted px-2 py-0.5 text-[11px] font-medium text-muted-foreground"
      title={`This check was also given ${count} passage${count === 1 ? "" : "s"} from your institution's own documents. Open "What this check was given" to read them.`}
    >
      Institutional context · {count}
    </span>
  );
}

function SeverityBadge({ severity }: { severity: Severity }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold",
        severity === "major" && "bg-destructive/10 text-destructive",
        severity === "minor" && "bg-warning/10 text-warning",
      )}
    >
      {severity === "major" ? "Major" : "Minor"}
    </span>
  );
}

const FINDING_STATUS_LABEL: Record<FindingOut["status"], string> = {
  pending: "Pending disposition",
  accepted: "Accepted",
  modified: "Modified",
  rejected: "Rejected",
  needs_pi_clarification: "Needs PI clarification",
};

function FindingStatusBadge({ status }: { status: FindingOut["status"] }) {
  // accepted / modified = finding stands (resolved favorably) → emerald.
  // rejected = analyst dismissed the system finding (valid disposition,
  //   not a failure) → neutral muted.
  // pending / needs_pi_clarification → amber-ish (actionable).
  const resolvedFavorably = status === "accepted" || status === "modified";
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        resolvedFavorably && "bg-success/10 text-success",
        status === "rejected" && "bg-muted text-muted-foreground",
        status === "needs_pi_clarification" && "bg-warning/10 text-warning",
        status === "pending" && "bg-muted text-muted-foreground",
      )}
    >
      {FINDING_STATUS_LABEL[status]}
    </span>
  );
}

// ─── Required-docs card ───────────────────────────────────────────────────────

const REQUIRED_DOCS_LABEL: Record<RequiredDocsOut["outcome"], string> = {
  complete: "Complete",
  missing_required: "Missing required",
  missing_conditional: "Missing conditional",
};

function RequiredDocsCard({ docs }: { docs: RequiredDocsOut }) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>Document completeness</CardTitle>
            {/* SME ask 7.5: "I don't want users seeing phrases like 'advisory
                — this does not block the review.'" What the software will or
                will not do with a gap is not the analyst's problem to read
                about; where the decision lands is. */}
            <CardDescription className="mt-1">
              What is attached, and what the review type expects. The gap is
              yours to weigh at the determination.
            </CardDescription>
          </div>
          <span
            className={cn(
              "inline-flex flex-shrink-0 items-center rounded-full px-2.5 py-0.5 text-xs font-semibold",
              docs.outcome === "complete" && "bg-success/10 text-success",
              docs.outcome === "missing_required" &&
                "bg-destructive/10 text-destructive",
              docs.outcome === "missing_conditional" &&
                "bg-warning/10 text-warning",
            )}
          >
            {REQUIRED_DOCS_LABEL[docs.outcome]}
          </span>
        </div>
      </CardHeader>
      {docs.reasoning && (
        <CardContent>
          <p className="text-sm text-foreground">{docs.reasoning}</p>
        </CardContent>
      )}
    </Card>
  );
}

// ─── Finding disposition controls ─────────────────────────────────────────────

interface FindingControlsProps {
  finding: FindingOut;
  submissionId: string;
  studyId: string;
}

function FindingControls({
  finding,
  submissionId,
  studyId,
}: FindingControlsProps) {
  const dispose = useDisposeFinding(submissionId, studyId);
  const [clarifyText, setClarifyText] = useState("");
  const [mode, setMode] = useState<"modify" | "reject" | "clarify" | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Modify expander state.
  const [modifiedText, setModifiedText] = useState(
    () => finding.modified_text ?? finding.finding_text,
  );
  const [modifiedSeverity, setModifiedSeverity] = useState<Severity>(
    () => finding.severity,
  );
  const [modifyReason, setModifyReason] = useState("");
  const [rejectReason, setRejectReason] = useState("");
  const [clarifyReason, setClarifyReason] = useState("");

  const isPending = dispose.isPending;

  function onErr(err: unknown) {
    setError(err instanceof Error ? err.message : String(err));
  }

  function handleAccept() {
    setError(null);
    setMode(null);
    dispose.mutate(
      { findingId: finding.id, body: { action: "accept" } },
      { onError: onErr },
    );
  }

  function handleModify() {
    if (!modifiedText.trim()) {
      setError("Modified finding text is required.");
      return;
    }
    if (!modifyReason) {
      setError("A reason code is required when modifying a finding.");
      return;
    }
    setError(null);
    dispose.mutate(
      {
        findingId: finding.id,
        body: {
          action: "modify",
          modified_text: modifiedText,
          modified_severity: modifiedSeverity,
          reason_code: modifyReason,
        },
      },
      { onError: onErr },
    );
  }

  function handleReject() {
    if (!rejectReason) {
      setError("A reason code is required when rejecting a finding.");
      return;
    }
    setError(null);
    dispose.mutate(
      {
        findingId: finding.id,
        body: { action: "reject", reason_code: rejectReason },
      },
      { onError: onErr },
    );
  }

  function handleClarify() {
    if (!clarifyReason) {
      setError(
        "A reason code is required when requesting PI clarification.",
      );
      return;
    }
    // The question is required by the server too. Requiring it is what turns
    // this from a dead end into a step: the finding then sits waiting on a
    // question somebody actually wrote down.
    if (!clarifyText.trim()) {
      setError("Say what you are asking the investigator.");
      return;
    }
    setError(null);
    dispose.mutate(
      {
        findingId: finding.id,
        body: {
          action: "needs_clarification",
          reason_code: clarifyReason,
          clarification_request: clarifyText.trim(),
        },
      },
      { onError: onErr },
    );
  }


  function toggle(next: "modify" | "reject" | "clarify") {
    setError(null);
    // When closing the current expander (toggling it off), or switching away
    // from it, reset that expander's transient fields so an abandoned draft
    // doesn't bleed into the next time the expander opens.
    if (mode === "modify") {
      setModifiedText(finding.modified_text ?? finding.finding_text);
      setModifyReason("");
    } else if (mode === "reject") {
      setRejectReason("");
    } else if (mode === "clarify") {
      setClarifyReason("");
    }
    setMode(mode === next ? null : next);
  }

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
        Analyst disposition required
      </p>

      <div className="flex flex-wrap gap-2">
        <Button
          size="sm"
          variant="default"
          disabled={isPending}
          onClick={handleAccept}
        >
          {isPending ? "Saving…" : "Accept finding"}
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={isPending}
          onClick={() => toggle("modify")}
        >
          Modify
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={isPending}
          onClick={() => toggle("reject")}
        >
          Reject
        </Button>
        <Button
          size="sm"
          variant="outline"
          disabled={isPending}
          onClick={() => toggle("clarify")}
        >
          Needs PI clarification
        </Button>
      </div>

      {/* Modify expander */}
      {mode === "modify" && (
        <div className="rounded-md border border-border bg-muted/40 p-4 space-y-3">
          <div className="flex flex-col gap-1">
            <Label htmlFor={`modified-text-${finding.id}`}>
              Modified finding text <span className="text-destructive">*</span>
            </Label>
            <textarea
              id={`modified-text-${finding.id}`}
              aria-label="Modified finding text"
              title="Modified finding text"
              value={modifiedText}
              onChange={(e) => setModifiedText(e.target.value)}
              rows={4}
              className="rounded-md border border-border bg-background px-2 py-1.5 text-sm"
            />
          </div>
          <div className="flex flex-col gap-1">
            <Label htmlFor={`modified-severity-${finding.id}`}>
              Severity <span className="text-destructive">*</span>
            </Label>
            <select
              id={`modified-severity-${finding.id}`}
              aria-label="Severity"
              title="Severity"
              value={modifiedSeverity}
              onChange={(e) => setModifiedSeverity(e.target.value as Severity)}
              className="h-9 rounded-md border border-border bg-background px-2 text-sm"
            >
              <option value="major">Major</option>
              <option value="minor">Minor</option>
            </select>
          </div>
          <ReasonCodeSelect
            idSuffix={`modify-${finding.id}`}
            value={modifyReason}
            onChange={setModifyReason}
          />
          <Button
            size="sm"
            disabled={isPending || !modifiedText.trim() || !modifyReason}
            onClick={handleModify}
          >
            {isPending ? "Saving…" : "Confirm modification"}
          </Button>
        </div>
      )}

      {/* Reject expander */}
      {mode === "reject" && (
        <div className="rounded-md border border-border bg-muted/40 p-4 space-y-3">
          <ReasonCodeSelect
            idSuffix={`reject-${finding.id}`}
            value={rejectReason}
            onChange={setRejectReason}
          />
          <Button
            size="sm"
            disabled={isPending || !rejectReason}
            onClick={handleReject}
          >
            {isPending ? "Saving…" : "Confirm rejection"}
          </Button>
        </div>
      )}

      {/* Needs PI clarification expander */}
      {mode === "clarify" && (
        <div className="rounded-md border border-border bg-muted/40 p-4 space-y-3">
          <ReasonCodeSelect
            idSuffix={`clarify-${finding.id}`}
            value={clarifyReason}
            onChange={setClarifyReason}
          />
          <Label htmlFor={`clarify-text-${finding.id}`}>
            What are you asking the investigator?
          </Label>
          <textarea
            id={`clarify-text-${finding.id}`}
            value={clarifyText}
            onChange={(e) => setClarifyText(e.target.value)}
            placeholder="Please clarify which team members will obtain consent, and where."
            className="min-h-[80px] w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm"
          />
          <p className="text-xs text-muted-foreground">
            Recorded on the finding and available to put in a letter. The
            finding stays open until you answer it — you are genuinely waiting
            on the investigator — and you can undo this at any point.
          </p>
          <Button
            size="sm"
            disabled={isPending || !clarifyReason || !clarifyText.trim()}
            onClick={handleClarify}
          >
            {isPending ? "Saving…" : "Confirm — needs PI clarification"}
          </Button>
        </div>
      )}

      {error && (
        <p className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

// ─── Finding read-only summary ────────────────────────────────────────────────

function FindingDecisionSummary({
  finding,
  onReopen,
  reopening,
}: {
  finding: FindingOut;
  onReopen: () => void;
  reopening: boolean;
}) {
  const decidedAt = finding.analyst_decided_at
    ? new Date(finding.analyst_decided_at).toLocaleString()
    : null;
  return (
    <div className="border-t border-border pt-4 space-y-1.5">
      <div className="flex items-start justify-between gap-3">
        <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Analyst disposition
        </p>
        {/* Undo.
            Dispositions used to be permanent — one click and the finding could
            never be revisited, so a mis-click was unrecoverable. Nothing is
            erased by undoing: the original decision stays in the audit trail
            and the reversal is recorded beside it. */}
        <Button
          size="sm"
          variant="ghost"
          disabled={reopening}
          onClick={onReopen}
          title="Return this finding to pending so you can decide again. Your original decision stays in the audit trail."
        >
          {reopening ? "Undoing…" : "Undo"}
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <FindingStatusBadge status={finding.status} />
        {finding.analyst_reason_code && (
          <span className="text-xs text-muted-foreground">
            reason: {finding.analyst_reason_code.replace(/_/g, " ")}
          </span>
        )}
        {decidedAt && (
          <span className="text-xs text-muted-foreground">{decidedAt}</span>
        )}
      </div>
      {finding.clarification_request && (
        <div className="mt-2 rounded-md border-l-4 border-warning/60 bg-warning/5 p-3">
          <p className="text-xs font-medium text-warning">
            Awaiting the investigator's answer to:
          </p>
          <p className="mt-1 text-sm">{finding.clarification_request}</p>
        </div>
      )}
    </div>
  );
}

// ─── Finding block (rendered under its check card) ────────────────────────────

interface FindingBlockProps {
  finding: FindingOut;
  submissionId: string;
  studyId: string;
}

function FindingBlock({ finding, submissionId, studyId }: FindingBlockProps) {
  const reopenFinding = useReopenFinding(submissionId, studyId);
  const isModified = finding.status === "modified" && finding.modified_text;
  const displayText = isModified
    ? finding.modified_text ?? finding.finding_text
    : finding.finding_text;
  const lintFlags = finding.lint_flags ?? [];
  // Pending and needs_pi_clarification findings are still actionable; the
  // three terminal statuses (accepted / modified / rejected) are read-only.
  const actionable =
    finding.status === "pending" ||
    finding.status === "needs_pi_clarification";

  return (
    <div className="mt-3 rounded-md border border-border bg-muted/20 p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Finding
        </span>
        <SeverityBadge severity={finding.severity} />
        <FindingStatusBadge status={finding.status} />
        <LintBadge flags={lintFlags} />
        {/* Text + evidence + citation, as an analyst would paste it into an
            email. Composed at click time so it follows an edit. */}
        <CopyButton
          className="ml-auto"
          title="Copy finding"
          text={() => findingClipboardText(finding)}
        />
      </div>

      <div>
        {/* Flag spans index `displayText` exactly — the server lints the
            analyst's replacement when one exists, otherwise the model's. */}
        <p className="text-sm text-foreground">
          <LintMarkedText text={displayText} flags={lintFlags} />
        </p>
        {isModified && (
          <p className="mt-1 text-xs italic text-muted-foreground">
            edited by analyst
          </p>
        )}
      </div>

      {/* Advisory: the analyst decides. Nothing here rewrites the finding. */}
      <LintFlagList flags={lintFlags} />

      {finding.evidence_excerpt && (
        <blockquote className="border-l-4 border-border pl-4 text-sm italic text-muted-foreground">
          {finding.evidence_excerpt}
        </blockquote>
      )}

      {finding.citation_section_id && (
        <p className="text-xs text-muted-foreground">
          {/* The human form. `45_CFR_46.116` is a corpus lookup key and must
              not be what an analyst — or a PI, downstream — reads. */}
          Citation: <code>{humanCitation(finding.citation_section_id)}</code>
        </p>
      )}

      {actionable ? (
        <FindingControls
          key={finding.status}
          finding={finding}
          submissionId={submissionId}
          studyId={studyId}
        />
      ) : (
        <FindingDecisionSummary
          finding={finding}
          onReopen={() => reopenFinding.mutate({ findingId: finding.id })}
          reopening={reopenFinding.isPending}
        />
      )}
    </div>
  );
}

// ─── Check card ───────────────────────────────────────────────────────────────

interface CheckCardProps {
  check: ReviewCheckOut;
  finding: FindingOut | undefined;
  submissionId: string;
  studyId: string;
}

function CheckCard({ check, finding, submissionId, studyId }: CheckCardProps) {
  // Provenance must be visible without expanding anything: a finding whose
  // history is hidden is worse than one with no history.
  const history = useElementHistory(submissionId, "review_check", check.id);
  const steerRound = history.data?.current_revision ?? 0;

  // Whether this check saw any of the institution's own documents.
  //
  // SME ask 6.3 Q2 (2026-08-15) asked whether it would help or hurt for a
  // finding to note that institutional precedent informed it. The answer was
  // "Helps." So it is a chip in the gutter next to the outcome, not something
  // an analyst has to open the provenance panel to discover.
  const callContext = useCallContext(check.llm_call_id ?? null);
  const kbChunkCount = callContext.data?.kb_chunks?.length ?? 0;

  return (
    <Card>
      <CardContent className="pt-6">
        {/* The citation margin rule: the claim sits beside its source, the way
            an annotated statute is set. The gutter is also where provenance
            lives, so KB/steer/example chips have a home rather than being
            bolted on beneath. */}
        <CitedBlock
          citation={humanCitation(check.citation_section_id)}
          title={checkLabel(check.check_id)}
          margin={
            <>
              <OutcomeBadge outcome={check.outcome} />
              <ConfidenceBadge confidence={check.confidence} />
              <SteeredBadge revision={steerRound} />
              <InstitutionalContextChip count={kbChunkCount} />
              {check.prompt_version && (
                <code className="text-[11px] text-muted-foreground">
                  {check.prompt_version}
                </code>
              )}
            </>
          }
        >
          {check.reasoning && (
            <p className="text-sm text-foreground">{check.reasoning}</p>
          )}
          {check.evidence_excerpt && (
            <EvidenceQuote>{check.evidence_excerpt}</EvidenceQuote>
          )}

        {/* The finding paired with this check (matched by check_id). */}
        {finding && (
          <FindingBlock
            finding={finding}
            submissionId={submissionId}
            studyId={studyId}
          />
        )}

        {/* Feedback and revision history sit BELOW the proposal and are both
            collapsed: the analyst reads what the model said before being
            offered a way to argue with it. */}
        <div className="flex flex-wrap items-center gap-4 border-t border-border pt-3">
          <FeedbackControl
            submissionId={submissionId}
            elementType="review_check"
            elementId={check.id}
            label="Give feedback on this check"
          />
          <RevisionCompare
            submissionId={submissionId}
            elementType="review_check"
            elementId={check.id}
          />
          {/* Institutional context is inspectable but never leads: the
              analyst reads the proposal on its own terms first. */}
          <ContextDisclosure llmCallId={check.llm_call_id ?? null} />
          </div>
        </CitedBlock>
      </CardContent>
    </Card>
  );
}

// ─── Completion banner ────────────────────────────────────────────────────────

function CompletionBanner({
  state,
  onRerun,
  rerunPending,
}: {
  state: ReviewState;
  onRerun: () => void;
  rerunPending: boolean;
}) {
  const { completion } = state;

  if (completion.checks_missing > 0) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-warning/30 bg-warning/10 px-4 py-3">
        <p className="text-sm font-medium text-warning">
          {completion.checks_missing} of {completion.checks_expected} checks did
          not run — re-run review.
        </p>
        <Button
          size="sm"
          variant="outline"
          disabled={rerunPending}
          onClick={onRerun}
        >
          {rerunPending ? "Queuing…" : "Re-run review"}
        </Button>
      </div>
    );
  }

  if (completion.complete) {
    return (
      <div className="rounded-md border border-success/30 bg-success/10 px-4 py-3">
        <p className="text-sm font-medium text-success">
          Review complete — submission proceeds to Determination (Stage 5).
        </p>
      </div>
    );
  }

  return (
    <div className="rounded-md border border-border bg-muted/40 px-4 py-3">
      <p className="text-sm text-muted-foreground">
        {completion.findings_pending} finding
        {completion.findings_pending === 1 ? "" : "s"} awaiting disposition.
      </p>
    </div>
  );
}

// ─── Main panel ───────────────────────────────────────────────────────────────

interface Props {
  submissionId: string;
  studyId: string;
  /** Whether the review stage is applicable — false hides the panel entirely
   *  (submission short-circuited at Stage 2 or triage not yet confirmed). */
  reviewApplicable: boolean;
}

export function ReviewPanel({
  submissionId,
  studyId,
  reviewApplicable,
}: Props) {
  const q = useReview(submissionId, reviewApplicable);
  const run = useRunReview(submissionId, studyId);
  const [runError, setRunError] = useState<string | null>(null);

  // Hide entirely when the stage is not applicable (short-circuited or
  // pre-triage). The hook is gated above so a hidden panel never polls.
  if (!reviewApplicable) return null;

  if (q.isLoading) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-muted-foreground">Loading review state…</p>
        </CardContent>
      </Card>
    );
  }

  if (q.error || !q.data) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-destructive">
            {q.error ? String(q.error) : "Failed to load review state."}
          </p>
        </CardContent>
      </Card>
    );
  }

  const state = q.data;
  const hasChecks = state.checks.length > 0;

  // Match each finding to its check by check_id. Findings arrive from the API
  // ordered by created_at ASC (then id ASC as tiebreaker). Last-write-wins so
  // a re-run's fresh pending finding (after a prior needs_pi_clarification)
  // is the one shown — matching what backend review_completion_state acts on
  // ({f.check_id: f for f in findings} is also last-wins / newest).
  // OPEN: multi-finding per check (future) — currently newest-wins, mirrors
  // backend review_completion_state.
  const findingByCheck = new Map<string, FindingOut>();
  for (const f of state.findings) {
    findingByCheck.set(f.check_id, f);
  }

  function runReview() {
    setRunError(null);
    run.mutate(undefined, {
      onSuccess: () => setRunError(null),
      onError: (err) =>
        setRunError(err instanceof Error ? err.message : String(err)),
    });
  }

  // The same progress block serves both branches below: the first run has no
  // checks yet (pre-run card), a re-run has them (banner). Either way the
  // analyst needs to see that something is happening.
  const progress = (
    <RunProgress
      running={state.running}
      currentStep={state.current_step ? checkLabel(state.current_step) : null}
      done={state.checks_done}
      total={state.checks_expected}
      unit="checks"
    />
  );

  return (
    <div className="space-y-4">
      {/* Panel heading */}
      <div className="flex items-baseline justify-between">
        <h2 className="text-base font-semibold">Stage 4 — Review</h2>
        <span
          className={cn(
            "rounded-full px-2.5 py-0.5 text-xs font-medium",
            state.stage_applicability === "applicable" &&
              "bg-success/10 text-success",
            state.stage_applicability !== "applicable" &&
              "bg-muted text-muted-foreground",
          )}
        >
          {state.stage_applicability.replace(/_/g, " ")}
        </span>
      </div>

      {/* Pre-run state — no checks yet */}
      {!hasChecks && (
        <Card>
          <CardHeader>
            <CardTitle>Run review</CardTitle>
            <CardDescription>
              Stage 4 — Review evaluates the applicable §46.111 approval
              criteria; the analyst dispositions each finding.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <div>
              <Button
                disabled={run.isPending || state.running}
                title="Run the Stage 4 review checks"
                onClick={runReview}
              >
                {run.isPending || state.running
                  ? "Running…"
                  : "Run review"}
              </Button>
            </div>
            {progress}
            {runError && (
              <p className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
                {runError}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {/* Checks present — show the cards */}
      {hasChecks && (
        <>
          {/* Completion banner (also carries the re-run affordance when some
           *  checks did not run; re-run is blocked once the review completes). */}
          {progress}
          <CompletionBanner
            state={state}
            onRerun={runReview}
            rerunPending={run.isPending || state.running}
          />
          {runError && (
            <p className="text-xs text-destructive">{runError}</p>
          )}

          {/* Open questions to the PI, and the letter that asks them. Above
           *  the check cards because it is the action the analyst is waiting
           *  on — a submission parked on clarification goes nowhere until it
           *  is sent. */}
          <ClarificationLetterCard submissionId={submissionId} />

          {/* LLM check cards, in API (ROUTING) order, each with its finding. */}
          {state.checks.map((check) => (
            <CheckCard
              key={check.check_id}
              check={check}
              finding={findingByCheck.get(check.check_id)}
              submissionId={submissionId}
              studyId={studyId}
            />
          ))}

          {/* Required-docs advisory card (dual vocabulary). */}
          {state.required_docs && (
            <RequiredDocsCard docs={state.required_docs} />
          )}
        </>
      )}
    </div>
  );
}
