import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";

export function useSubmissions() {
  return useQuery({
    queryKey: ["submissions"],
    queryFn: () => api.listSubmissions(),
    refetchInterval: 5_000,
  });
}

export function useSubmission(id: string | undefined) {
  return useQuery({
    queryKey: ["submission", id],
    queryFn: () => api.getSubmission(id!),
    enabled: !!id,
    // Poll while parsing or de-identifying.
    refetchInterval: (query) => {
      const data = query.state.data;
      if (!data) return 2_000;
      const docs = data.documents ?? [];
      const inFlight = docs.some(
        (d) =>
          d.parse_status !== "done" &&
          d.parse_status !== "failed" &&
          d.parse_status !== "needs_human_review",
      ) ||
      docs.some(
        (d) =>
          d.deid_status !== "done" &&
          d.deid_status !== "failed" &&
          d.deid_status !== "needs_human_review",
      );
      return inFlight ? 2_000 : false;
    },
  });
}

export function useCreateSubmission() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, kind }: { file: File; kind?: string }) =>
      api.createSubmission(file, kind),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["submissions"] }),
  });
}
