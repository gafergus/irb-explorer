/**
 * Element-level analyst feedback: reason codes, free text, dictation, and an
 * optional steer-and-rerun.
 *
 * Two components:
 *  - <FeedbackControl>  — the capture affordance, collapsed by default
 *  - <RevisionCompare>  — side-by-side v1 vs vN after a steer
 *
 * Three rules this file exists to enforce, all from the plan's safety section:
 *
 * 1. Nothing here opens on its own. The analyst reads the model's proposal
 *    first; a feedback box that is already open is an invitation to react
 *    before reading.
 * 2. The steer control is offered only when the SERVER says the element is
 *    rerunnable and the cap is not reached. We never infer it locally.
 * 3. A revision > 0 is labelled as analyst-steered wherever it appears. That
 *    label is the mitigation for hard constraint #3's inverse failure — an
 *    analyst arguing a finding into existence with the audit trail crediting
 *    the model. See SME ask SP1.
 */

import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";
import { REASON_CODES } from "@/components/review-shared";
import { DictationIntro } from "@/components/DictationIntro";
import {
  useDictationCapability,
  useElementHistory,
  useRecordFeedback,
  useTranscribe,
} from "@/hooks/useFeedback";
import type { components } from "@/api/types.gen";

type ElementType = components["schemas"]["ElementType"];
type ElementRevisionOut = components["schemas"]["ElementRevisionOut"];
type InputMode = components["schemas"]["InputMode"];

// ─── Steered-revision badge ───────────────────────────────────────────────────

/**
 * Shown wherever a revised element appears — not only inside the panel that
 * produced it. A finding whose provenance is invisible is worse than one with
 * no provenance at all.
 *
 * The wording is the SME's. Ask 4.1 Q1 (2026-08-15) asked what the record
 * should call a finding that was proposed, corrected and re-proposed, against
 * our "revised after analyst steer (round N)": "I like 'Revised after analyst
 * review' Better." The round count moved off the label and onto the title,
 * where it is still readable but no longer the first thing an analyst sees.
 *
 * Ask 4.1 Q2 settled the other half: the investigator never sees this. It is
 * internal, and nothing here reaches src/letters/.
 */
export function SteeredBadge({ revision }: { revision: number }) {
  if (revision < 1) return null;
  return (
    <span
      className="inline-flex items-center rounded-full bg-warning/10 px-2 py-0.5 text-xs font-medium text-warning"
      title={`An analyst told the model what it got wrong and the check ran again (round ${revision}). The wording below is the model's, after that correction.`}
    >
      Revised after analyst review
    </span>
  );
}

// ─── Dictation ────────────────────────────────────────────────────────────────

function MicButton({
  submissionId,
  onTranscript,
  disabled,
}: {
  submissionId: string;
  onTranscript: (text: string) => void;
  disabled?: boolean;
}) {
  const capability = useDictationCapability();
  const transcribe = useTranscribe(submissionId);
  const [recording, setRecording] = useState(false);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);

  // Release the microphone if the component unmounts mid-recording.
  useEffect(() => {
    return () => {
      recorderRef.current?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);

  const available = capability.data?.dictation_available ?? false;
  const reason = capability.data?.reason ?? "Checking…";

  async function start() {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (e) => chunksRef.current.push(e.data);
      recorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        try {
          const result = await transcribe.mutateAsync(blob);
          if (result.text.trim()) onTranscript(result.text.trim());
          else toast.error("Nothing was picked up. Try again.");
        } catch (err) {
          toast.error(String(err));
        }
      };
      recorder.start();
      recorderRef.current = recorder;
      setRecording(true);
    } catch {
      // The most likely cause by far is a denied or unavailable microphone.
      toast.error(
        "Could not access the microphone. Check your system privacy settings.",
      );
    }
  }

  function stop() {
    recorderRef.current?.stop();
    recorderRef.current = null;
    setRecording(false);
  }

  if (!available) {
    return (
      <span className="text-xs text-muted-foreground" title={reason}>
        Dictation unavailable — {reason}
      </span>
    );
  }

  return (
    <Button
      type="button"
      variant={recording ? "destructive" : "outline"}
      size="sm"
      disabled={disabled || transcribe.isPending}
      onClick={recording ? stop : start}
    >
      {transcribe.isPending
        ? "Transcribing…"
        : recording
          ? "Stop recording"
          : "Dictate"}
    </Button>
  );
}

// ─── Capture control ──────────────────────────────────────────────────────────

interface FeedbackControlProps {
  submissionId: string;
  elementType: ElementType;
  elementId: string;
  elementLocator?: string;
  /** Rendered above the form, e.g. "Tell the model what it got wrong". */
  label?: string;
}

export function FeedbackControl({
  submissionId,
  elementType,
  elementId,
  elementLocator = "",
  label = "Give feedback",
}: FeedbackControlProps) {
  const [open, setOpen] = useState(false);
  const history = useElementHistory(submissionId, elementType, elementId, open);
  const record = useRecordFeedback(submissionId);

  const [codes, setCodes] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [requestRerun, setRequestRerun] = useState(false);
  // Tracks whether the current text came from dictation, and whether the
  // analyst then edited it. The signal stream reports dictation uptake and
  // correction rate from this without carrying a word of what was said.
  const [inputMode, setInputMode] = useState<InputMode>("typed");

  const rerunnable = history.data?.rerunnable ?? false;
  const cap = history.data?.max_steer_rounds ?? 0;
  const current = history.data?.current_revision ?? 0;
  const capReached = current >= cap;
  const canSteer = rerunnable && !capReached;

  function toggleCode(value: string) {
    setCodes((prev) =>
      prev.includes(value) ? prev.filter((c) => c !== value) : [...prev, value],
    );
  }

  function onTextChange(next: string) {
    setText(next);
    if (inputMode === "dictated") setInputMode("dictated_edited");
  }

  async function submit() {
    try {
      await record.mutateAsync({
        element_type: elementType,
        element_id: elementId,
        element_locator: elementLocator,
        reason_codes: codes,
        feedback_text: text.trim() || null,
        input_mode: inputMode,
        request_rerun: requestRerun && canSteer,
      });
      toast.success(
        requestRerun && canSteer ? "Re-ran with your correction." : "Feedback recorded.",
      );
      setCodes([]);
      setText("");
      setRequestRerun(false);
      setInputMode("typed");
      setOpen(false);
    } catch (err) {
      toast.error(String(err));
    }
  }

  const canSubmit = (codes.length > 0 || text.trim().length > 0) && !record.isPending;
  const steerNeedsText = requestRerun && !text.trim();

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground"
      >
        {label}
      </button>
    );
  }

  return (
    <div className="mt-3 space-y-3 rounded-md border border-border bg-muted/40 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium">{label}</span>
        <MicButton
          submissionId={submissionId}
          disabled={record.isPending}
          onTranscript={(t) => {
            setText((prev) => (prev ? `${prev} ${t}` : t));
            setInputMode("dictated");
          }}
        />
      </div>

      {/* Shown once, the first time the microphone is genuinely usable. */}
      <DictationIntro />

      <fieldset className="space-y-1">
        <legend className="text-xs font-medium text-muted-foreground">
          What was wrong? (optional)
        </legend>
        <div className="flex flex-wrap gap-3">
          {REASON_CODES.map((rc) => (
            <label
              key={rc.value}
              className="flex items-center gap-1.5 text-xs"
              htmlFor={`fb-${elementId}-${rc.value}`}
            >
              <input
                id={`fb-${elementId}-${rc.value}`}
                type="checkbox"
                checked={codes.includes(rc.value)}
                onChange={() => toggleCode(rc.value)}
              />
              {rc.label}
            </label>
          ))}
        </div>
      </fieldset>

      <div className="flex flex-col gap-1">
        <Label htmlFor={`fb-text-${elementId}`}>
          Tell the model what it got wrong
        </Label>
        <textarea
          id={`fb-text-${elementId}`}
          value={text}
          onChange={(e) => onTextChange(e.target.value)}
          placeholder="e.g. The DSMB charter is attached as an appendix — this is not a monitoring gap."
          className="min-h-[72px] rounded-md border border-border bg-background px-2 py-1.5 text-sm"
        />
      </div>

      {rerunnable && (
        <div className="space-y-1">
          <label className="flex items-center gap-2 text-sm" htmlFor={`fb-rerun-${elementId}`}>
            <input
              id={`fb-rerun-${elementId}`}
              type="checkbox"
              checked={requestRerun}
              disabled={capReached}
              onChange={(e) => setRequestRerun(e.target.checked)}
            />
            Re-run this check with my correction
          </label>
          {capReached ? (
            <p className="text-xs text-muted-foreground">
              Re-run limit reached ({current} of {cap}). If you still disagree,
              disposition the finding — that is a recorded analyst decision.
            </p>
          ) : (
            <p className="text-xs text-muted-foreground">
              {cap - current} re-run{cap - current === 1 ? "" : "s"} left. The
              model is instructed to keep its outcome if it still believes it.
            </p>
          )}
        </div>
      )}

      {steerNeedsText && (
        <p className="text-xs text-destructive">
          A re-run needs your explanation — reason codes alone do not tell the
          model what to reconsider.
        </p>
      )}

      <div className="flex gap-2">
        <Button size="sm" disabled={!canSubmit || steerNeedsText} onClick={submit}>
          {record.isPending
            ? requestRerun
              ? "Re-running…"
              : "Saving…"
            : requestRerun
              ? "Save and re-run"
              : "Save feedback"}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

// ─── Revision comparison ──────────────────────────────────────────────────────

const COMPARED_FIELDS: { key: string; label: string }[] = [
  { key: "outcome", label: "Outcome" },
  { key: "finding_text", label: "Finding" },
  { key: "evidence_excerpt", label: "Evidence" },
  { key: "reasoning", label: "Reasoning" },
  { key: "confidence", label: "Confidence" },
];

function fieldOf(revision: ElementRevisionOut, key: string): string {
  const value = (revision.payload as Record<string, unknown>)[key];
  return value === null || value === undefined || value === ""
    ? "—"
    : String(value);
}

/**
 * Side-by-side history of an element across steer rounds.
 *
 * Collapsed by default and never auto-opened: nothing derived from a steer may
 * appear before the analyst has read the current proposal on its own terms.
 */
export function RevisionCompare({
  submissionId,
  elementType,
  elementId,
}: {
  submissionId: string;
  elementType: ElementType;
  elementId: string;
}) {
  const [open, setOpen] = useState(false);
  const history = useElementHistory(submissionId, elementType, elementId, open);
  const revisions = history.data?.revisions ?? [];

  if (!open) {
    return (
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="text-xs text-muted-foreground underline underline-offset-2 hover:text-foreground"
      >
        Show revision history
      </button>
    );
  }

  return (
    <div className="mt-3 space-y-3 rounded-md border border-border bg-muted/20 p-4">
      <div className="flex items-center justify-between">
        <span className="text-sm font-medium">Revision history</span>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Hide
        </Button>
      </div>

      {history.isLoading && (
        <p className="text-sm text-muted-foreground">Loading history…</p>
      )}

      {!history.isLoading && revisions.length === 0 && (
        <p className="text-sm text-muted-foreground">
          This check has not been re-run. What you see above is the model's
          original proposal.
        </p>
      )}

      {revisions.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[520px] border-collapse text-sm">
            <thead>
              <tr>
                <th className="w-28 border-b border-border pb-2 text-left text-xs font-medium text-muted-foreground">
                  Field
                </th>
                {revisions.map((r) => (
                  <th
                    key={r.id}
                    className="border-b border-border pb-2 text-left text-xs font-medium"
                  >
                    {r.revision === 0 ? (
                      "Original"
                    ) : (
                      <span className="text-warning">
                        After analyst review · {r.revision}
                      </span>
                    )}
                    {r.is_current && (
                      <span className="ml-1 text-muted-foreground">(current)</span>
                    )}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {COMPARED_FIELDS.map((field) => (
                <tr key={field.key} className="align-top">
                  <td className="py-2 pr-3 text-xs text-muted-foreground">
                    {field.label}
                  </td>
                  {revisions.map((r, i) => {
                    const value = fieldOf(r, field.key);
                    const changed = i > 0 && value !== fieldOf(revisions[i - 1], field.key);
                    return (
                      <td
                        key={r.id}
                        className={cn(
                          "py-2 pr-3",
                          changed && "bg-warning/10 font-medium",
                        )}
                      >
                        {value}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
