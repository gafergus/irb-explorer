import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type DeterminationState = components["schemas"]["DeterminationState"];
type DecisionIn = components["schemas"]["DecisionIn"];
type StipulationsIn = components["schemas"]["StipulationsIn"];
type RevisionIn = components["schemas"]["RevisionIn"];
type FinalizeIn = components["schemas"]["FinalizeIn"];

const BASE = "/api/submissions";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/** Stage 5 determination state. Polls while the stage is applicable and either
 *  no outcome is decided yet or a letter draft is not yet confirmed. */
export function useDetermination(submissionId: string, enabled = true) {
  return useQuery({
    queryKey: ["submissions", submissionId, "determination"],
    enabled,
    queryFn: async () =>
      jsonOrThrow<DeterminationState>(
        await fetch(`${BASE}/${submissionId}/determination`),
      ),
    refetchInterval: (query) => {
      const d = query.state.data as DeterminationState | undefined;
      if (!d) return 3000;
      if (d.stage_applicability !== "applicable") return false;
      return 3000;
    },
  });
}

function mutationHook<TBody>(path: (id: string) => string) {
  return (submissionId: string, studyId: string) => {
    const qc = useQueryClient();
    return useMutation({
      mutationFn: async (body?: TBody) =>
        jsonOrThrow<DeterminationState>(
          await fetch(path(submissionId), {
            method: "POST",
            headers: body ? { "Content-Type": "application/json" } : {},
            body: body ? JSON.stringify(body) : undefined,
          }),
        ),
      onSuccess: () => {
        qc.invalidateQueries({
          queryKey: ["submissions", submissionId, "determination"],
        });
        qc.invalidateQueries({ queryKey: ["studies", studyId] });
      },
    });
  };
}

export const useRunDetermination = mutationHook<void>(
  (id) => `${BASE}/${id}/determination/run`,
);
export const useDecideDetermination = mutationHook<DecisionIn>(
  (id) => `${BASE}/${id}/determination/decision`,
);
export const useSetStipulations = mutationHook<StipulationsIn>(
  (id) => `${BASE}/${id}/determination/stipulations`,
);
export const useDraftLetter = mutationHook<void>(
  (id) => `${BASE}/${id}/determination/letter`,
);
export const useConfirmLetter = mutationHook<void>(
  (id) => `${BASE}/${id}/determination/letter/confirm`,
);
export const useSubmitRevision = mutationHook<RevisionIn>(
  (id) => `${BASE}/${id}/determination/revision`,
);
export const useFinalize = mutationHook<FinalizeIn>(
  (id) => `${BASE}/${id}/determination/finalize`,
);

/** After the letter is issued: the PI's response, as their own documents.
 *
 *  Multipart, not JSON — the response is PI-authored and goes through parse
 *  and de-identification like any other upload before the model reads it.
 *  `kinds` is parallel to `files` (a revised consent form is a "consent"). */
export function useRecordPiResponse(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (args: { files: File[]; kinds: string[]; summary: string }) => {
      const fd = new FormData();
      args.files.forEach((f) => fd.append("files", f));
      args.kinds.forEach((k) => fd.append("kinds", k));
      fd.append("summary", args.summary);
      return jsonOrThrow<DeterminationState>(
        await fetch(`${BASE}/${submissionId}/determination/revision/pi-response`, {
          method: "POST",
          body: fd,
        }),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["submissions", submissionId, "determination"] });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

/** Have the model re-review one revision: re-runs only the checks behind the
 *  open stipulations and proposes adequacy per stipulation. 202 + queued;
 *  the determination query polls the result in. */
export function useReviewRevision(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (revisionId: string) =>
      jsonOrThrow<{ status: string }>(
        await fetch(`${BASE}/${submissionId}/revisions/${revisionId}/review`, {
          method: "POST",
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["submissions", submissionId, "determination"] });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

/** Close the study — the other door after the letter. Starts the retention
 *  clock; there is no reopen. */
export function useCloseStudy(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<{ id: string; status: string; closed_at: string | null }>(
        await fetch(`/api/studies/${studyId}/close`, { method: "POST" }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["submissions", submissionId, "determination"] });
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

/** Mark one stipulation adequate/inadequate (path has the stipulation id). */
export function useJudgeStipulation(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (args: { stipulationId: string; adequacy: "adequate" | "inadequate" }) =>
      jsonOrThrow<DeterminationState>(
        await fetch(
          `${BASE}/${submissionId}/determination/stipulations/${args.stipulationId}/adequacy`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ adequacy: args.adequacy }),
          },
        ),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["submissions", submissionId, "determination"] });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}
