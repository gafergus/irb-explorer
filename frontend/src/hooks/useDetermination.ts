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
