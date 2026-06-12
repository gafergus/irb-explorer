import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type TriageState = components["schemas"]["TriageState"];
type TriageClassificationOut = components["schemas"]["TriageClassificationOut"];
type TriageDecisionIn = components["schemas"]["TriageDecisionIn"];

const BASE = "/api/submissions";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/** Fetch Stage 3 state for a submission. Polls at ~3 s while the panel is
 *  visible, stops polling once triage is confirmed or the stage has a
 *  completed_at timestamp. */
export function useTriage(submissionId: string, enabled = true) {
  return useQuery({
    queryKey: ["submissions", submissionId, "triage"],
    // Hidden panels (triage stage not applicable, e.g. short-circuited
    // submissions) must not poll — the component renders null but the
    // hook still runs, so gating happens here.
    enabled,
    queryFn: async () =>
      jsonOrThrow<TriageState>(
        await fetch(`${BASE}/${submissionId}/triage`),
      ),
    refetchInterval: (query) => {
      const data = query.state.data as TriageState | undefined;
      if (!data) return 3000;
      if (data.confirmed) return false;
      if (data.stage_completed_at) return false;
      return 3000;
    },
  });
}

/** POST .../triage/run — returns 202 {status: "queued"} */
export function useRunTriage(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<{ status: string }>(
        await fetch(`${BASE}/${submissionId}/triage/run`, {
          method: "POST",
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "triage"],
      });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

/** POST .../triage/decision — records the analyst's HITL decision */
export function useDecideTriage(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: TriageDecisionIn) =>
      jsonOrThrow<TriageClassificationOut>(
        await fetch(`${BASE}/${submissionId}/triage/decision`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "triage"],
      });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
    onError: () => {
      // On 409 (already confirmed) or other errors, refresh triage state so
      // the controls reflect whatever was actually persisted.
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "triage"],
      });
    },
  });
}
