import type { components } from "./types.gen";

export type DocumentOut = components["schemas"]["DocumentOut"];

/**
 * Read a human-readable message out of a FastAPI error body.
 *
 * `detail` has two shapes and both must be handled. Routes that raise
 * `HTTPException` give a plain string ("The headless browser could not be
 * started."). Pydantic REQUEST-VALIDATION failures give a list of error
 * objects instead — and those 422s never reach the route body, so a
 * string-only reader silently discarded the one message that said what was
 * actually wrong (e.g. typing `nyspi.org` without a scheme).
 */
export function readErrorDetail(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;
  const messages = detail
    .map((e) => {
      if (!e || typeof e !== "object") return null;
      const { msg, loc } = e as { msg?: unknown; loc?: unknown };
      if (typeof msg !== "string") return null;
      // loc is like ["body", "url"] — name the offending field when we can.
      const field = Array.isArray(loc) ? loc.filter((p) => p !== "body").join(".") : "";
      return field ? `${field}: ${msg}` : msg;
    })
    .filter((m): m is string => Boolean(m));
  return messages.length ? messages.join("; ") : null;
}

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

/**
 * What the extraction pipeline recorded about itself, on the version.
 *
 * `ok` is written explicitly on success, so a version from before the record
 * existed (no `extraction` key at all) is distinguishable from a good one.
 * Anything else means the kit below it was built from fallbacks — the vision
 * call failed and the pipeline used the scraped theme colour and palette
 * (`fallback_scraped`), or those did not validate either and it used a plain
 * black/Inter default (`fallback_default`). The wizard must say so; a
 * fallback presented as a result is the bug this record exists to fix.
 */
export type ExtractionRecord =
  | { status: "ok" }
  | {
      status: "fallback_scraped" | "fallback_default";
      stage: string;
      error: string;
      error_type: string;
    };

export type ExtractStatus = {
  version_id: number;
  status: "ready" | "confirmed";
  raw_kit: {
    primary_candidates?: string[];
    secondary_candidates?: string[];
    accent_candidates?: string[];
    extraction?: ExtractionRecord;
    [key: string]: unknown;
  };
  applied_kit: BrandKit;
  contrast_report: { all_pass: boolean; tokens: Array<{
    token: string; fg: string; bg: string; ratio: number; threshold: number;
    passes_aa: boolean; suggested?: string; suggested_field?: keyof BrandKit;
  }> };
};

export async function postBrandExtract(url: string, guidelines_url?: string): Promise<{ version_id: number }> {
  const r = await fetch("/api/admin/brand/extract", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url, guidelines_url: guidelines_url || null }),
  });
  if (!r.ok) {
    const detail = await r.json().then(readErrorDetail).catch(() => null);
    throw new Error(detail ?? `Extraction failed (${r.status}).`);
  }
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

export type BrandVersion = {
  id: number;
  source_url: string;
  extracted_at: string;
  confirmed_at: string | null;
};

export async function getBrandVersions(): Promise<BrandVersion[]> {
  const r = await fetch("/api/admin/brand/versions");
  if (!r.ok) throw new Error(`versions failed: ${r.status}`);
  return r.json();
}

export async function postBrandRollback(version_id: number): Promise<{ active_version_id: number }> {
  const r = await fetch(`/api/admin/brand/rollback/${version_id}`, { method: "POST" });
  if (!r.ok) throw new Error(`rollback failed: ${r.status}`);
  return r.json();
}

export async function postBrandDeactivate(): Promise<{ active_version_id: number | null }> {
  const r = await fetch("/api/admin/brand/deactivate", { method: "POST" });
  if (!r.ok) throw new Error(`deactivate failed: ${r.status}`);
  return r.json();
}
