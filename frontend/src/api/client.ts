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
