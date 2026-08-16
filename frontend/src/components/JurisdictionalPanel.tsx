/**
 * Stage 2 Jurisdictional Gates panel.
 *
 * Renders:
 *  - Pre-run: explainer + "Run jurisdictional gates" button
 *  - Three gate cards (A = Is it research?, B = Human subjects?, C = Institution engaged?)
 *  - Per-gate decision controls: Accept / Override (+ reason code) / Needs clarification
 *  - Short-circuit banner when stages are marked not_applicable
 *  - Completion banner when stage_completed_at is set
 *
 * Vocabulary: Not Research / NHSR / Not Engaged / needs review
 * Never: "rejected" / "failed" for gate outcomes.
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
import { RunProgress } from "@/components/RunProgress";
import {
  FeedbackControl,
  RevisionCompare,
  SteeredBadge,
} from "@/components/ElementFeedback";
import { ContextDisclosure } from "@/components/ContextDisclosure";
import { useElementHistory } from "@/hooks/useFeedback";
import { Label } from "@/components/ui/label";
import {
  useJurisdictional,
  useRunGates,
  useDecideGate,
} from "@/hooks/useJurisdictional";
import type { components } from "@/api/types.gen";
import {
  ConfidenceBadge,
  ReasonCodeSelect,
} from "@/components/review-shared";

type JurisdictionalCheckOut = components["schemas"]["JurisdictionalCheckOut"];
type GateDecisionIn = components["schemas"]["GateDecisionIn"];
type GateName = "is_research" | "human_subjects" | "institution_engaged";
type AnalystAction = "accept" | "override" | "needs_clarification";
type GateResult = "yes" | "no" | "needs_review";

// ─── Constants ────────────────────────────────────────────────────────────────

const GATE_META: Record<
  GateName,
  { label: string; letter: string; description: string }
> = {
  is_research: {
    letter: "A",
    label: "Is it research?",
    description: "Does the activity meet the regulatory definition of research?",
  },
  human_subjects: {
    letter: "B",
    label: "Human subjects?",
    description:
      "Does the research involve human subjects as defined in 45 CFR 46.102(e)?",
  },
  institution_engaged: {
    letter: "C",
    label: "Institution engaged?",
    description:
      "Is the institution engaged in the research within the meaning of 45 CFR 46?",
  },
};

const GATE_ORDER: GateName[] = [
  "is_research",
  "human_subjects",
  "institution_engaged",
];

const OUTCOME_DISPLAY: Record<string, string> = {
  not_research: "Not Research",
  nhsr: "Not Human Subjects Research (NHSR)",
  not_engaged: "Not Engaged",
};

// ─── Result badge ─────────────────────────────────────────────────────────────

function ResultBadge({ result }: { result: GateResult }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold",
        result === "yes" &&
          "bg-success/10 text-success",
        result === "no" &&
          "bg-destructive/10 text-destructive",
        result === "needs_review" &&
          "bg-warning/10 text-warning",
      )}
    >
      {result === "yes"
        ? "Yes"
        : result === "no"
          ? "No"
          : "Needs review"}
    </span>
  );
}

// ─── Decision controls ────────────────────────────────────────────────────────

interface DecisionControlsProps {
  gate: GateName;
  check: JurisdictionalCheckOut;
  submissionId: string;
  studyId: string;
}

function DecisionControls({
  gate,
  check,
  submissionId,
  studyId,
}: DecisionControlsProps) {
  const decide = useDecideGate(submissionId, studyId);
  const [mode, setMode] = useState<AnalystAction | null>(null);
  const [reasonCode, setReasonCode] = useState("");
  const [error, setError] = useState<string | null>(null);

  const llmResult = check.result;

  // Choices available for override: exclude the LLM's own result
  const overrideChoices: GateResult[] = (
    ["yes", "no", "needs_review"] as GateResult[]
  ).filter((r) => r !== llmResult);

  // Initialize from the first available choice so the select and the submit
  // value are always in sync (avoids submitting "yes" when "yes" is excluded).
  const [overrideDecision, setOverrideDecision] = useState<GateResult>(
    () => overrideChoices[0],
  );

  function handleAccept() {
    setError(null);
    decide.mutate(
      {
        gate,
        body: { action: "accept", decision: llmResult },
      },
      { onError: (err) => setError(err instanceof Error ? err.message : String(err)) },
    );
  }

  function handleOverride() {
    if (!reasonCode) {
      setError("A reason code is required for an override.");
      return;
    }
    setError(null);
    decide.mutate(
      {
        gate,
        body: {
          action: "override",
          decision: overrideDecision,
          reason_code: reasonCode,
        } satisfies GateDecisionIn,
      },
      { onError: (err) => setError(err instanceof Error ? err.message : String(err)) },
    );
  }

  function handleNeedsClarification() {
    if (!reasonCode) {
      setError("A reason code is required when requesting clarification.");
      return;
    }
    setError(null);
    decide.mutate(
      {
        gate,
        body: {
          action: "needs_clarification",
          decision: "needs_review",
          reason_code: reasonCode,
        } satisfies GateDecisionIn,
      },
      { onError: (err) => setError(err instanceof Error ? err.message : String(err)) },
    );
  }

  const isPending = decide.isPending;

  return (
    <div className="mt-4 space-y-3 border-t border-border pt-4">
      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
        Analyst decision required
      </p>

      <div className="flex flex-wrap gap-2">
        {/* Accept */}
        <Button
          size="sm"
          variant="default"
          disabled={isPending}
          onClick={() => {
            setMode(null);
            setError(null);
            handleAccept();
          }}
        >
          Accept
        </Button>

        {/* Override toggle */}
        <Button
          size="sm"
          variant="outline"
          disabled={isPending}
          onClick={() => {
            setError(null);
            setMode(mode === "override" ? null : "override");
          }}
        >
          Override
        </Button>

        {/* Needs clarification */}
        <Button
          size="sm"
          variant="outline"
          disabled={isPending}
          onClick={() => {
            setError(null);
            setMode(mode === "needs_clarification" ? null : "needs_clarification");
          }}
        >
          Needs clarification
        </Button>
      </div>

      {/* Override expander */}
      {mode === "override" && (
        <div className="rounded-md border border-border bg-muted/40 p-4 space-y-3">
          <div className="flex flex-col gap-1">
            <Label htmlFor={`override-decision-${gate}`}>Override decision</Label>
            <select
              id={`override-decision-${gate}`}
              aria-label="Override decision"
              title="Override decision"
              value={overrideDecision}
              onChange={(e) => setOverrideDecision(e.target.value as GateResult)}
              className="h-9 rounded-md border border-border bg-background px-2 text-sm"
            >
              {overrideChoices.map((c) => (
                <option key={c} value={c}>
                  {c === "yes" ? "Yes" : c === "no" ? "No" : "Needs review"}
                </option>
              ))}
            </select>
          </div>

          <ReasonCodeSelect
            idSuffix={gate}
            value={reasonCode}
            onChange={setReasonCode}
          />

          <Button
            size="sm"
            disabled={isPending || !reasonCode}
            onClick={handleOverride}
          >
            {isPending ? "Saving…" : "Confirm override"}
          </Button>
        </div>
      )}

      {/* Needs clarification expander */}
      {mode === "needs_clarification" && (
        <div className="rounded-md border border-border bg-muted/40 p-4 space-y-3">
          <p className="text-sm text-muted-foreground">
            Record that this gate requires clarification before a final
            decision can be made. A reason code is required.
          </p>
          <ReasonCodeSelect
            idSuffix={gate}
            value={reasonCode}
            onChange={setReasonCode}
          />
          <Button
            size="sm"
            disabled={isPending || !reasonCode}
            onClick={handleNeedsClarification}
          >
            {isPending ? "Saving…" : "Mark needs clarification"}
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

// ─── Decided gate read-only display ──────────────────────────────────────────

function DecidedDisplay({ check }: { check: JurisdictionalCheckOut }) {
  const actionLabel: Record<string, string> = {
    accept: "Accepted",
    override: "Overridden",
    needs_clarification: "Needs clarification",
  };
  const action = check.analyst_action
    ? (actionLabel[check.analyst_action] ?? check.analyst_action)
    : null;
  const decidedAt = check.analyst_decided_at
    ? new Date(check.analyst_decided_at).toLocaleString()
    : null;

  return (
    <div className="mt-4 space-y-1.5 border-t border-border pt-4">
      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
        Analyst decision
      </p>
      <div className="flex flex-wrap items-center gap-3">
        {action && (
          <span className="text-sm font-medium">{action}</span>
        )}
        {check.analyst_decision && (
          <ResultBadge result={check.analyst_decision} />
        )}
        {check.analyst_reason_code && (
          <span className="text-xs text-muted-foreground">
            reason: {check.analyst_reason_code.replace(/_/g, " ")}
          </span>
        )}
        {decidedAt && (
          <span className="text-xs text-muted-foreground">{decidedAt}</span>
        )}
      </div>
      {/* If gate was decided as needs_review, show re-run affordance note */}
      {check.analyst_decision === "needs_review" && (
        <p className="text-xs text-warning bg-warning/10 rounded px-2 py-1 mt-1">
          This gate is marked "needs review." Gates can be re-run while no
          final (yes/no) decision has been recorded.
        </p>
      )}
    </div>
  );
}

// ─── Single gate card ─────────────────────────────────────────────────────────

interface GateCardProps {
  gate: GateName;
  check: JurisdictionalCheckOut;
  submissionId: string;
  studyId: string;
}

function GateCard({ gate, check, submissionId, studyId }: GateCardProps) {
  const meta = GATE_META[gate];

  // Provenance must be visible without expanding anything: a revised gate
  // that looks identical to a first-pass one is a worse record than no
  // revision at all.
  const history = useElementHistory(
    submissionId,
    "jurisdictional_check",
    check.id,
  );
  const steerRound = history.data?.current_revision ?? 0;

  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2">
              <span className="flex h-6 w-6 items-center justify-center rounded-full border border-border bg-muted text-xs font-bold">
                {meta.letter}
              </span>
              {meta.label}
            </CardTitle>
            <CardDescription className="mt-1">{meta.description}</CardDescription>
          </div>
          <div className="flex flex-shrink-0 items-center gap-2">
            <SteeredBadge revision={steerRound} />
            <ResultBadge result={check.result} />
            <ConfidenceBadge confidence={check.confidence} />
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {/* Evidence excerpt */}
        {check.evidence_excerpt && (
          <blockquote className="border-l-4 border-border pl-4 text-sm italic text-muted-foreground">
            {check.evidence_excerpt}
          </blockquote>
        )}

        {/* Citation */}
        {check.citation_section_id && (
          <p className="text-xs text-muted-foreground">
            <span className="font-medium">Citation:</span>{" "}
            <code className="rounded bg-muted px-1 py-0.5">
              {check.citation_section_id}
            </code>
          </p>
        )}

        {/* Reasoning */}
        {check.reasoning && (
          <p className="text-sm text-foreground">{check.reasoning}</p>
        )}

        {/* Prompt version */}
        {check.prompt_version && (
          <p className="text-xs text-muted-foreground">
            Prompt version: <code className="rounded bg-muted px-1 py-0.5">{check.prompt_version}</code>
          </p>
        )}

        {/* Decision controls or decided display */}
        {check.analyst_decision === null ? (
          <DecisionControls
            gate={gate}
            check={check}
            submissionId={submissionId}
            studyId={studyId}
          />
        ) : (
          <DecidedDisplay check={check} />
        )}

        {/* Feedback + steer, below the decision controls and visually
         *  separated — the same placement as the Stage 4 check cards, and for
         *  the same reason: the analyst reads what the model said before
         *  being offered a way to argue with it.
         *
         *  A gate the analyst has terminally decided refuses a steer server-
         *  side (feedback/gate_steer.assert_not_locked); the control still
         *  renders, because capture-only feedback on a decided gate is still
         *  worth having. */}
        <div className="flex flex-wrap items-center gap-4 border-t border-border pt-3">
          <FeedbackControl
            submissionId={submissionId}
            elementType="jurisdictional_check"
            elementId={check.id}
            label="Give feedback on this gate"
          />
          <RevisionCompare
            submissionId={submissionId}
            elementType="jurisdictional_check"
            elementId={check.id}
          />
          <ContextDisclosure llmCallId={check.llm_call_id ?? null} />
        </div>
      </CardContent>
    </Card>
  );
}

// ─── Main panel ───────────────────────────────────────────────────────────────

interface Props {
  submissionId: string;
  studyId: string;
  /** Whether intake stage is complete — controls the Run button enabled state. */
  intakeComplete: boolean;
}

export function JurisdictionalPanel({ submissionId, studyId, intakeComplete }: Props) {
  const q = useJurisdictional(submissionId);
  const run = useRunGates(submissionId, studyId);
  const [runError, setRunError] = useState<string | null>(null);

  if (q.isLoading) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-muted-foreground">
            Loading jurisdictional state…
          </p>
        </CardContent>
      </Card>
    );
  }

  if (q.error || !q.data) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-destructive">
            {q.error ? String(q.error) : "Failed to load jurisdictional state."}
          </p>
        </CardContent>
      </Card>
    );
  }

  const state = q.data;
  const hasChecks = state.checks.length > 0;

  // Same block in both branches below: the first run has no gates yet, a
  // re-run has them. Either way the analyst needs to see something happening.
  const progress = (
    <RunProgress
      running={state.running}
      currentStep={
        state.current_step
          ? GATE_META[state.current_step as GateName]?.label ??
            state.current_step
          : null
      }
      done={state.gates_done}
      total={state.gates_expected}
      unit="gates"
    />
  );
  const isShortCircuited = state.short_circuited;
  const isStageComplete =
    !!state.stage_completed_at && !isShortCircuited;

  // Build a by-gate map for ordered rendering
  const checksByGate = Object.fromEntries(
    state.checks.map((c) => [c.gate, c]),
  ) as Partial<Record<GateName, JurisdictionalCheckOut>>;

  return (
    <div className="space-y-4">
      {/* Panel heading */}
      <div className="flex items-baseline justify-between">
        <h2 className="text-base font-semibold">
          Stage 2 — Jurisdictional Review
        </h2>
        <span
          className={cn(
            "rounded-full px-2.5 py-0.5 text-xs font-medium",
            state.stage_applicability === "applicable" &&
              "bg-success/10 text-success",
            state.stage_applicability === "not_applicable" &&
              "bg-muted text-muted-foreground",
            state.stage_applicability === "pending" &&
              "bg-muted text-muted-foreground",
            state.stage_applicability === "skipped" &&
              "bg-muted text-muted-foreground",
          )}
        >
          {state.stage_applicability.replace(/_/g, " ")}
        </span>
      </div>

      {/* Short-circuit banner */}
      {isShortCircuited && (
        <div className="rounded-md border border-warning/30 bg-warning/10 px-4 py-3">
          <p className="text-sm font-medium text-warning">
            This submission does not require full IRB review — Stages 3
            (Triage), 4 (Review) and 6 (Post-Approval) are not applicable.
          </p>
          {state.outcome_preview && (
            <p className="mt-1 text-sm text-warning">
              Determination outcome preview:{" "}
              <span className="font-semibold">
                {OUTCOME_DISPLAY[state.outcome_preview] ??
                  state.outcome_preview}
              </span>{" "}
              — the determination letter is drafted at Stage 5.
            </p>
          )}
        </div>
      )}

      {/* Completion banner */}
      {isStageComplete && (
        <div className="rounded-md border border-success/30 bg-success/10 px-4 py-3">
          <p className="text-sm font-medium text-success">
            Jurisdictional review complete — submission proceeds to Triage.
          </p>
        </div>
      )}

      {/* Pre-run state */}
      {!hasChecks && (
        <Card>
          <CardHeader>
            <CardTitle>Jurisdictional gates</CardTitle>
            <CardDescription>
              Three LLM-assisted gates determine whether this submission falls
              within the IRB's jurisdiction: Is it research? Does it involve
              human subjects? Is the institution engaged? Each gate produces an
              evidence-backed result for analyst review.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-col gap-3">
              {!intakeComplete && (
                <p className="text-xs text-warning bg-warning/10 rounded px-2 py-1">
                  Intake must be complete before jurisdictional gates can run.
                </p>
              )}
              <div>
                <Button
                  disabled={!intakeComplete || run.isPending || state.running}
                  title={
                    !intakeComplete
                      ? "Intake is not yet complete"
                      : "Run the three jurisdictional gates"
                  }
                  onClick={() => {
                    setRunError(null);
                    run.mutate(undefined, {
                      onSuccess: () => setRunError(null),
                      onError: (err) =>
                        setRunError(
                          err instanceof Error ? err.message : String(err),
                        ),
                    });
                  }}
                >
                  {run.isPending || state.running
                    ? "Running…"
                    : "Run jurisdictional gates"}
                </Button>
              </div>
              {progress}
              {runError && (
                <p className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
                  {runError}
                </p>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Gates have been run — show Re-run affordance and gate cards */}
      {hasChecks && (
        <>
          {progress}
          {/* Re-run controls (only shown when all pending gates are needs_review) */}
          {state.checks.every(
            (c) =>
              c.analyst_decision === null ||
              c.analyst_decision === "needs_review",
          ) &&
            state.checks.some((c) => c.analyst_decision !== null) && (
              <div className="flex items-center gap-3">
                <Button
                  size="sm"
                  variant="outline"
                  disabled={run.isPending || state.running}
                  title="Re-run allowed when only needs-review decisions exist"
                  onClick={() => {
                    setRunError(null);
                    run.mutate(undefined, {
                      onSuccess: () => setRunError(null),
                      onError: (err) =>
                        setRunError(
                          err instanceof Error ? err.message : String(err),
                        ),
                    });
                  }}
                >
                  {run.isPending || state.running
                    ? "Running…"
                    : "Re-run gates"}
                </Button>
                {runError && (
                  <p className="text-xs text-destructive">{runError}</p>
                )}
              </div>
            )}

          {/* Gate cards in order */}
          {GATE_ORDER.map((gate) => {
            const check = checksByGate[gate];
            if (!check) return null;
            return (
              <GateCard
                key={gate}
                gate={gate}
                check={check}
                submissionId={submissionId}
                studyId={studyId}
              />
            );
          })}
        </>
      )}
    </div>
  );
}
