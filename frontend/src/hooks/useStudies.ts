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
type DocumentOut = components["schemas"]["DocumentOut"];

const API = "/api/studies";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export function useStudies() {
  return useQuery({
    queryKey: ["studies"],
    queryFn: async () => jsonOrThrow<StudySummary[]>(await fetch(API)),
    refetchInterval: 5000,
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

export function usePatchStudy(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (
      body: Partial<Pick<StudyCreate, "title" | "pi_name" | "description">>,
    ) =>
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
    },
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
