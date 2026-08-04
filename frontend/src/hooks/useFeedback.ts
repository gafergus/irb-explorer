import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import type { components } from "@/api/types.gen";

type FeedbackIn = components["schemas"]["FeedbackIn"];
type FeedbackOut = components["schemas"]["FeedbackOut"];
type ElementHistory = components["schemas"]["ElementHistory"];
type ElementRevisionOut = components["schemas"]["ElementRevisionOut"];
type CapabilitiesOut = components["schemas"]["CapabilitiesOut"];
type TranscriptOut = components["schemas"]["TranscriptOut"];
type ElementType = components["schemas"]["ElementType"];

const BASE = "/api/submissions";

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

function historyKey(
  submissionId: string,
  elementType: string,
  elementId: string,
) {
  return ["submissions", submissionId, "element", elementType, elementId];
}

/**
 * Revisions + recorded feedback for one element.
 *
 * `rerunnable` and `max_steer_rounds` come from the server rather than being
 * inferred here, so a disabled control and a rejected request can never
 * disagree about why.
 */
export function useElementHistory(
  submissionId: string,
  elementType: ElementType,
  elementId: string,
  enabled = true,
) {
  return useQuery({
    queryKey: historyKey(submissionId, elementType, elementId),
    enabled,
    queryFn: async () =>
      jsonOrThrow<ElementHistory>(
        await fetch(
          `${BASE}/${submissionId}/elements/${elementType}/${elementId}/history`,
        ),
      ),
  });
}

/** Record feedback, optionally re-running the element with it as a steer. */
export function useRecordFeedback(submissionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: FeedbackIn) =>
      jsonOrThrow<FeedbackOut>(
        await fetch(`${BASE}/${submissionId}/feedback`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: (_data, body) => {
      qc.invalidateQueries({
        queryKey: historyKey(submissionId, body.element_type, body.element_id),
      });
      // A steer can change the check outcome and its finding, so the whole
      // review view is stale.
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "review"],
      });
    },
  });
}

/** Re-run an element using feedback that was already recorded. */
export function useRerun(
  submissionId: string,
  elementType: ElementType,
  elementId: string,
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (feedbackId: string) =>
      jsonOrThrow<ElementRevisionOut>(
        await fetch(
          `${BASE}/${submissionId}/feedback/${feedbackId}/rerun`,
          { method: "POST" },
        ),
      ),
    onSuccess: () => {
      qc.invalidateQueries({
        queryKey: historyKey(submissionId, elementType, elementId),
      });
      qc.invalidateQueries({
        queryKey: ["submissions", submissionId, "review"],
      });
    },
  });
}

/**
 * Whether dictation can actually run right now.
 *
 * Cached indefinitely: it changes only when an admin installs the pack or
 * flips the setting, both of which are full page-level events.
 */
export function useDictationCapability() {
  return useQuery({
    queryKey: ["feedback", "capabilities"],
    staleTime: Infinity,
    queryFn: async () =>
      jsonOrThrow<CapabilitiesOut>(await fetch("/api/feedback/capabilities")),
  });
}

/** Transcribe a recording. The audio is discarded server-side immediately. */
export function useTranscribe(submissionId: string) {
  return useMutation({
    mutationFn: async (blob: Blob) => {
      const form = new FormData();
      form.append("audio", blob, "dictation.webm");
      return jsonOrThrow<TranscriptOut>(
        await fetch(`${BASE}/${submissionId}/feedback/transcribe`, {
          method: "POST",
          body: form,
        }),
      );
    },
  });
}
