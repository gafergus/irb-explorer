/**
 * Stage 3 Triage panel.
 *
 * Renders:
 *  - Nothing when the triage stage is not_applicable (short-circuited by
 *    jurisdictional gates).
 *  - Pre-run: explainer + "Run triage" button.
 *  - Classification card: proposed type badge, confidence badge, subpart chips,
 *    evidence blockquote, reasoning, prompt_version.
 *  - Document requirements card: missing required (destructive), missing
 *    conditional (amber), satisfied count.
 *  - Decision controls when unconfirmed: Accept / Modify expander.
 *  - Confirmed state: read-only summary + completion banner.
 *
 * Vocabulary: Exempt / Expedited / Convened. Never "Full Board" or "rejected".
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
import {
  useTriage,
  useRunTriage,
  useDecideTriage,
} from "@/hooks/useTriage";
import type { components } from "@/api/types.gen";
import {
  ConfidenceBadge,
  ReasonCodeSelect,
} from "@/components/review-shared";

type TriageState = components["schemas"]["TriageState"];
type TriageClassificationOut = components["schemas"]["TriageClassificationOut"];
type ReviewType = components["schemas"]["TriageDecisionIn"]["review_type"];

// ─── Constants ────────────────────────────────────────────────────────────────

/** Display names for the seven review-type pathways.
 *  Vocabulary: Exempt / Expedited / Convened. Never "Full Board". */
const REVIEW_TYPE_DISPLAY: Record<ReviewType, string> = {
  exempt: "Exempt",
  expedited_other: "Expedited — Other",
  expedited_drug: "Expedited — Drug",
  expedited_device: "Expedited — Device",
  convened_other: "Convened — Other",
  convened_drug: "Convened — Drug",
  convened_device: "Convened — Device",
};

const ALL_REVIEW_TYPES: ReviewType[] = [
  "exempt",
  "expedited_other",
  "expedited_drug",
  "expedited_device",
  "convened_other",
  "convened_drug",
  "convened_device",
];

/** Human-readable document kind labels. */
const KIND_DISPLAY: Record<string, string> = {
  complete_application: "Complete Application",
  protocol: "Protocol",
  consent: "Consent Form",
  hipaa_auth: "HIPAA Authorization",
  ib_drug_label: "Investigator Brochure / Drug Label",
  ifu_user_manual: "Instructions for Use / User Manual",
  fda_510k_pma_order: "FDA 510(k) / PMA Order",
  fda_ind_ide_letter: "FDA IND / IDE Letter",
  pharmacy_manual: "Pharmacy Manual",
  lab_manual: "Lab Manual",
  survey: "Survey / Questionnaire",
  recruitment_material: "Recruitment Material",
  other: "Other",
};

// ─── Helpers ──────────────────────────────────────────────────────────────────

function kindLabel(kind: string): string {
  return KIND_DISPLAY[kind] ?? kind.replace(/_/g, " ");
}

// ─── Badges ───────────────────────────────────────────────────────────────────

function ReviewTypeBadge({ type }: { type: ReviewType }) {
  const isConvened = type.startsWith("convened");
  const isExempt = type === "exempt";
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-semibold",
        isExempt && "bg-emerald-500/10 text-emerald-700",
        !isExempt &&
          !isConvened &&
          "bg-amber-500/10 text-amber-700",
        isConvened &&
          "bg-destructive/10 text-destructive",
      )}
    >
      {REVIEW_TYPE_DISPLAY[type]}
    </span>
  );
}

// ─── Subpart chips ────────────────────────────────────────────────────────────

function SubpartChips({
  classification,
}: {
  classification: TriageClassificationOut;
}) {
  const { subpart_b, subpart_c, subpart_d } = classification;
  const allNull = subpart_b === null && subpart_c === null && subpart_d === null;

  if (allNull) {
    return (
      <p className="text-xs text-muted-foreground italic">
        Subpart flags not assessed
      </p>
    );
  }

  return (
    <div className="flex flex-wrap gap-1.5">
      {subpart_b === true && (
        <span className="inline-flex items-center rounded px-2 py-0.5 text-xs font-medium bg-amber-500/10 text-amber-700">
          Subpart B applies
        </span>
      )}
      {subpart_c === true && (
        <span className="inline-flex items-center rounded px-2 py-0.5 text-xs font-medium bg-amber-500/10 text-amber-700">
          Subpart C applies
        </span>
      )}
      {subpart_d === true && (
        <span className="inline-flex items-center rounded px-2 py-0.5 text-xs font-medium bg-amber-500/10 text-amber-700">
          Subpart D applies
        </span>
      )}
      {subpart_b === false && subpart_c === false && subpart_d === false && (
        <span className="text-xs text-muted-foreground">
          No subpart flags apply
        </span>
      )}
    </div>
  );
}

// ─── Classification card ──────────────────────────────────────────────────────

function ClassificationCard({
  classification,
}: {
  classification: TriageClassificationOut;
}) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>Classification</CardTitle>
            <CardDescription className="mt-1">
              LLM-proposed review-type pathway — analyst confirmation required.
            </CardDescription>
          </div>
          <div className="flex flex-shrink-0 items-center gap-2">
            <ReviewTypeBadge type={classification.proposed_review_type} />
            <ConfidenceBadge confidence={classification.confidence} />
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        {/* Subpart chips */}
        <SubpartChips classification={classification} />

        {/* Evidence excerpt */}
        {classification.evidence_excerpt && (
          <blockquote className="border-l-4 border-border pl-4 text-sm italic text-muted-foreground">
            {classification.evidence_excerpt}
          </blockquote>
        )}

        {/* Reasoning */}
        {classification.reasoning && (
          <p className="text-sm text-foreground">{classification.reasoning}</p>
        )}

        {/* Prompt version */}
        {classification.prompt_version && (
          <p className="text-xs text-muted-foreground">
            Prompt version:{" "}
            <code className="rounded bg-muted px-1 py-0.5">
              {classification.prompt_version}
            </code>
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// ─── Requirements card ────────────────────────────────────────────────────────

function RequirementsCard({
  requirements,
}: {
  requirements: NonNullable<TriageState["requirements"]>;
}) {
  const hasMissingRequired = requirements.missing_required.length > 0;
  const hasMissingConditional = requirements.missing_conditional.length > 0;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>Document Requirements</CardTitle>
        <CardDescription>
          Requirements for{" "}
          <span className="font-medium">
            {REVIEW_TYPE_DISPLAY[requirements.review_type]}
          </span>{" "}
          per the SME-owned matrix.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {/* Missing required */}
        {hasMissingRequired && (
          <div>
            <p className="text-xs font-medium text-destructive uppercase tracking-wide mb-1">
              Missing required
            </p>
            <ul className="space-y-1">
              {requirements.missing_required.map((kind) => (
                <li key={kind} className="flex items-center gap-2 text-sm text-destructive">
                  <span className="flex-shrink-0 w-3.5 h-3.5 rounded-full border-2 border-destructive" />
                  {kindLabel(kind)}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Missing conditional */}
        {hasMissingConditional && (
          <div>
            <p className="text-xs font-medium text-amber-700 uppercase tracking-wide mb-1">
              Missing conditional
            </p>
            <ul className="space-y-1">
              {requirements.missing_conditional.map((kind) => (
                <li key={kind} className="flex items-center gap-2 text-sm text-amber-700">
                  <span className="flex-shrink-0 w-3.5 h-3.5 rounded-full border-2 border-amber-500" />
                  {kindLabel(kind)}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Satisfied count */}
        {requirements.satisfied.length > 0 && (
          <p className="text-xs text-muted-foreground">
            {requirements.satisfied.length} document
            {requirements.satisfied.length === 1 ? "" : "s"} satisfied
          </p>
        )}

        {!hasMissingRequired && !hasMissingConditional && (
          <p className="text-sm text-emerald-700">
            All required and conditional documents are present.
          </p>
        )}
      </CardContent>
    </Card>
  );
}

// ─── Decision controls ────────────────────────────────────────────────────────

interface DecisionControlsProps {
  classification: TriageClassificationOut;
  submissionId: string;
  studyId: string;
}

function DecisionControls({
  classification,
  submissionId,
  studyId,
}: DecisionControlsProps) {
  const decide = useDecideTriage(submissionId, studyId);
  const [mode, setMode] = useState<"modify" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const proposedType = classification.proposed_review_type;

  // Modify choices: all seven types except the proposed one.
  const modifyChoices = ALL_REVIEW_TYPES.filter((t) => t !== proposedType);

  // Initialize select to the first available non-proposed type.
  const [modifyType, setModifyType] = useState<ReviewType>(
    () => modifyChoices[0],
  );
  const [reasonCode, setReasonCode] = useState("");

  function handleAccept() {
    setError(null);
    decide.mutate(
      { action: "accept", review_type: proposedType },
      {
        onError: (err) =>
          setError(err instanceof Error ? err.message : String(err)),
      },
    );
  }

  function handleModify() {
    if (!reasonCode) {
      setError("A reason code is required when modifying the classification.");
      return;
    }
    setError(null);
    decide.mutate(
      { action: "modify", review_type: modifyType, reason_code: reasonCode },
      {
        onError: (err) =>
          setError(err instanceof Error ? err.message : String(err)),
      },
    );
  }

  const isPending = decide.isPending;

  return (
    <div className="space-y-3 border-t border-border pt-4">
      <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
        Analyst decision required
      </p>

      <div className="flex flex-wrap gap-2">
        {/* Accept proposed classification */}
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
          {isPending ? "Saving…" : "Accept proposed classification"}
        </Button>

        {/* Modify toggle */}
        <Button
          size="sm"
          variant="outline"
          disabled={isPending}
          onClick={() => {
            setError(null);
            setMode(mode === "modify" ? null : "modify");
          }}
        >
          Modify
        </Button>
      </div>

      {/* Modify expander */}
      {mode === "modify" && (
        <div className="rounded-md border border-border bg-muted/40 p-4 space-y-3">
          {/* Review type select */}
          <div className="flex flex-col gap-1">
            <Label htmlFor="modify-review-type">
              Review type <span className="text-destructive">*</span>
            </Label>
            <select
              id="modify-review-type"
              aria-label="Review type"
              title="Review type"
              value={modifyType}
              onChange={(e) => setModifyType(e.target.value as ReviewType)}
              className="h-9 rounded-md border border-border bg-background px-2 text-sm"
            >
              {modifyChoices.map((rt) => (
                <option key={rt} value={rt}>
                  {REVIEW_TYPE_DISPLAY[rt]}
                </option>
              ))}
            </select>
          </div>

          {/* Reason code select */}
          <ReasonCodeSelect
            idSuffix="modify"
            value={reasonCode}
            onChange={setReasonCode}
          />

          <Button
            size="sm"
            disabled={isPending || !reasonCode}
            onClick={handleModify}
          >
            {isPending ? "Saving…" : "Confirm modification"}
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

// ─── Confirmed read-only display ──────────────────────────────────────────────

function ConfirmedDisplay({
  classification,
}: {
  classification: TriageClassificationOut;
}) {
  const actionLabel: Record<string, string> = {
    accept: "Accepted",
    modify: "Modified",
  };

  const finalType =
    classification.analyst_review_type ?? classification.proposed_review_type;
  const action = classification.analyst_action
    ? (actionLabel[classification.analyst_action] ?? classification.analyst_action)
    : null;
  const decidedAt = classification.analyst_decided_at
    ? new Date(classification.analyst_decided_at).toLocaleString()
    : null;

  return (
    <div className="space-y-3">
      <div className="mt-4 space-y-1.5 border-t border-border pt-4">
        <p className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Analyst decision
        </p>
        <div className="flex flex-wrap items-center gap-3">
          {action && (
            <span className="text-sm font-medium">{action}</span>
          )}
          <ReviewTypeBadge type={finalType} />
          {classification.analyst_reason_code && (
            <span className="text-xs text-muted-foreground">
              reason: {classification.analyst_reason_code.replace(/_/g, " ")}
            </span>
          )}
          {decidedAt && (
            <span className="text-xs text-muted-foreground">{decidedAt}</span>
          )}
        </div>
      </div>

      {/* Completion banner */}
      <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-4 py-3">
        <p className="text-sm font-medium text-emerald-700">
          Triage confirmed — submission proceeds to Review (Stage 4).
        </p>
      </div>
    </div>
  );
}

// ─── Main panel ───────────────────────────────────────────────────────────────

interface Props {
  submissionId: string;
  studyId: string;
  /** Whether the triage stage is applicable — false hides the panel entirely
   *  (submission was short-circuited at Stage 2). */
  triageApplicable: boolean;
}

export function TriagePanel({ submissionId, studyId, triageApplicable }: Props) {
  const q = useTriage(submissionId, triageApplicable);
  const run = useRunTriage(submissionId, studyId);
  const [runError, setRunError] = useState<string | null>(null);

  // Hide entirely when stage is not_applicable (jurisdictional short-circuit).
  if (!triageApplicable) return null;

  if (q.isLoading) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-muted-foreground">
            Loading triage state…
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
            {q.error
              ? String(q.error)
              : "Failed to load triage state."}
          </p>
        </CardContent>
      </Card>
    );
  }

  const state = q.data;
  const classification = state.classification;
  const requirements = state.requirements;
  const isConfirmed = state.confirmed;
  const hasClassification = classification !== null;

  return (
    <div className="space-y-4">
      {/* Panel heading */}
      <div className="flex items-baseline justify-between">
        <h2 className="text-base font-semibold">Stage 3 — Triage</h2>
        <span
          className={cn(
            "rounded-full px-2.5 py-0.5 text-xs font-medium",
            state.stage_applicability === "applicable" &&
              "bg-emerald-500/10 text-emerald-700",
            (state.stage_applicability === "not_applicable" ||
              state.stage_applicability === "pending" ||
              state.stage_applicability === "skipped") &&
              "bg-muted text-muted-foreground",
          )}
        >
          {state.stage_applicability.replace(/_/g, " ")}
        </span>
      </div>

      {/* Pre-run state */}
      {!hasClassification && (
        <Card>
          <CardHeader>
            <CardTitle>Triage classification</CardTitle>
            <CardDescription>
              Stage 3 — Triage classifies the submission into one of the seven
              review pathways; the analyst confirms. The LLM proposes a
              classification with evidence, confidence, and subpart flags.
              No pathway is selected automatically.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-col gap-3">
              {/*
               * Trust boundary: the backend guarantees the triage stage is
               * `applicable` only after jurisdictional completion. This panel
               * trusts `triageApplicable` (the prop already gates rendering
               * above) and adds no separate jurisdictional-completion check —
               * unlike JurisdictionalPanel, which checks `intakeComplete`
               * before enabling its Run button.
               */}
              <div>
                <Button
                  disabled={run.isPending || isConfirmed}
                  title={
                    isConfirmed
                      ? "Triage is already confirmed"
                      : "Run the Stage 3 triage classifier"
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
                  {run.isPending ? "Queuing…" : "Run triage"}
                </Button>
              </div>
              {runError && (
                <p className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
                  {runError}
                </p>
              )}
            </div>
          </CardContent>
        </Card>
      )}

      {/* Classification exists — show the cards */}
      {hasClassification && (
        <>
          {/*
           * Re-run affordance when unconfirmed.
           *
           * Gating difference from JurisdictionalPanel: triage produces a
           * single classification result, so re-run is available any time
           * before the analyst confirms — no needs-review-only guard needed.
           * Compare: gates re-run only when all decided gates are needs_review
           * (a gate with a final yes/no blocks re-run so the record is stable).
           */}
          {!isConfirmed && (
            <div className="flex items-center gap-3">
              <Button
                size="sm"
                variant="outline"
                disabled={run.isPending}
                title="Re-run the triage classifier to replace the current classification"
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
                {run.isPending ? "Queuing…" : "Re-run triage"}
              </Button>
              {runError && (
                <p className="text-xs text-destructive">{runError}</p>
              )}
            </div>
          )}

          {/* Classification card */}
          <ClassificationCard classification={classification} />

          {/* Requirements card */}
          {requirements !== null && (
            <RequirementsCard requirements={requirements} />
          )}

          {/* Decision controls or confirmed display */}
          <Card>
            <CardContent className="pt-6">
              {!isConfirmed ? (
                <DecisionControls
                  key={classification.proposed_review_type}
                  classification={classification}
                  submissionId={submissionId}
                  studyId={studyId}
                />
              ) : (
                <ConfirmedDisplay classification={classification} />
              )}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
