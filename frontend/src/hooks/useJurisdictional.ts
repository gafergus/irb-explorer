import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type JurisdictionalState = components["schemas"]["JurisdictionalState"];
type JurisdictionalCheckOut = components["schemas"]["JurisdictionalCheckOut"];
type GateDecisionIn = components["schemas"]["GateDecisionIn"];

const BASE = "/api/submissions";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/** Fetch Stage 2 state for a submission. Polls at ~3 s while panel is visible,
 *  stops polling once the stage reaches a terminal state. */
export function useJurisdictional(submissionId: string) {
  return useQuery({
    queryKey: ["submissions", submissionId, "jurisdictional"],
    queryFn: async () =>
      jsonOrThrow<JurisdictionalState>(
        await fetch(`${BASE}/${submissionId}/jurisdictional`),
      ),
    refetchInterval: (query) => {
      const data = query.state.data as JurisdictionalState | undefined;
      if (!data) return 3000;
      if (data.stage_completed_at) return false;
      if (data.short_circuited) return false;
      const allTerminal = data.checks.length > 0 && data.checks.every(
        (c) => c.analyst_decision !== null && c.analyst_decision !== "needs_review",
      );
      if (allTerminal) return false;
      // Poll faster while a worker is live so the current-gate readout tracks
      // the run instead of lagging a gate behind it.
      if (data.running) return 1500;
      return 3000;
    },
  });
}

/** POST .../jurisdictional/run — returns 202 {status: "queued"} */
export function useRunGates(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<{ status: string }>(
        await fetch(`${BASE}/${submissionId}/jurisdictional/run`, {
          method: "POST",
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "jurisdictional"],
      });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
  });
}

/** POST .../jurisdictional/{gate}/decision */
export function useDecideGate(submissionId: string, studyId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      gate,
      body,
    }: {
      gate: "is_research" | "human_subjects" | "institution_engaged";
      body: GateDecisionIn;
    }) =>
      jsonOrThrow<JurisdictionalCheckOut>(
        await fetch(
          `${BASE}/${submissionId}/jurisdictional/${gate}/decision`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          },
        ),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "jurisdictional"],
      });
      qc.invalidateQueries({ queryKey: ["studies", studyId] });
    },
    onError: () => {
      // On 409 (concurrent decision) or other errors, refresh the state so
      // the controls reflect whatever was actually persisted.
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "jurisdictional"],
      });
    },
  });
}
