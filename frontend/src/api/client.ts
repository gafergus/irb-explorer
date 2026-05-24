import type { components } from "./types.gen";

export type SubmissionDetail = components["schemas"]["SubmissionDetail"];
export type DocumentOut = components["schemas"]["DocumentOut"];
export type StageOut = components["schemas"]["StageOut"];

const BASE = ""; // Vite proxies /api in dev; same-origin in prod

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail: string;
    try {
      detail = (await res.json())?.detail ?? `${res.status} ${res.statusText}`;
    } catch {
      detail = `${res.status} ${res.statusText}`;
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getSubmission(id: string): Promise<SubmissionDetail> {
    return request(`/api/submissions/${id}`);
  },
};
