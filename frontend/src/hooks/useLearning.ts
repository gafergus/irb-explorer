import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type CandidateOut = components["schemas"]["CandidateOut"];
type CandidateIn = components["schemas"]["CandidateIn"];
type ExampleSetOut = components["schemas"]["ExampleSetOut"];
type PreviewOut = components["schemas"]["PreviewOut"];
type CandidateEffectOut = components["schemas"]["CandidateEffectOut"];
type PublishableOut = components["schemas"]["PublishableOut"];
type LearningStatusOut = components["schemas"]["LearningStatusOut"];

const BASE = "/api/admin/learning";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    let detail = text;
    try {
      detail = JSON.parse(text).detail ?? text;
    } catch {
      /* keep the raw body */
    }
    throw new Error(detail || res.statusText);
  }
  return res.json() as Promise<T>;
}

/** Whether the loop is on, and if not, where the switch is. */
export function useLearningStatus() {
  return useQuery({
    queryKey: ["learning", "status"],
    queryFn: async () =>
      jsonOrThrow<LearningStatusOut>(await fetch(`${BASE}/status`)),
  });
}

/**
 * What approving this candidate does: the example it becomes and the whole
 * examples slot the check would be given, rendered by the same functions the
 * runner uses. This is the SME's "how it will be integrated".
 */
export function useCandidateEffect(candidateId: string | null) {
  return useQuery({
    queryKey: ["learning", "effect", candidateId],
    enabled: !!candidateId,
    queryFn: async () =>
      jsonOrThrow<CandidateEffectOut>(
        await fetch(`${BASE}/candidates/${candidateId}/effect`),
      ),
  });
}

/** Per check: approvals that are not live yet. */
export function usePublishable() {
  return useQuery({
    queryKey: ["learning", "publishable"],
    queryFn: async () =>
      jsonOrThrow<PublishableOut[]>(await fetch(`${BASE}/publishable`)),
  });
}

/** Make every approved, unpublished candidate for a check live. */
export function usePublishApproved() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (checkId: string) =>
      jsonOrThrow<ExampleSetOut>(
        await fetch(`${BASE}/sets/${checkId}/publish-approved`, {
          method: "POST",
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learning"] }),
  });
}

export function useCandidates(status?: string) {
  return useQuery({
    queryKey: ["learning", "candidates", status ?? "all"],
    queryFn: async () =>
      jsonOrThrow<CandidateOut[]>(
        await fetch(
          `${BASE}/candidates${status ? `?status=${status}` : ""}`,
        ),
      ),
  });
}

export function useProposeCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: CandidateIn) =>
      jsonOrThrow<CandidateOut>(
        await fetch(`${BASE}/candidates`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learning"] }),
  });
}

/**
 * Approve a candidate.
 *
 * A 422 here is the PHI gate refusing the text, not a bug — the message names
 * what to do. The caller surfaces it verbatim.
 */
export function useApproveCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (candidateId: string) =>
      jsonOrThrow<CandidateOut>(
        await fetch(`${BASE}/candidates/${candidateId}/approve`, {
          method: "POST",
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learning"] }),
  });
}

export function useRejectCandidate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: { candidateId: string; reasonCode: string }) =>
      jsonOrThrow<CandidateOut>(
        await fetch(`${BASE}/candidates/${input.candidateId}/reject`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reason_code: input.reasonCode }),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learning"] }),
  });
}

export function useExampleSets(checkId?: string) {
  return useQuery({
    queryKey: ["learning", "sets", checkId ?? "all"],
    queryFn: async () =>
      jsonOrThrow<ExampleSetOut[]>(
        await fetch(`${BASE}/sets${checkId ? `?check_id=${checkId}` : ""}`),
      ),
  });
}

export function usePublishSet() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: { checkId: string; candidateIds: string[] }) =>
      jsonOrThrow<ExampleSetOut>(
        await fetch(`${BASE}/sets`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            check_id: input.checkId,
            candidate_ids: input.candidateIds,
          }),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["learning"] }),
  });
}

/** The exact text a check is currently given. */
export function useSetPreview(checkId: string | null) {
  return useQuery({
    queryKey: ["learning", "preview", checkId],
    enabled: !!checkId,
    queryFn: async () =>
      jsonOrThrow<PreviewOut>(await fetch(`${BASE}/sets/${checkId}/preview`)),
  });
}
