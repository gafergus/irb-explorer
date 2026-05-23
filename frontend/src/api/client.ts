import type { components } from "./types.gen";

export type SubmissionSummary = components["schemas"]["SubmissionSummary"];
export type SubmissionDetail = components["schemas"]["SubmissionDetail"];
export type SubmissionCreated = components["schemas"]["SubmissionCreated"];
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
  listSubmissions(): Promise<SubmissionSummary[]> {
    return request("/api/submissions");
  },
  getSubmission(id: string): Promise<SubmissionDetail> {
    return request(`/api/submissions/${id}`);
  },
  async createSubmission(file: File, kind = "protocol"): Promise<SubmissionCreated> {
    const body = new FormData();
    body.append("file", file);
    body.append("kind", kind);
    const res = await fetch(`${BASE}/api/submissions`, { method: "POST", body });
    if (!res.ok) {
      let detail: string;
      try {
        detail = (await res.json())?.detail ?? `${res.status} ${res.statusText}`;
      } catch {
        detail = `${res.status} ${res.statusText}`;
      }
      throw new Error(detail);
    }
    return res.json();
  },
};
