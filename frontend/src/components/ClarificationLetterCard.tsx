/** Ask the PI, don't just record that you want to.
 *
 *  Marking a finding "needs PI clarification" gives the analyst somewhere to
 *  write the question. This is how it gets asked: one numbered letter carrying
 *  every open question on the submission, drafted then confirmed.
 *
 *  Which route to use is the analyst's call, and the two suit different
 *  situations. A quick question to a PI you already have on the phone wants
 *  the text box on the finding — read it out, done. A submission with several
 *  open questions wants a letter the PI can answer item by item and that the
 *  record shows was issued. Both read the same text, so neither is a second
 *  place to write the question down.
 */
import { useState } from "react";
import { toast } from "sonner";

import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { CopyButton } from "@/components/CopyButton";
import { plainText } from "@/lib/clipboardText";
import {
  useClarificationLetter,
  useConfirmClarificationLetter,
  useDraftClarificationLetter,
} from "@/hooks/useReview";

interface Props {
  submissionId: string;
}

export function ClarificationLetterCard({ submissionId }: Props) {
  const q = useClarificationLetter(submissionId);
  const draft = useDraftClarificationLetter(submissionId);
  const confirm = useConfirmClarificationLetter(submissionId);
  const [showText, setShowText] = useState(false);

  const state = q.data;
  const open = state?.open_question_count ?? 0;
  const letter = state?.letter ?? null;
  const isDraft = letter !== null && letter.confirmed_at === null;
  const issued = letter !== null && letter.confirmed_at !== null;

  // Nothing marked for clarification and nothing ever sent — there is no
  // letter to talk about, and an empty card would just be furniture.
  if (open === 0 && !letter) return null;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Clarification letter</CardTitle>
        <CardDescription>
          {open > 0
            ? `${open} question${open === 1 ? "" : "s"} awaiting a PI answer. ` +
              "Draft a letter to ask them together, or use the question box on " +
              "each finding if you would rather ask your own way."
            : "No questions are currently open."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {issued && (
          <p className="rounded-md bg-success/10 px-3 py-2 text-xs text-success">
            Issued{" "}
            {new Date(letter.confirmed_at as string).toLocaleString()} —{" "}
            {letter.finding_ids.length} question
            {letter.finding_ids.length === 1 ? "" : "s"}.
          </p>
        )}

        {isDraft && (
          <p className="rounded-md bg-warning/10 px-3 py-2 text-xs text-warning">
            Draft — not sent. Read it below, then confirm to issue it.
          </p>
        )}

        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            disabled={open === 0 || draft.isPending}
            title={
              open === 0
                ? "Mark a finding as needing PI clarification first"
                : "Draft a letter from the open questions"
            }
            onClick={() =>
              draft.mutate(undefined, {
                onSuccess: () => {
                  setShowText(true);
                  toast.success("Drafted — read it, then confirm to issue.");
                },
                onError: (err) =>
                  toast.error(
                    err instanceof Error ? err.message : "Draft failed",
                  ),
              })
            }
          >
            {draft.isPending
              ? "Drafting…"
              : letter
                ? "Re-draft from current questions"
                : "Draft clarification letter"}
          </Button>

          {isDraft && (
            <Button
              size="sm"
              variant="default"
              disabled={confirm.isPending}
              title="Issue this letter to the PI"
              onClick={() =>
                confirm.mutate(undefined, {
                  onSuccess: () => toast.success("Letter issued."),
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Confirm failed",
                    ),
                })
              }
            >
              {confirm.isPending ? "Issuing…" : "Confirm and issue"}
            </Button>
          )}

          {letter && (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setShowText((v) => !v)}
            >
              {showText ? "Hide letter" : "Read letter"}
            </Button>
          )}

          {letter && (
            <CopyButton
              title="Copy letter"
              label="Copy letter"
              text={() => plainText(letter.rendered_markdown)}
            />
          )}
        </div>

        {letter && showText && (
          <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-3 text-xs leading-relaxed">
            {letter.rendered_markdown}
          </pre>
        )}
      </CardContent>
    </Card>
  );
}
