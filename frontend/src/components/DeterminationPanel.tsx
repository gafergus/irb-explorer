import { useEffect, useState } from "react";
import { toast } from "sonner";

import type { components } from "@/api/types.gen";
import { CopyButton } from "@/components/CopyButton";
import { LintBadge, LintFlagList, LintMarkedText } from "@/components/LintFlags";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { PiResponseForm } from "@/components/PiResponseForm";
import { RevisionCard, checkLabel } from "@/components/RevisionCard";
import {
  useCloseStudy,
  useConfirmLetter,
  useDecideDetermination,
  useDetermination,
  useDraftLetter,
  useFinalize,
  useJudgeStipulation,
  useRecordPiResponse,
  useReviewRevision,
  useRunDetermination,
  useSetStipulations,
  useSubmitRevision,
} from "@/hooks/useDetermination";
import {
  outcomeClipboardText,
  plainText,
  stipulationClipboardText,
} from "@/lib/clipboardText";
import { cn } from "@/lib/utils";

type Outcome = "approved" | "contingent" | "deferred" | "disapproved";
type StipulationOut = components["schemas"]["StipulationOut"];
type DraftStipulationOut =
  components["schemas"]["DraftStipulationOut"];


const OUTCOME_LABEL: Record<Outcome, string> = {
  approved: "Approved",
  contingent: "Contingent (modifications required)",
  deferred: "Deferred",
  disapproved: "Disapproved",
};

const OUTCOME_TONE: Record<string, string> = {
  approved: "bg-success/10 text-success",
  contingent: "bg-warning/10 text-warning",
  deferred: "bg-muted text-muted-foreground",
  disapproved: "bg-destructive/10 text-destructive",
};

interface Props {
  submissionId: string;
  studyId: string;
  reviewComplete: boolean;
}

interface StipRow {
  seq: number;
  text: string;
  citation_section_id: string;
  /** Which Stage 4 check / finding this came from. Carried across from the
   *  draft so a PI response can be re-reviewed against the right check; null
   *  for a stipulation the analyst typed from nothing. */
  source_check_id: string | null;
  source_finding_id: string | null;
}

export function DeterminationPanel({ submissionId, studyId, reviewComplete }: Props) {
  const q = useDetermination(submissionId);
  const runM = useRunDetermination(submissionId, studyId);
  const decideM = useDecideDetermination(submissionId, studyId);
  const stipsM = useSetStipulations(submissionId, studyId);
  const draftM = useDraftLetter(submissionId, studyId);
  const confirmM = useConfirmLetter(submissionId, studyId);
  const revisionM = useSubmitRevision(submissionId, studyId);
  const piResponseM = useRecordPiResponse(submissionId, studyId);
  const reviewRevisionM = useReviewRevision(submissionId, studyId);
  const closeM = useCloseStudy(submissionId, studyId);
  const judgeM = useJudgeStipulation(submissionId, studyId);
  const finalizeM = useFinalize(submissionId, studyId);

  const state = q.data;
  const decided = !!state?.outcome;

  const [outcome, setOutcome] = useState<Outcome>("contingent");
  const [rationale, setRationale] = useState("");
  const [stips, setStips] = useState<StipRow[]>([]);
  const [showResponseForm, setShowResponseForm] = useState(false);

  // Seed the form from server state (suggested outcome + any saved stipulations).
  useEffect(() => {
    if (!state) return;
    if (state.suggested_outcome && !decided) {
      setOutcome(state.suggested_outcome as Outcome);
    }
    if (state.rationale) setRationale(state.rationale);
    if (state.stipulations?.length) {
      // Saved rows win. The analyst has already edited and stored these, and
      // re-seeding from drafts would throw their wording away.
      setStips(
        state.stipulations.map((s: StipulationOut) => ({
          seq: s.seq,
          text: s.text,
          citation_section_id: s.citation_section_id ?? "",
          source_check_id: s.source_check_id ?? null,
          source_finding_id: null,
        })),
      );
    } else if (state.draft_stipulations?.length) {
      // Nothing saved yet — seed from the drafts the server built out of the
      // confirmed Stage 4 findings.
      //
      // This branch is the fix for a defect an SME hit on 2026-08-19:
      // "several findings which I confirmed, but when I pushed to stage 5 ...
      // none of the findings were pulled in as stipulations". The server had
      // been computing and returning `draft_stipulations` all along, with
      // passing unit tests; this component only ever read `stipulations`,
      // which is empty until someone saves. Both halves worked and the join
      // did not exist, so the analyst got a blank form.
      //
      // They arrive editable, not committed. Nothing is sent to an
      // investigator until the analyst saves them and confirms the letter —
      // the draft-then-confirm rule is untouched.
      setStips(
        state.draft_stipulations.map((d: DraftStipulationOut) => ({
          seq: d.seq,
          text: d.text,
          citation_section_id: d.citation_section_id ?? "",
          source_check_id: d.source_check_id ?? null,
          source_finding_id: d.source_finding_id ?? null,
        })),
      );
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state?.suggested_outcome, state?.outcome, state?.draft_stipulations?.length]);

  // "Not run" means no determination draft exists yet — key this on the draft
  // (suggested_outcome), NOT on stage applicability. Review completion flips the
  // stage to "applicable" before any draft is run; keying on applicability hid
  // the "Open determination" button while showing the form, so stipulations
  // POSTed with no draft and 404'd. The Open button stays gated on reviewComplete.
  const notRun = !state?.suggested_outcome;

  const addStip = () =>
    setStips((rows) => [
      ...rows,
      {
        seq: rows.length + 1,
        text: "",
        citation_section_id: "",
        source_check_id: null,
        source_finding_id: null,
      },
    ]);
  const removeStip = (i: number) =>
    setStips((rows) => rows.filter((_, idx) => idx !== i).map((r, idx) => ({ ...r, seq: idx + 1 })));

  async function confirmOutcome() {
    try {
      if (outcome === "contingent") {
        await stipsM.mutateAsync({
          stipulations: stips.map((s) => ({
            seq: s.seq,
            text: s.text,
            citation_section_id: s.citation_section_id || null,
            source_check_id: s.source_check_id,
            source_finding_id: s.source_finding_id,
          })),
        });
      }
      await decideM.mutateAsync({ outcome, rationale: rationale.trim() || null });
      toast.success(`Determination recorded: ${OUTCOME_LABEL[outcome]}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Failed to record determination");
    }
  }

  const letter = state?.letter;
  // The two post-letter doors (SME round two, item 3). Neither is offered
  // before the letter is confirmed: nothing has been issued for the PI to
  // respond to, and closing a study with an unissued determination would
  // start its retention clock on a decision nobody has communicated.
  const letterConfirmed = !!state?.letter_confirmed;
  const studyClosed = state?.study_status === "closed";
  const revisions = state?.revisions ?? [];
  const latestCycle = state?.revision_cycle ?? 0;
  const expectedChecks = new Set(
    (state?.stipulations ?? [])
      .filter((s) => s.adequacy !== "adequate" && s.source_check_id)
      .map((s) => s.source_check_id),
  ).size;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Stage 5 · Determination</CardTitle>
        <CardDescription>
          {decided
            ? "Outcome recorded. Draft and confirm the PI letter below."
            : "Choose the determination outcome and draft the letter to the PI. The analyst owns every transition; letters are drafts until confirmed."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {notRun && (
          <div className="flex flex-wrap items-center gap-3">
            <p className="text-sm text-muted-foreground">
              {reviewComplete
                ? "Review is complete. Open the determination to see the suggested outcome."
                : "Complete the Stage 4 review (disposition all findings) before opening the determination."}
            </p>
            <Button
              disabled={!reviewComplete || runM.isPending}
              onClick={() =>
                runM.mutate(undefined, {
                  onError: (err) =>
                    toast.error(err instanceof Error ? err.message : "Cannot open determination"),
                })
              }
            >
              {runM.isPending ? "Opening…" : "Open determination"}
            </Button>
          </div>
        )}

        {!notRun && state && (
          <>
            {state.suggested_outcome && !decided && (
              <div className="text-sm">
                <span className="text-muted-foreground">Suggested from review findings: </span>
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 text-xs font-medium",
                    OUTCOME_TONE[state.suggested_outcome] ?? "bg-muted",
                  )}
                >
                  {OUTCOME_LABEL[state.suggested_outcome as Outcome] ?? state.suggested_outcome}
                </span>
              </div>
            )}

            {decided ? (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span className="text-muted-foreground">Outcome: </span>
                <span
                  className={cn(
                    "rounded-full px-2 py-0.5 text-xs font-medium",
                    OUTCOME_TONE[state.outcome ?? ""] ?? "bg-muted",
                  )}
                >
                  {OUTCOME_LABEL[state.outcome as Outcome] ?? state.outcome}
                </span>
                <CopyButton
                  title="Copy outcome"
                  text={() =>
                    outcomeClipboardText(
                      OUTCOME_LABEL[state.outcome as Outcome] ?? String(state.outcome),
                      state.rationale,
                    )
                  }
                />
              </div>
            ) : (
              <div className="space-y-4">
                <label className="flex flex-col gap-1 text-sm">
                  <span className="font-medium">Outcome</span>
                  <select
                    aria-label="Determination outcome"
                    title="Determination outcome"
                    value={outcome}
                    onChange={(e) => setOutcome(e.target.value as Outcome)}
                    className="h-9 w-full max-w-md rounded-md border border-border bg-background px-2 text-sm"
                  >
                    {(Object.keys(OUTCOME_LABEL) as Outcome[]).map((o) => (
                      <option key={o} value={o}>
                        {OUTCOME_LABEL[o]}
                      </option>
                    ))}
                  </select>
                </label>

                {outcome === "contingent" && (
                  <div className="space-y-2 rounded-md border border-border p-3">
                    <div className="flex items-center justify-between">
                      <span className="text-sm font-medium">Stipulations</span>
                      <Button type="button" size="sm" variant="outline" onClick={addStip}>
                        Add stipulation
                      </Button>
                    </div>
                    {stips.length === 0 && (
                      <p className="text-xs text-muted-foreground">
                        Add the required modifications the PI must make.
                      </p>
                    )}
                    {stips.map((s, i) => (
                      <div key={i} className="flex flex-wrap items-start gap-2">
                        <span className="mt-2 w-5 text-sm text-muted-foreground">{s.seq}.</span>
                        <textarea
                          value={s.text}
                          placeholder="Required modification…"
                          onChange={(e) =>
                            setStips((rows) =>
                              rows.map((r, idx) => (idx === i ? { ...r, text: e.target.value } : r)),
                            )
                          }
                          className="min-h-[44px] flex-1 rounded-md border border-border bg-background px-2 py-1.5 text-sm"
                        />
                        <input
                          value={s.citation_section_id}
                          placeholder="45_CFR_46.116"
                          aria-label={`Citation for stipulation ${s.seq}`}
                          title={`Citation for stipulation ${s.seq}`}
                          onChange={(e) =>
                            setStips((rows) =>
                              rows.map((r, idx) =>
                                idx === i ? { ...r, citation_section_id: e.target.value } : r,
                              ),
                            )
                          }
                          className="h-9 w-40 rounded-md border border-border bg-background px-2 font-mono text-xs"
                        />
                        <CopyButton
                          title={`Copy stipulation ${s.seq}`}
                          disabled={!s.text.trim()}
                          text={() =>
                            stipulationClipboardText(s.seq, s.text, s.citation_section_id)
                          }
                        />
                        <Button type="button" size="sm" variant="ghost" onClick={() => removeStip(i)}>
                          ✕
                        </Button>
                      </div>
                    ))}
                  </div>
                )}

                <label className="flex flex-col gap-1 text-sm">
                  <span className="flex items-center gap-2 font-medium">
                    Rationale
                    <LintBadge flags={state.rationale_lint_flags ?? []} />
                  </span>
                  <textarea
                    value={rationale}
                    onChange={(e) => setRationale(e.target.value)}
                    placeholder="Basis for the determination (appears in the PI letter)…"
                    className="min-h-[80px] rounded-md border border-border bg-background px-2 py-1.5 text-sm"
                  />
                </label>
                {/* Flags describe the SAVED rationale, so they lag unsaved
                    edits by one round trip. Advisory either way — the analyst
                    decides; nothing here rewrites their words. */}
                <LintFlagList flags={state.rationale_lint_flags ?? []} />

                <Button
                  disabled={decideM.isPending || stipsM.isPending}
                  onClick={confirmOutcome}
                >
                  {decideM.isPending ? "Recording…" : "Confirm outcome"}
                </Button>
              </div>
            )}

            {decided && (
              <div className="space-y-3 border-t border-border pt-4">
                <div className="flex flex-wrap items-center gap-3">
                  <Button
                    variant="outline"
                    disabled={draftM.isPending}
                    onClick={() =>
                      draftM.mutate(undefined, {
                        onSuccess: () => toast.success("Draft letter generated"),
                        onError: (err) =>
                          toast.error(err instanceof Error ? err.message : "Draft failed"),
                      })
                    }
                  >
                    {draftM.isPending ? "Drafting…" : letter ? "Regenerate draft" : "Generate PI letter"}
                  </Button>
                  {letter && (
                    <span
                      className={cn(
                        "rounded-full px-2 py-0.5 text-xs font-medium",
                        letter.confirmed_at
                          ? "bg-success/10 text-success"
                          : "bg-warning/10 text-warning",
                      )}
                    >
                      {letter.confirmed_at ? "Issued" : "Draft"}
                    </span>
                  )}
                  {letter && (
                    <CopyButton
                      title="Copy letter"
                      label="Copy letter"
                      text={() => plainText(letter.rendered_markdown)}
                    />
                  )}
                  {letter && !letter.confirmed_at && (
                    <Button
                      disabled={confirmM.isPending}
                      onClick={() =>
                        confirmM.mutate(undefined, {
                          onSuccess: () => toast.success("Letter confirmed & issued"),
                          onError: (err) =>
                            toast.error(err instanceof Error ? err.message : "Confirm failed"),
                        })
                      }
                    >
                      {confirmM.isPending ? "Confirming…" : "Confirm & issue letter"}
                    </Button>
                  )}
                </div>

                {letter && (
                  <pre className="max-h-[420px] overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-4 text-xs leading-relaxed">
                    {letter.rendered_markdown}
                  </pre>
                )}
              </div>
            )}

            {decided && letterConfirmed && (
              <div className="space-y-3 border-t border-border pt-4">
                <div className="text-sm font-medium">After the letter</div>
                <p className="text-xs text-muted-foreground">
                  {state.outcome === "contingent"
                    ? "Close the study, or record the PI's response and have VIA review it against the stipulations."
                    : "The determination has been issued. Close the study when its record is complete."}
                </p>
                <div className="flex flex-wrap items-center gap-3">
                  <Button
                    variant="outline"
                    disabled={studyClosed || closeM.isPending}
                    onClick={() => {
                      if (!window.confirm("Close this study? This starts the retention clock and cannot be undone.")) return;
                      closeM.mutate(undefined, {
                        onSuccess: () => toast.success("Study closed"),
                        onError: (err) =>
                          toast.error(err instanceof Error ? err.message : "Close failed"),
                      });
                    }}
                  >
                    {studyClosed ? "Study closed" : closeM.isPending ? "Closing…" : "Close study"}
                  </Button>
                  {state.outcome === "contingent" && !studyClosed && (
                    <Button
                      variant={showResponseForm ? "outline" : "default"}
                      onClick={() => setShowResponseForm((v) => !v)}
                    >
                      {showResponseForm ? "Cancel" : "Record PI response"}
                    </Button>
                  )}
                </div>

                {showResponseForm && state.outcome === "contingent" && (
                  <PiResponseForm
                    pending={piResponseM.isPending || revisionM.isPending}
                    onSubmitDocuments={async (args) => {
                      try {
                        await piResponseM.mutateAsync(args);
                        toast.success("PI response recorded — documents are being processed");
                      } catch (e) {
                        toast.error(e instanceof Error ? e.message : "Failed to record the response");
                        throw e;
                      }
                    }}
                    onSubmitSummary={async (summary) => {
                      try {
                        await revisionM.mutateAsync({ pi_response: summary });
                        toast.success("PI response recorded");
                      } catch (e) {
                        toast.error(e instanceof Error ? e.message : "Failed to record the response");
                        throw e;
                      }
                    }}
                    onDone={() => setShowResponseForm(false)}
                  />
                )}

                {state.outcome === "contingent" && revisions.length > 0 && (
                  <div className="space-y-3">
                    {[...revisions]
                      .sort((a, b) => b.cycle - a.cycle)
                      .map((rev) => (
                        <RevisionCard
                          key={rev.id}
                          revision={rev}
                          isLatest={rev.cycle === latestCycle}
                          expectedChecks={expectedChecks}
                          reviewPending={reviewRevisionM.isPending}
                          onReview={(revisionId) =>
                            reviewRevisionM.mutate(revisionId, {
                              onSuccess: () => toast.success("VIA is reviewing the response"),
                              onError: (err) =>
                                toast.error(err instanceof Error ? err.message : "Review failed"),
                            })
                          }
                        />
                      ))}

                    <div className="space-y-2 rounded-md border border-border p-3">
                      <div className="text-sm font-medium">Stipulation adequacy</div>
                      <p className="text-xs text-muted-foreground">
                        VIA proposes; you decide. A proposal is what the re-run check found —
                        confirm or overrule each one.
                      </p>
                      {state.stipulations.map((s) => (
                        <div key={s.id} className="space-y-1 border-b border-border/60 pb-2 last:border-0">
                          <div className="flex flex-wrap items-center gap-2 text-sm">
                            <span className="flex-1">
                              {s.seq}.{" "}
                              <LintMarkedText text={s.text} flags={s.lint_flags ?? []} />
                            </span>
                            <CopyButton
                              title={`Copy stipulation ${s.seq}`}
                              text={() =>
                                stipulationClipboardText(s.seq, s.text, s.citation_section_id)
                              }
                            />
                            {(["adequate", "inadequate"] as const).map((a) => (
                              <button
                                key={a}
                                type="button"
                                onClick={() => judgeM.mutate({ stipulationId: s.id, adequacy: a })}
                                className={cn(
                                  "rounded-md border px-2 py-1 text-xs capitalize",
                                  s.adequacy === a
                                    ? a === "adequate"
                                      ? "border-success bg-success/10 text-success"
                                      : "border-destructive bg-destructive/10 text-destructive"
                                    : "border-border text-muted-foreground hover:bg-accent",
                                )}
                              >
                                {a}
                              </button>
                            ))}
                          </div>
                          {s.proposed_adequacy ? (
                            <p
                              className={cn(
                                "text-xs",
                                s.proposed_adequacy === "adequate" ? "text-success" : "text-destructive",
                              )}
                              data-testid={`proposal-${s.seq}`}
                            >
                              VIA proposes <strong>{s.proposed_adequacy}</strong> — from{" "}
                              {checkLabel(s.proposed_from_check_id ?? "")} (
                              {(s.proposed_check_outcome ?? "").replace(/_/g, " ")}).
                              {s.adequacy ? "" : " Confirm above."}
                            </p>
                          ) : (
                            <p className="text-xs text-muted-foreground">
                              {s.source_check_id
                                ? "No proposal yet — ask VIA to review the latest response."
                                : "Analyst-authored stipulation; no check speaks to it. Judge it by hand."}
                            </p>
                          )}
                        </div>
                      ))}
                      <Button
                        disabled={finalizeM.isPending || !state.all_stipulations_adequate}
                        onClick={() =>
                          finalizeM.mutate(
                            { outcome: "approved" },
                            {
                              onSuccess: () =>
                                toast.success("Final approval issued — generate the approval letter"),
                              onError: (err) =>
                                toast.error(err instanceof Error ? err.message : "Finalize failed"),
                            },
                          )
                        }
                      >
                        {finalizeM.isPending ? "Finalizing…" : "Issue final approval"}
                      </Button>
                      {!state.all_stipulations_adequate && (
                        <p className="text-xs text-muted-foreground">
                          Mark every stipulation adequate to enable final approval, or record another
                          PI response.
                        </p>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
