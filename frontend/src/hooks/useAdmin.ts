import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type { components } from "@/api/types.gen";
import type {
  AdminUser,
  AuthSettings,
  ChainReport,
  ConsentRequest,
  ConsentState,
  CurrentUser,
  EnvironmentFlags,
  EnvironmentState,
  EventsPage,
  ExportCapability,
  Facets,
  LLMSettings,
  MlPackState,
  Module,
  ModuleRole,
  ModuleRoleResponse,
  ProviderInfo,
  RetentionSettings,
  StorageSettings,
  Summary,
  SystemAdminRow,
  TelemetrySettings,
  VendorGrant,
  VendorGrantRequest,
} from "@/api/admin";
import { isSystemAdmin } from "@/api/admin";
import { readErrorDetail } from "@/api/client";

const ADMIN = "/api/admin";
const AUTH = "/api/auth";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

/** Like `jsonOrThrow`, but reads a FastAPI error body's `detail` out first.
 *
 * The module-role grant/revoke endpoints refuse with 409 in a sentence meant
 * for a human ("irb_review would be left with no administrator.") — that is
 * the point of `LastAdminError`, an institution's one warning that it is
 * about to lock itself out of its own install. `jsonOrThrow` above throws
 * the raw response body, which for a JSON error is the literal string
 * `{"detail":"..."}` — exactly what a screen must NOT show in place of the
 * sentence. `readErrorDetail` is the same parser `BrandSetupPage` and
 * `SignInPage` already use for the same FastAPI error shape.
 */
async function jsonOrThrowDetailed<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = readErrorDetail(body);
    throw new Error(detail ?? `${res.status}: ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export function useCurrentUser() {
  return useQuery({
    queryKey: ["auth", "me"],
    queryFn: async () => jsonOrThrow<CurrentUser>(await fetch(`${AUTH}/me`)),
  });
}

/** What the sign-in screen asks before it renders: which door this is, and
 * whether the first-run "create the first admin" door is still open. */
export function useProviderInfo() {
  return useQuery({
    queryKey: ["auth", "provider"],
    queryFn: async () =>
      jsonOrThrow<ProviderInfo>(await fetch(`${AUTH}/provider`)),
  });
}

export interface SetupRequest {
  email: string;
  password: string;
  display_name?: string | null;
}

/** `POST /api/auth/setup` — mock provider, first run only; 404s permanently
 * once any user exists. Creates the account in both the app's `users` table
 * and the mock IdP's directory, sharing one subject id, so even the first
 * admin walks the real sign-in flow rather than a shortcut around it. */
export function useSetupFirstAdmin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: SetupRequest) => {
      const res = await fetch(`${AUTH}/setup`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!res.ok) {
        const text = await res.text().catch(() => "");
        throw new Error(`${res.status}: ${text || res.statusText}`);
      }
      return res.json() as Promise<{ ok: boolean }>;
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["auth", "provider"] }),
  });
}

// --- Auth settings ---------------------------------------------------------

export function useAuthSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "auth"],
    queryFn: async () =>
      jsonOrThrow<AuthSettings>(await fetch(`${ADMIN}/settings/auth`)),
  });
}

export function usePutAuthSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: AuthSettings) =>
      jsonOrThrow<AuthSettings>(
        await fetch(`${ADMIN}/settings/auth`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "auth"] }),
  });
}

// --- Storage settings ------------------------------------------------------

export function useStorageSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "storage"],
    queryFn: async () =>
      jsonOrThrow<StorageSettings>(await fetch(`${ADMIN}/settings/storage`)),
  });
}

export function usePutStorageSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: StorageSettings) =>
      jsonOrThrow<StorageSettings>(
        await fetch(`${ADMIN}/settings/storage`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "storage"] }),
  });
}

// --- LLM settings ----------------------------------------------------------

export function useLLMSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "llm"],
    queryFn: async () =>
      jsonOrThrow<LLMSettings>(await fetch(`${ADMIN}/settings/llm`)),
  });
}

export function usePutLLMSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: LLMSettings) =>
      jsonOrThrow<LLMSettings>(
        await fetch(`${ADMIN}/settings/llm`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "llm"] }),
  });
}

// --- Retention settings ----------------------------------------------------

export function useRetentionSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "retention"],
    queryFn: async () =>
      jsonOrThrow<RetentionSettings>(
        await fetch(`${ADMIN}/settings/retention`),
      ),
  });
}

export function usePutRetentionSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: RetentionSettings) =>
      jsonOrThrow<RetentionSettings>(
        await fetch(`${ADMIN}/settings/retention`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "retention"] }),
  });
}

// --- Users -----------------------------------------------------------------

export function useUsers() {
  return useQuery({
    queryKey: ["admin", "users"],
    queryFn: async () =>
      jsonOrThrow<AdminUser[]>(await fetch(`${ADMIN}/users`)),
  });
}

/** Both mutations below invalidate these two, on top of `["admin", "users"]`.
 *
 * `["auth", "me"]` is `useCurrentUser()`'s cache, which `isAnyModuleAdmin`
 * reads to gate the admin panel itself; `["modules"]` is `useModules()`
 * (`@/api/modules`), which is what nav is built from since it became server
 * data. Both have to move, and for one reason: an admin who revokes their OWN
 * module role would otherwise keep the nav item for that module (a link the
 * server now refuses) and keep passing `isAnyModuleAdmin`, if it was their
 * last admin grant, until an unrelated reload happened to refetch.
 *
 * Nav is server-driven precisely so it cannot lie about what a session can
 * still reach — and a cached answer to a server question is the same lie,
 * arriving later. Invalidating both is what makes the revoke take effect on
 * screen at the moment it takes effect on the server. */
const CURRENT_USER_KEY = ["auth", "me"];
const MODULE_NAV_KEY = ["modules"];

/** `PUT /api/admin/users/{id}/modules/{module}` — grant, or change, a
 * person's role in one module. Refuses with 409 (surfaced as the server's
 * own sentence — see `jsonOrThrowDetailed`) when the change would leave the
 * module with no administrator. */
export function useGrantModuleRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { userId: string; module: Module; role: ModuleRole }) =>
      jsonOrThrowDetailed<ModuleRoleResponse>(
        await fetch(`${ADMIN}/users/${body.userId}/modules/${body.module}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role: body.role }),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
      qc.invalidateQueries({ queryKey: CURRENT_USER_KEY });
      qc.invalidateQueries({ queryKey: MODULE_NAV_KEY });
    },
  });
}

/** `DELETE /api/admin/users/{id}/modules/{module}` — take the role away.
 * Same 409 lockout guard as the grant above. */
export function useRevokeModuleRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: { userId: string; module: Module }) =>
      jsonOrThrowDetailed<ModuleRoleResponse>(
        await fetch(`${ADMIN}/users/${body.userId}/modules/${body.module}`, {
          method: "DELETE",
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "users"] });
      qc.invalidateQueries({ queryKey: CURRENT_USER_KEY });
      qc.invalidateQueries({ queryKey: MODULE_NAV_KEY });
    },
  });
}

// --- System administrators --------------------------------------------------

const SYSTEM_ADMINS = `${ADMIN}/system-admins`;

/** Who administers the whole install.
 *
 * `enabled` is the point: `GET /api/admin/system-admins` sits behind
 * `require_system_admin`, and a module admin DOES reach the Users screen this
 * is rendered on (`require_any_module_admin`). Asking unconditionally would
 * 403 on every render for exactly the callers who are meant to be here, so
 * the query only runs for someone who can read it — and `UsersPanel` hides
 * the column rather than showing an error where a control should be. */
export function useSystemAdmins() {
  const me = useCurrentUser();
  return useQuery({
    queryKey: ["admin", "system-admins"],
    queryFn: async () =>
      jsonOrThrow<SystemAdminRow[]>(await fetch(SYSTEM_ADMINS)),
    enabled: !!me.data && isSystemAdmin(me.data),
  });
}

/** `PUT /api/admin/system-admins/{id}`. Invalidates `["auth", "me"]` for
 *  `useGrantModuleRole`'s reason: an administrator who changes their OWN tier
 *  must see the screen change with it, not at the next unrelated reload. */
export function useGrantSystemAdmin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (userId: string) =>
      jsonOrThrowDetailed<SystemAdminRow>(
        await fetch(`${SYSTEM_ADMINS}/${userId}`, { method: "PUT" }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "system-admins"] });
      qc.invalidateQueries({ queryKey: CURRENT_USER_KEY });
    },
  });
}

/** `DELETE /api/admin/system-admins/{id}` — 409, carrying the server's own
 *  sentence, when this would remove the last system administrator. 204 on
 *  success, so there is no body to parse. */
export function useRevokeSystemAdmin() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (userId: string) => {
      const resp = await fetch(`${SYSTEM_ADMINS}/${userId}`, {
        method: "DELETE",
      });
      if (!resp.ok) {
        const detail = await resp
          .json()
          .then((b) => b?.detail)
          .catch(() => null);
        throw new Error(detail || `Request failed: ${resp.status}`);
      }
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "system-admins"] });
      qc.invalidateQueries({ queryKey: CURRENT_USER_KEY });
    },
  });
}

// --- Vendor access (super-admin elevation) ----------------------------------

const VENDOR = `${ADMIN}/vendor`;

export function useVendorGrants() {
  return useQuery({
    queryKey: ["admin", "vendor", "grants"],
    queryFn: async () =>
      jsonOrThrow<VendorGrant[]>(await fetch(`${VENDOR}/grants`)),
  });
}

export function useGrantVendorAccess() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: VendorGrantRequest) =>
      jsonOrThrow<VendorGrant>(
        await fetch(`${VENDOR}/grant`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "vendor", "grants"] }),
  });
}

export function useRevokeVendorAccess() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (grantId: string) =>
      jsonOrThrow<VendorGrant>(
        await fetch(`${VENDOR}/revoke/${grantId}`, { method: "POST" }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "vendor", "grants"] }),
  });
}

/**
 * `{ grantedBy, expiresAt }` for this session's own live grant, shaped for
 * `<ElevatedBanner>` directly — or `undefined` when there is nothing to show.
 *
 * `GET /api/admin/vendor/grants` sits behind `require_system_admin()` (it
 * lists every grant ever made, which is an institution-wide question), so
 * this only asks when the caller already is one. A caller who is elevated but
 * not a system admin gets no banner detail — `<ElevatedBanner>` already
 * degrades to rendering nothing rather than a fabricated one. That now
 * includes a module admin, who used to satisfy the old install-wide gate and
 * no longer does: fetching either endpoint as one would 403 on every render
 * and show them the same nothing, more loudly.
 *
 * `granted_by` on the grant is a `users.id`; resolved to the email people
 * actually recognise against the same user list the Users tab already shows,
 * rather than adding a second lookup endpoint for one string. Until that
 * resolution has actually happened, this returns `undefined` rather than
 * the raw id — `<ElevatedBanner>` should never show an internal identifier
 * in place of a name, even for the brief window before the users query
 * resolves.
 */
export function useActiveGrant(): { grantedBy: string; expiresAt: string } | undefined {
  const me = useCurrentUser();
  const systemAdmin = !!me.data && isSystemAdmin(me.data);
  const grants = useQuery({
    queryKey: ["admin", "vendor", "grants"],
    queryFn: async () =>
      jsonOrThrow<VendorGrant[]>(await fetch(`${VENDOR}/grants`)),
    enabled: !!me.data?.is_super_admin && systemAdmin,
  });
  const users = useQuery({
    queryKey: ["admin", "users"],
    queryFn: async () => jsonOrThrow<AdminUser[]>(await fetch(`${ADMIN}/users`)),
    enabled: !!me.data?.is_super_admin && systemAdmin,
  });

  if (!me.data?.is_super_admin) return undefined;
  const mine = grants.data?.find((g) => g.user_id === me.data!.id && g.active);
  if (!mine) return undefined;
  // The snapshot the grant carries answers this without a second query and
  // without the granter's account still existing; the users-list join stays
  // as the fallback for grants written before that column did.
  if (mine.granted_by_name) {
    return { grantedBy: mine.granted_by_name, expiresAt: mine.expires_at };
  }
  const granter = users.data?.find((u) => u.id === mine.granted_by);
  if (!granter) return undefined;
  return { grantedBy: granter.email, expiresAt: mine.expires_at };
}

export function useRunRetentionSweep() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<{
        documents_purged: number;
        llm_calls_purged: number;
        blob_delete_failures: number;
        ran_at: string;
      }>(await fetch(`${ADMIN}/retention/sweep`, { method: "POST" })),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "retention"] }),
  });
}

// --- Telemetry / Signal settings -------------------------------------------

export function useTelemetrySettings() {
  return useQuery({
    queryKey: ["admin", "settings", "telemetry"],
    queryFn: async () =>
      jsonOrThrow<TelemetrySettings>(
        await fetch(`${ADMIN}/settings/telemetry`),
      ),
  });
}

export function usePutTelemetryExportEnabled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (export_enabled: boolean) =>
      jsonOrThrow<TelemetrySettings>(
        await fetch(`${ADMIN}/settings/telemetry`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ export_enabled }),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "telemetry"] }),
  });
}

export function usePostSignalConsent() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: ConsentRequest) =>
      jsonOrThrow<ConsentState>(
        await fetch(`${ADMIN}/signal/consent`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "settings", "telemetry"] }),
  });
}

// --- Environment (in-app ".env" replacement) --------------------------------

export function useEnvironment() {
  return useQuery({
    queryKey: ["admin", "environment"],
    queryFn: async () =>
      jsonOrThrow<EnvironmentState>(await fetch(`${ADMIN}/environment`)),
  });
}

export function usePutAnthropicKey() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (api_key: string) =>
      jsonOrThrow<EnvironmentState>(
        await fetch(`${ADMIN}/environment/anthropic-key`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ api_key }),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "environment"] }),
  });
}

export function usePutOffline() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async () =>
      jsonOrThrow<EnvironmentState>(
        await fetch(`${ADMIN}/environment/offline`, { method: "POST" }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "environment"] }),
  });
}

export function usePutEnvironmentFlags() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: EnvironmentFlags) =>
      jsonOrThrow<EnvironmentFlags>(
        await fetch(`${ADMIN}/environment/flags`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () =>
      qc.invalidateQueries({ queryKey: ["admin", "environment"] }),
  });
}

// --- ML packs --------------------------------------------------------------

export function useMlPacks() {
  return useQuery({
    queryKey: ["admin", "mlpacks"],
    queryFn: async () => jsonOrThrow<MlPackState[]>(await fetch(`${ADMIN}/mlpacks`)),
    // Poll while any pack is downloading so the state badge updates live.
    refetchInterval: (query) => {
      const data = query.state.data as MlPackState[] | undefined;
      return data?.some((p) => p.status === "downloading") ? 2000 : false;
    },
  });
}

export function useInstallPack() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (packId: string) =>
      jsonOrThrow<MlPackState>(
        await fetch(`${ADMIN}/mlpacks/${packId}/install`, { method: "POST" }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "mlpacks"] }),
  });
}

export function useInstallPackFile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ packId, file }: { packId: string; file: File }) => {
      const fd = new FormData();
      fd.append("file", file);
      return jsonOrThrow<MlPackState>(
        await fetch(`${ADMIN}/mlpacks/${packId}/install-file`, {
          method: "POST",
          body: fd,
        }),
      );
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "mlpacks"] }),
  });
}

export function useRemovePack() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (packId: string) =>
      jsonOrThrow<MlPackState>(
        await fetch(`${ADMIN}/mlpacks/${packId}`, { method: "DELETE" }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "mlpacks"] }),
  });
}

// --- Audit trail -------------------------------------------------------------

const AUDIT = `${ADMIN}/audit`;

export type AuditFilterState = {
  start?: string;
  end?: string;
  event_types: string[];
  submission_id?: string;
  user?: string;
  payload_contains?: string;
};

export const EMPTY_AUDIT_FILTER: AuditFilterState = { event_types: [] };

/** The filter fields that round-trip through the browser URL. Anything not
 *  listed here (the admin tab, say) is left untouched by the URL sync. */
export const AUDIT_FILTER_URL_KEYS = [
  "start",
  "end",
  "submission_id",
  "user",
  "payload_contains",
  "event_types",
] as const;

/** Serialise the filter once, so every consumer — and the export URL — agree. */
export function auditFilterParams(f: AuditFilterState): URLSearchParams {
  const p = new URLSearchParams();
  if (f.start) p.set("start", f.start);
  if (f.end) p.set("end", f.end);
  if (f.submission_id) p.set("submission_id", f.submission_id);
  if (f.user) p.set("user", f.user);
  if (f.payload_contains) p.set("payload_contains", f.payload_contains);
  f.event_types.forEach((t) => p.append("event_types", t));
  return p;
}

/** Read a filter back out of a URL — the inverse of `auditFilterParams`.
 *
 *  Deliberately the inverse of the *same* function the API calls use, so a
 *  bookmarked URL and the request it produces cannot describe different
 *  filters. Unknown params are ignored rather than rejected: a URL is
 *  hand-editable input, and a pasted link with junk on the end should still
 *  restore the filter it does carry. */
export function auditFilterFromParams(p: URLSearchParams): AuditFilterState {
  const one = (k: string) => p.get(k) || undefined;
  return {
    start: one("start"),
    end: one("end"),
    submission_id: one("submission_id"),
    user: one("user"),
    payload_contains: one("payload_contains"),
    event_types: p.getAll("event_types"),
  };
}

export function auditExportUrl(
  f: AuditFilterState,
  format: "csv" | "jsonl" | "pdf",
  redaction: "full" | "redacted",
): string {
  const p = auditFilterParams(f);
  p.set("format", format);
  p.set("redaction", redaction);
  return `${AUDIT}/export?${p.toString()}`;
}

/** Cursor-paginated browse. Infinite, not single-page: the endpoint returns
 *  `next_cursor` precisely because a filter matching 1,284 events shows 100,
 *  and a screen that renders the first page beside a "1,284 events" count with
 *  no way to reach the rest reads as "that is the record". */
export function useAuditEvents(f: AuditFilterState, limit = 100) {
  const p = auditFilterParams(f);
  p.set("limit", String(limit));
  return useInfiniteQuery({
    queryKey: ["audit-events", p.toString()],
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) => {
      const q = new URLSearchParams(p);
      if (pageParam) q.set("cursor", pageParam);
      const r = await fetch(`${AUDIT}/events?${q.toString()}`);
      if (!r.ok) throw new Error(`Audit events failed (${r.status}).`);
      return r.json() as Promise<EventsPage>;
    },
    getNextPageParam: (last) => last.next_cursor,
  });
}

export function useAuditSummary(f: AuditFilterState) {
  const p = auditFilterParams(f);
  return useQuery({
    queryKey: ["audit-summary", p.toString()],
    queryFn: async () => {
      const r = await fetch(`${AUDIT}/summary?${p.toString()}`);
      if (!r.ok) throw new Error(`Audit summary failed (${r.status}).`);
      return r.json() as Promise<Summary>;
    },
  });
}

export function useAuditFacets() {
  return useQuery({
    queryKey: ["audit-facets"],
    queryFn: async () =>
      jsonOrThrow<Facets>(await fetch(`${AUDIT}/facets`)),
  });
}

/** Pre-flight for the export controls.
 *
 *  They are navigation links (`<a download>`), so a 413 (over the PDF cap) or
 *  a 503 (redacted mode with no SETTINGS_ENCRYPTION_KEY) cannot be caught in
 *  JS — the browser just navigates. Whatever would fail has to be knowable
 *  before the click. */
export function useAuditExportCapability() {
  return useQuery({
    queryKey: ["audit-export-capability"],
    queryFn: async () =>
      jsonOrThrow<ExportCapability>(await fetch(`${AUDIT}/export-capability`)),
  });
}

export function useAuditVerify() {
  return useQuery({
    queryKey: ["audit-verify"],
    queryFn: async () =>
      jsonOrThrow<ChainReport>(await fetch(`${AUDIT}/verify`)),
  });
}

// --- Analyst feedback: dictation + the steer cap ----------------------------

export type FeedbackSettings = components["schemas"]["FeedbackSettings"];

export function useFeedbackSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "feedback"],
    queryFn: async () =>
      jsonOrThrow<FeedbackSettings>(await fetch(`${ADMIN}/settings/feedback`)),
  });
}

export function usePutFeedbackSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: FeedbackSettings) =>
      jsonOrThrow<FeedbackSettings>(
        await fetch(`${ADMIN}/settings/feedback`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "settings", "feedback"] });
      // The mic button reads capability, not settings — refresh it too or the
      // control stays disabled until a reload.
      qc.invalidateQueries({ queryKey: ["feedback", "capabilities"] });
    },
  });
}

// --- Learning loop: whether analyst corrections are collected at all ---------

export type LearningSettings = components["schemas"]["LearningSettings"];

export function useLearningSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "learning"],
    queryFn: async () =>
      jsonOrThrow<LearningSettings>(await fetch(`${ADMIN}/settings/learning`)),
  });
}

export function usePutLearningSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: LearningSettings) =>
      jsonOrThrow<LearningSettings>(
        await fetch(`${ADMIN}/settings/learning`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "settings", "learning"] });
      // The Calibration tab reads /learning/status, not this group.
      qc.invalidateQueries({ queryKey: ["learning"] });
    },
  });
}

// --- Knowledge base: whether it is consulted, and where ----------------------

export type KBSettings = components["schemas"]["KBSettings"];

export function useKBSettings() {
  return useQuery({
    queryKey: ["admin", "settings", "kb"],
    queryFn: async () =>
      jsonOrThrow<KBSettings>(await fetch(`${ADMIN}/settings/kb`)),
  });
}

export function usePutKBSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: KBSettings) =>
      jsonOrThrow<KBSettings>(
        await fetch(`${ADMIN}/settings/kb`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "settings", "kb"] });
      // The capability banner reports indexing, not the switch — but an admin
      // who just turned retrieval on expects the whole tab to agree.
      qc.invalidateQueries({ queryKey: ["kb"] });
    },
  });
}
