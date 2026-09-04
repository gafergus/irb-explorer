/**
 * Hand-typed mirror of the /api/admin/* surface in src/api/admin/.
 *
 * Once the backend is running, `npm run gen:api` regenerates the wider
 * types.gen.ts; that file is the source of truth for shared shapes. These
 * admin-specific types are kept here so the UI can be built before the
 * generator has run.
 */

export type AuthMode = "authentik_bundled" | "direct_oidc";

export type StorageBackendKind = "local" | "s3";

export type LLMProvider =
  | "anthropic_direct"
  | "anthropic_bedrock"
  | "anthropic_vertex"
  | "openai_direct"
  | "azure_openai";

export type UserRole = "user" | "admin";

/** A product module, and the role someone holds inside it. Role is no longer
 * a property of a person: an analyst on IRB Review has no standing in
 * Consent unless somebody granted it. See src/auth/roles.py. */
export type Module = "irb_review" | "consent";
export type ModuleRole = "admin" | "analyst";

/** The whole `/api/admin/settings/auth` group, including the two fields the
 * Auth panel does not render.
 *
 * `provider` and `group_map` are here so the panel ROUND-TRIPS them. The
 * form GETs this object, edits the issuer, and PUTs it back; a field missing
 * from this interface is a field missing from that body, and the server
 * fills an absent field with its Pydantic default — which for `provider` is
 * `"mock"` and for `group_map` is `{}`. Saving the issuer would therefore
 * have switched an OIDC install to the demo provider and deleted every
 * directory mapping. Both fields are now also authorization-relevant
 * (`_authorize_identity_change` / `_authorize_group_map_change`), so the same
 * omission would additionally read as an unauthorized change and 403.
 *
 * `admin_emails` was here and is gone: nothing on the server ever read it.
 * See `src/settings/models.py::AuthSettings`. */
export interface AuthSettings {
  mode: AuthMode;
  oidc_issuer: string | null;
  oidc_client_id: string | null;
  oidc_client_secret: string | null;
  allowed_email_pattern: string | null;
  provider: AuthProvider;
  group_map: Record<string, string>;
}

export interface StorageSettings {
  backend: StorageBackendKind;
  s3_endpoint_url: string | null;
  s3_bucket: string | null;
  s3_region: string | null;
  s3_access_key_id: string | null;
  s3_secret_access_key: string | null;
}

export interface LLMSettings {
  provider: LLMProvider;
  model: string;
}

export interface RetentionSettings {
  originals_days: number;
  llm_blobs_days: number;
  sweep_cron: string;
}

export interface AdminUser {
  id: string;
  /** No `subject_id`. The server stopped returning the raw federated identity
   * key to install admins (see `src/api/admin/users.py::UserOut`); nothing
   * here ever read it. `id` is the app's own row id and is what the
   * grant/revoke endpoints are addressed by. */
  email: string;
  display_name: string | null;
  institution: string | null;
  role: UserRole;
  created_at: string;
  last_login_at: string | null;
  /** Real access, per module — what `PUT/DELETE
   * /api/admin/users/{id}/modules/{module}` actually grant and revoke.
   * `role` above is the retired column; this is the one the Users panel's
   * grant/revoke controls read and write. */
  module_roles: Partial<Record<Module, ModuleRole>>;
}

/** Mirrors `ModuleRoleResponse` — the body `PUT`/`DELETE
 * /api/admin/users/{id}/modules/{module}` return. `role` is `null` on a
 * successful revoke. */
export interface ModuleRoleResponse {
  user_id: string;
  module: Module;
  role: ModuleRole | null;
}

/** Mirrors `ProviderInfo` (`GET /api/auth/provider`) — what the sign-in
 * screen asks before it renders, so a demo can never silently run a
 * different door from the one that ships. */
export type AuthProvider = "mock" | "oidc" | "local";

export interface ProviderInfo {
  provider: AuthProvider;
  setup_required: boolean;
}

export interface CurrentUser {
  id: string;
  subject_id: string;
  email: string;
  display_name: string | null;
  institution: string | null;
  module_roles: Partial<Record<Module, ModuleRole>>;
  /** Administrator of the whole install (`system_admins`). A server-sent
   *  field, never derived here from `module_roles` — deriving it is the bug
   *  this tier replaced. */
  is_system_admin: boolean;
  /** Vendor elevation: a separate axis, time-limited, setup and diagnostics
   *  only. Not a higher rung of `is_system_admin` and not implied by it. */
  is_super_admin: boolean;
}

/** Administrator of the whole install — the server's `require_system_admin`.
 *
 * Read straight off the server's answer. It is deliberately NOT computed from
 * `module_roles`: "admin of any module" is what `isInstallAdmin` used to mean
 * here and what `is_install_admin` meant on the server, and it made
 * administering one product look like administering the install. Holding
 * `irb_review:admin` and `consent:admin` is still not this. */
export function isSystemAdmin(user: CurrentUser): boolean {
  return user.is_system_admin === true;
}

/** Admin of *something* — the old `isInstallAdmin`, under a name that says
 * what it asks. Mirrors the server's `require_any_module_admin`, which gates
 * exactly one surface: the Users screen, where a module admin staffs their
 * own module.
 *
 * A system admin satisfies it too (the waterfall), so this is "may open the
 * admin panel at all", not "may see everything in it". Which tabs are
 * offered is `visibleTabs` in `AdminPage`, against both this and
 * `isSystemAdmin`. */
export function isAnyModuleAdmin(user: CurrentUser): boolean {
  return (
    isSystemAdmin(user) || Object.values(user.module_roles ?? {}).includes("admin")
  );
}

// --- Vendor access (super-admin elevation) ----------------------------------

/** The only lengths a grant may have — mirrors `src/api/admin/vendor.py`'s
 * `_DURATIONS`. Not a free-text "how long": that argument is always won by
 * whoever is in a hurry. */
export type VendorGrantDuration = "1h" | "8h" | "7d";

export interface VendorGrantRequest {
  user_id: string;
  reason: string;
  duration: VendorGrantDuration;
}

/** Mirrors `GrantResponse`. The row IS the privilege — there is no separate
 * boolean anywhere that could drift from it. */
export interface VendorGrant {
  id: string;
  user_id: string;
  granted_by: string;
  /** The granter's name as it was when the grant was made (the attribution
   * snapshot on the row). Prefer it over resolving `granted_by` against the
   * users list: that join answers nothing once the account is deleted. */
  granted_by_name: string | null;
  reason: string;
  granted_at: string;
  expires_at: string;
  revoked_at: string | null;
  active: boolean;
}

/** Mirrors `SystemAdminOut` (`GET /api/admin/system-admins`). No
 * `subject_id`: this list names the highest-value accounts on the install,
 * and `sub` is the key an IdP swap aims at — the Users list stopped
 * publishing it on 2026-09-04 for exactly that reason. */
export interface SystemAdminRow {
  user_id: string;
  email: string;
  display_name: string | null;
  granted_by: string | null;
  /** Attribution snapshot: who granted the tier, named. */
  granted_by_name: string | null;
  granted_at: string;
}

export interface EnvironmentState {
  brand_admin_enabled: boolean;
  local_mode: boolean;
  has_anthropic_key?: boolean;
  offline?: boolean;
}

export interface EnvironmentFlags {
  brand_admin_enabled: boolean;
}

export interface TelemetrySettings {
  export_enabled: boolean;
  data_rights_consent: boolean;
  consent_recorded_by?: string | null;
  consent_recorded_at?: string | null;
  consent_clause_version?: string | null;
  instance_id?: string | null;
}

export interface ConsentState {
  data_rights_consent: boolean;
  consent_recorded_by: string | null;
  consent_recorded_at: string | null;
  consent_clause_version: string | null;
}

export interface ConsentRequest {
  consented_by: string;
  clause_version: string;
}

// --- ML packs --------------------------------------------------------------

export type MlPackStatus = "available" | "downloading" | "installed" | "error";

export interface MlPackState {
  id: string;
  name: string;
  description: string;
  kind: string;
  version: string;
  size_bytes: number;
  platform: string;
  url: string;
  import_check: string;
  installed: boolean;
  status: MlPackStatus;
  error: string | null;
  url_installable: boolean;
  /** Percent-complete while status === "downloading"; null otherwise. */
  progress: number | null;
}

// --- Audit trail -------------------------------------------------------------

/** One audit row as the API returns it — mirrors `AuditEventOut`. */
export interface AuditEventOut {
  id: string;
  timestamp: string | null;
  event_type: string;
  submission_id: string | null;
  user_id: string | null;
  user_id_fk: string | null;
  seq: number | null;
  prev_hash: string | null;
  row_hash: string | null;
  payload: Record<string, unknown>;
}

export interface EventsPage {
  events: AuditEventOut[];
  next_cursor: string | null;
  total: number;
}

/** One bar of the top-event-types chart. */
export interface TypeCount {
  event_type: string;
  count: number;
}

/** One bar of the volume-over-time chart. `day` is an ISO date prefix. */
export interface DayCount {
  day: string;
  count: number;
}

export interface Summary {
  total: number;
  failures: number;
  by_type: TypeCount[];
  by_day: DayCount[];
  distinct_submissions: number;
}

export interface Facets {
  event_types: string[];
  users: string[];
}

/** Whether one redaction mode can be served, and why not if it cannot. */
export interface ModeCapability {
  available: boolean;
  reason: string | null;
}

/** Pre-flight for the export controls — mirrors `ExportCapability`.
 *  `pdf_max_events` is served rather than hardcoded here so the cap the UI
 *  quotes is the cap `src/audit/export.py` enforces. */
export interface ExportCapability {
  full: ModeCapability;
  redacted: ModeCapability;
  pdf_max_events: number;
}

/** Result of walking the hash chain. `ok` false means investigate, not halt. */
export interface ChainReport {
  ok: boolean;
  rows_checked: number;
  first_divergent_id: string | null;
  first_divergent_at: string | null;
  head_hash: string;
  seq: number;
}
