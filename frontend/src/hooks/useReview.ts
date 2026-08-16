import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type ReviewState = components["schemas"]["ReviewState"];
type FindingOut = components["schemas"]["FindingOut"];
type FindingDispositionIn = components["schemas"]["FindingDispositionIn"];

const BASE = "/api/submissions";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/** Fetch Stage 4 review state for a submission. Polls at ~3 s while the panel
 *  is visible, stops polling once the review is complete or the stage has a
 *  completed_at timestamp. */
export function useReview(submissionId: string, enabled = true) {
  return useQuery({
    queryKey: ["submissions", submissionId, "review"],
    // Hidden panels (review stage not applicable, e.g. short-circuited or
    // pre-triage submissions) must not poll — the component renders null but
    // the hook still runs, so gating happens here.
    enabled,
    queryFn: async () =>
      jsonOrThrow<ReviewState>(
        await fetch(`${BASE}/${submissionId}/review`),
      ),
    refetchInterval: (query) => {
      const data = query.state.data as ReviewState | undefined;
      if (!data) return 3000;
      if (data.completion.complete) return false;
      if (data.stage_completed_at) return false;
      // Poll faster while a worker is live so the current-step readout tracks
      // the run instead of lagging a check or two behind it.
      if (data.running) return 1500;
      return 3000;
    },
  });
}

/** POST .../review/run — returns 202 {status: "queued"} */
export function useRunReview(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<{ status: string }>(
        await fetch(`${BASE}/${submissionId}/review/run`, {
          method: "POST",
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "review"],
      });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

/** POST .../review/findings/{finding_id}/disposition — records the analyst's
 *  HITL disposition on one finding. */
/**
 * Undo a disposition, returning the finding to pending.
 *
 * Dispositions used to be permanent — one click on Accept, Modify or Reject
 * and the finding could never be revisited, so a mis-click was unrecoverable.
 * Nothing is erased when you undo: the original decision stays in the audit
 * trail and the reversal is recorded beside it.
 */
export function useReopenFinding(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      findingId,
      reason,
    }: {
      findingId: string;
      reason?: string;
    }) =>
      jsonOrThrow<FindingOut>(
        await fetch(
          `${BASE}/${submissionId}/review/findings/${findingId}/reopen`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ reason: reason ?? null }),
          },
        ),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["review", submissionId] });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

export function useDisposeFinding(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      findingId,
      body,
    }: {
      findingId: string;
      body: FindingDispositionIn;
    }) =>
      jsonOrThrow<FindingOut>(
        await fetch(
          `${BASE}/${submissionId}/review/findings/${findingId}/disposition`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          },
        ),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "review"],
      });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
    onError: () => {
      // On 409 (already decided) or other errors, refresh review state so the
      // controls reflect whatever was actually persisted.
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "review"],
      });
    },
  });
}


// --- PI clarification letter -------------------------------------------------
//
// The other half of a clarification request. The text box on a finding gives
// the analyst somewhere to write the question; this gives them a way to ask
// it. Which one to use is the analyst's call — a quick question to a PI you
// already have on the phone wants the text box, a submission with several
// open questions wants one numbered document in the IRB's register.

type ClarificationLetterState =
  components["schemas"]["ClarificationLetterState"];
type ClarificationLetterOut = components["schemas"]["ClarificationLetterOut"];

/** Current draft/issued letter plus how many questions are open. */
export function useClarificationLetter(submissionId: string, enabled = true) {
  return useQuery({
    queryKey: ["submissions", submissionId, "clarification-letter"],
    enabled,
    queryFn: async () =>
      jsonOrThrow<ClarificationLetterState>(
        await fetch(`${BASE}/${submissionId}/review/clarification-letter`),
      ),
  });
}

export function useDraftClarificationLetter(submissionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<ClarificationLetterOut>(
        await fetch(`${BASE}/${submissionId}/review/clarification-letter`, {
          method: "POST",
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "clarification-letter"],
      }),
  });
}

export function useConfirmClarificationLetter(submissionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<ClarificationLetterOut>(
        await fetch(
          `${BASE}/${submissionId}/review/clarification-letter/confirm`,
          { method: "POST" },
        ),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "clarification-letter"],
      });
      // Issuing the letter is a step in the review's history.
      qc.invalidateQueries({ queryKey: ["submissions", submissionId, "review"] });
    },
  });
}
