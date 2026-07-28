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

export interface AuthSettings {
  mode: AuthMode;
  oidc_issuer: string | null;
  oidc_client_id: string | null;
  oidc_client_secret: string | null;
  allowed_email_pattern: string | null;
  admin_emails: string[];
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
  subject_id: string;
  email: string;
  display_name: string | null;
  institution: string | null;
  role: UserRole;
  created_at: string;
  last_login_at: string | null;
}

export interface CurrentUser {
  id: string;
  subject_id: string;
  email: string;
  display_name: string | null;
  institution: string | null;
  role: UserRole;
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
