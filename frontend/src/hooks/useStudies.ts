import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type StudySummary = components["schemas"]["StudySummary"];
type StudyDetail = components["schemas"]["StudyDetail"];
type StudyCreate = components["schemas"]["StudyCreate"];
type StudyCreated = components["schemas"]["StudyCreated"];
type StudyPatch = components["schemas"]["StudyPatch"];
type DocumentOut = components["schemas"]["DocumentOut"];

const API = "/api/studies";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/**
 * The studies list. `archived` switches to the archive instead.
 *
 * The two sets are disjoint on the server, so this is a different list rather
 * than a filter over one — which is why the query key includes the flag.
 */
export function useStudies(archived = false) {
  return useQuery({
    queryKey: ["studies", { archived }],
    queryFn: async () =>
      jsonOrThrow<StudySummary[]>(
        await fetch(`${API}?archived=${archived ? "true" : "false"}`),
      ),
    refetchInterval: 5000,
  });
}

/**
 * Archive or restore a study.
 *
 * Archiving hides a study from the list and nothing else. It is NOT closing:
 * closing a study anchors the 3-year retention clock and eventually purges
 * its documents, whereas this is reversible and touches no regulatory state.
 */
export function useArchiveStudy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, archived }: { id: string; archived: boolean }) =>
      jsonOrThrow<StudyDetail>(
        await fetch(`${API}/${id}/${archived ? "archive" : "unarchive"}`, {
          method: "POST",
        }),
      ),
    onSuccess: (_data, { id }) => {
      // Both lists change: the study leaves one and joins the other.
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", id] });
    },
  });
}

export function useStudy(id: string | undefined) {
  return useQuery({
    queryKey: ["studies", id],
    enabled: Boolean(id),
    queryFn: async () => jsonOrThrow<StudyDetail>(await fetch(`${API}/${id}`)),
    refetchInterval: 3000,
  });
}

export function useCreateStudy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: StudyCreate) =>
      jsonOrThrow<StudyCreated>(
        await fetch(API, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studies"] }),
  });
}

export function useAttachDocument(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ file, kind }: { file: File; kind: string }) => {
      const fd = new FormData();
      fd.append("file", file);
      fd.append("kind", kind);
      return jsonOrThrow<DocumentOut>(
        await fetch(`${API}/${id}/documents`, { method: "POST", body: fd }),
      );
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["studies", id] }),
  });
}

/** Take a document off the study — soft, and reversible by an admin.
 *
 *  Not a delete. The row and the bytes stay; what changes is what the product
 *  reads (submission text, required-docs, this list). An admin sees removed
 *  documents in Admin → Documents and can restore one. */
export function useRemoveDocument(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      documentId,
      reason,
    }: {
      documentId: string;
      reason?: string;
    }) =>
      jsonOrThrow<DocumentOut>(
        await fetch(`${API}/${id}/documents/${documentId}/remove`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reason: reason ?? null }),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", id] });
    },
  });
}

/** `PATCH /api/studies/{id}`. Title, PI and description are draft-only on
 *  the server (they are what the review was OF); `protocol_number` — the
 *  office's own label for the study — is editable at any open status. */
export function usePatchStudy(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: StudyPatch) =>
      jsonOrThrow<StudyDetail>(
        await fetch(`${API}/${id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", id] });
      // The queue shows the protocol number too.
      qc.invalidateQueries({ queryKey: ["queue"] });
    },
  });
}

export function useSubmitForReview(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<StudyDetail>(
        await fetch(`${API}/${id}/submit`, { method: "POST" }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["studies"] });
      qc.invalidateQueries({ queryKey: ["studies", id] });
    },
  });
}
