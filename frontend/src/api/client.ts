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

export type BrandKit = {
  primary: string; secondary: string; accent: string;
  surface: string; surface_alt: string; text: string; text_muted: string;
  heading_font: { family: string; source: "google" | "system" | "asset"; weight: number; asset_id: number | null };
  body_font:    { family: string; source: "google" | "system" | "asset"; weight: number; asset_id: number | null };
  radius_px: 4 | 6 | 10;
  logo_asset_id: number | null;
  favicon_asset_id: number | null;
  light_dark_intent: "light" | "dark" | "auto";
};

export type BrandResponse = {
  kit: BrandKit;
  css_variables: string;
  version_id: number;
  source_url: string;
  logo_url: string | null;       // resolved /api/brand/assets/{sha256} or null
  favicon_url: string | null;
};

export async function fetchBrandActive(): Promise<BrandResponse | null> {
  const r = await fetch("/api/brand/active");
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`brand fetch failed: ${r.status}`);
  return r.json();
}

export type ExtractStatus = {
  version_id: number;
  status: "ready" | "confirmed";
  raw_kit: any;
  applied_kit: BrandKit;
  contrast_report: { all_pass: boolean; tokens: Array<{
    token: string; fg: string; bg: string; ratio: number; threshold: number;
    passes_aa: boolean; suggested?: string;
  }> };
};

export async function postBrandExtract(url: string, guidelines_url?: string): Promise<{ version_id: number }> {
  const r = await fetch("/api/admin/brand/extract", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, guidelines_url: guidelines_url || null }),
  });
  if (!r.ok) throw new Error(`extract failed: ${r.status}`);
  return r.json();
}

export async function getBrandExtractStatus(version_id: number): Promise<ExtractStatus> {
  const r = await fetch(`/api/admin/brand/extract/${version_id}`);
  if (!r.ok) throw new Error(`status failed: ${r.status}`);
  return r.json();
}

export async function postBrandConfirm(version_id: number, applied_kit: BrandKit, per_token_decisions: any[] = []): Promise<{ active_version_id: number }> {
  const r = await fetch(`/api/admin/brand/version/${version_id}/confirm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ applied_kit, per_token_decisions }),
  });
  if (!r.ok) throw new Error(`confirm failed: ${r.status}`);
  return r.json();
}
