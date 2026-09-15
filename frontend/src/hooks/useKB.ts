import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type KBDocumentOut = components["schemas"]["KBDocumentOut"];
type KBDocumentDetail = components["schemas"]["KBDocumentDetail"];
type KBCapabilityOut = components["schemas"]["KBCapabilityOut"];
type KBSearchOut = components["schemas"]["KBSearchOut"];
type CallContextOut = components["schemas"]["CallContextOut"];

const BASE = "/api/admin/kb";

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

export function useKBDocuments(includeInactive = false) {
  return useQuery({
    queryKey: ["kb", "documents", includeInactive],
    queryFn: async () =>
      jsonOrThrow<KBDocumentOut[]>(
        await fetch(`${BASE}/documents?include_inactive=${includeInactive}`),
      ),
    // Ingest runs in the background; poll while anything is still working.
    refetchInterval: (query) => {
      const docs = query.state.data as KBDocumentOut[] | undefined;
      if (!docs) return 4000;
      const working = docs.some(
        (d) =>
          d.parse_status === "pending" ||
          d.parse_status === "parsing" ||
          d.deid_status === "pending" ||
          d.deid_status === "running" ||
          d.conflict_check_status === "running",
      );
      return working ? 3000 : false;
    },
  });
}

export function useKBDocument(documentId: string | null) {
  return useQuery({
    queryKey: ["kb", "document", documentId],
    enabled: !!documentId,
    queryFn: async () =>
      jsonOrThrow<KBDocumentDetail>(
        await fetch(`${BASE}/documents/${documentId}`),
      ),
  });
}

/** Whether retrieval can return anything, and how much is indexed. */
export function useKBCapability() {
  return useQuery({
    queryKey: ["kb", "capability"],
    queryFn: async () =>
      jsonOrThrow<KBCapabilityOut>(await fetch(`${BASE}/capability`)),
  });
}

/**
 * Restore a previously exported ingest bundle.
 *
 * The expensive half of ingest — one de-identification call per section, ~600
 * for a full policy manual — is skipped entirely: the bundle already carries
 * the de-identified chunks and their vectors.
 */
export function useImportKBBundle() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return jsonOrThrow<{
        id: string;
        title: string;
        chunk_count: number;
        embedded_count: number;
      }>(await fetch(`${BASE}/documents/import`, { method: "POST", body: form }));
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["kb"] }),
  });
}

export function useUploadKBDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: {
      file: File;
      title: string;
      kind: string;
      effectiveDate?: string;
    }) => {
      const form = new FormData();
      form.append("file", input.file);
      form.append("title", input.title);
      form.append("kind", input.kind);
      if (input.effectiveDate) form.append("effective_date", input.effectiveDate);
      return jsonOrThrow<KBDocumentOut>(
        await fetch(`${BASE}/documents`, { method: "POST", body: form }),
      );
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["kb"] });
    },
  });
}

export function useDeleteKBDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (documentId: string) => {
      const res = await fetch(`${BASE}/documents/${documentId}`, {
        method: "DELETE",
      });
      if (!res.ok) throw new Error(await res.text());
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["kb"] }),
  });
}

/**
 * Run the regulation-conflict check on one document, now. The way back from
 * every state the automatic check can stop in — install the pack after an
 * `unavailable`, raise the cap after a `capped`, retry a `failed`.
 */
export function useCheckKBConflicts() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (documentId: string) => {
      const res = await fetch(`${BASE}/documents/${documentId}/check-conflicts`, {
        method: "POST",
      });
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["kb"] }),
  });
}

export function useReindexKB() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const res = await fetch(`${BASE}/reindex`, { method: "POST" });
      if (!res.ok) throw new Error(await res.text());
      return res.json();
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["kb"] }),
  });
}

/**
 * Preview retrieval — exactly what a check would be given for this query.
 *
 * Not a general search box: it exists so an admin can look at the block before
 * trusting it. `enabled` is caller-controlled so it only runs on submit.
 */
export function useKBSearch(query: string, enabled: boolean) {
  return useQuery({
    queryKey: ["kb", "search", query],
    enabled: enabled && query.trim().length > 0,
    queryFn: async () =>
      jsonOrThrow<KBSearchOut>(
        await fetch(`${BASE}/search?q=${encodeURIComponent(query)}`),
      ),
  });
}

/** Everything one LLM call was given besides the submission. */
export function useCallContext(llmCallId: string | null) {
  return useQuery({
    queryKey: ["llm-call", llmCallId, "context"],
    enabled: !!llmCallId,
    queryFn: async () =>
      jsonOrThrow<CallContextOut>(
        await fetch(`/api/admin/llm-calls/${llmCallId}/context`),
      ),
  });
}

// --- regulation conflicts (SME round two, item 2, 2026-09-14) ---------------

type KBConflictOut = components["schemas"]["KBConflictOut"];

/**
 * Where one document's policy contradicts the regulation, as the ingest-time
 * check proposed it. Open first, then confirmed, then dismissed.
 */
export function useKBConflicts(documentId: string | null) {
  return useQuery({
    queryKey: ["kb", "conflicts", documentId],
    enabled: !!documentId,
    queryFn: async () =>
      jsonOrThrow<KBConflictOut[]>(
        await fetch(`${BASE}/documents/${documentId}/conflicts`),
      ),
  });
}

/** Yes, this is a conflict: keep calling it out wherever the passage is retrieved. */
export function useConfirmKBConflict() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: { documentId: string; conflictId: string }) =>
      jsonOrThrow<KBConflictOut>(
        await fetch(
          `${BASE}/documents/${input.documentId}/conflicts/${input.conflictId}/confirm`,
          { method: "POST" },
        ),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["kb"] }),
  });
}

/** Not a conflict — and why. The notice stops rendering; the row stays. */
export function useDismissKBConflict() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (input: {
      documentId: string;
      conflictId: string;
      reason: string;
    }) =>
      jsonOrThrow<KBConflictOut>(
        await fetch(
          `${BASE}/documents/${input.documentId}/conflicts/${input.conflictId}/dismiss`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ reason: input.reason }),
          },
        ),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["kb"] }),
  });
}
