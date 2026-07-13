import {
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import type {
  AdminUser,
  AuthSettings,
  ConsentRequest,
  ConsentState,
  CurrentUser,
  EnvironmentFlags,
  EnvironmentState,
  LLMSettings,
  MlPackState,
  RetentionSettings,
  StorageSettings,
  TelemetrySettings,
  UserRole,
} from "@/api/admin";

const ADMIN = "/api/admin";
const AUTH = "/api/auth";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
  return res.json() as Promise<T>;
}

export function useCurrentUser() {
  return useQuery({
    queryKey: ["auth", "me"],
    queryFn: async () => jsonOrThrow<CurrentUser>(await fetch(`${AUTH}/me`)),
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

export function usePatchUserRole() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({
      userId,
      role,
    }: {
      userId: string;
      role: UserRole;
    }) =>
      jsonOrThrow<AdminUser>(
        await fetch(`${ADMIN}/users/${userId}/role`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ role }),
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["admin", "users"] }),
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
