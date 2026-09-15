/**
 * Admin panel — six tabs over the five runtime-config groups and the
 * users table.
 *
 * Each panel is a controlled form that mirrors the matching
 * `src/api/admin/settings.py` shape. Secret fields show "********" on
 * load and are interpreted by the server as "leave unchanged" if
 * submitted unchanged.
 */

import { useEffect, useRef, useState, type ReactNode } from "react";
import { PageHeader } from "@/components/AppShell";

import { cn } from "@/lib/utils";
import { Link } from "react-router-dom";
import { toast } from "sonner";

import type {
  AuthSettings,
  LLMProvider,
  LLMSettings,
  RetentionSettings,
  StorageSettings,
} from "@/api/admin";
import {
  useIsAnyModuleAdmin,
  useIsSystemAdmin,
  type Module,
  type ModuleRole,
} from "@/api/roles";
import { AuditPanel } from "@/components/audit/AuditPanel";
import { QueuePanel } from "@/components/queue/QueuePanel";
import { RemovedDocumentsPanel } from "@/components/admin/RemovedDocumentsPanel";
import KnowledgeBaseTab from "@/pages/admin/KnowledgeBaseTab";
import { UsersPanel } from "@/pages/admin/UsersPanel";
import { ModulesTab } from "@/pages/admin/ModulesTab";
import { VendorAccessTab } from "@/pages/admin/VendorAccessTab";
import { reopenGettingStarted } from "@/components/GettingStarted";
import LearningTab from "@/pages/admin/LearningTab";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import {
  useAuthSettings,
  useCurrentUser,
  useEnvironment,
  useInstallPack,
  useInstallPackFile,
  useLLMSettings,
  useMlPacks,
  useRemovePack,
  usePostSignalConsent,
  usePutAnthropicKey,
  usePutAuthSettings,
  usePutEnvironmentFlags,
  usePutLLMSettings,
  usePutOffline,
  usePutRetentionSettings,
  usePutStorageSettings,
  usePutTelemetryExportEnabled,
  useRetentionSettings,
  useRunRetentionSweep,
  useStorageSettings,
  useTelemetrySettings,
  useFeedbackSettings,
  usePutFeedbackSettings,
  useLearningSettings,
  usePutLearningSettings,
} from "@/hooks/useAdmin";
import type { FeedbackSettings, LearningSettings } from "@/hooks/useAdmin";

/** Admin sections, grouped.
 *
 * The order inside each group is the order you meet them: Authentication
 * before Storage, Audit before Signal.
 *
 * Two flags on a tab mirror the server's three-way router split
 * (`src/api/admin/__init__.py`), and every tab carries exactly one of them or
 * neither:
 *
 * - `systemAdmin` — the install-wide routers, behind `require_system_admin`.
 *   Settings, Environment, Retention, Signal, Components and Vendor access.
 *   These used to ask only "admin of something", which is how a Consent-only
 *   admin came to be able to repoint this install's IdP.
 * - `moduleAdmin` — behind `require_module_admin(Module.IRB_REVIEW)`:
 *   Knowledge Base, Calibration and Documents are IRB Review's own content.
 * - neither — Users and Audit, behind `require_any_module_admin`, because in
 *   both cases reaching the screen is not the same as seeing what is on it:
 *   `users.py::_must_administer` decides per module which rows may be edited,
 *   and `audit.py::_filter` narrows the trail to the caller's own scopes
 *   (migration 0030). Audit carried `moduleAdmin: "irb_review"` until
 *   2026-09-04, which would have hidden a Consent-only admin's OWN audit
 *   trail from them — the `OPEN-AUDIT-SCOPE` complaint, re-created in the UI
 *   after the server had stopped making it.
 *
 * Without these fields a caller would be offered tabs that answer 403 or 404,
 * which is worse than not offering them: it reads as a broken panel rather
 * than as access they do not have. See `visibleTabs` for the filter and
 * `AdminPage.test.tsx` for the property that keeps this list honest against
 * the server's. */
export const GROUPS = {
  // First, and the landing group (SME round two, item 4, 2026-09-14: "the
  // audit page is useless right now"). What an IRB office opens the admin
  // panel to ask is "what is waiting, and on whom" — the queue answers that;
  // the audit trail answers "what happened" and stays reachable under
  // Records. IRB Review's own staffing view, so its admin's tab.
  queue: {
    label: "Queue",
    hint: "Every open submission — who has it, where it is, and how long it has been there.",
    tabs: [
      { value: "queue", label: "Queue", moduleAdmin: "irb_review", render: () => <QueuePanel /> },
    ],
  },
  setup: {
    label: "Setup",
    hint: "How this installation is configured. Mostly set once.",
    tabs: [
      { value: "auth", label: "Authentication", systemAdmin: true, render: () => <AuthPanel /> },
      { value: "llm", label: "LLM Provider", systemAdmin: true, render: () => <LLMPanel /> },
      { value: "feedback", label: "Analyst feedback", systemAdmin: true, render: () => <FeedbackPanel /> },
      { value: "storage", label: "Storage", systemAdmin: true, render: () => <StoragePanel /> },
      { value: "environment", label: "Environment", systemAdmin: true, render: () => <EnvironmentPanel /> },
      // Which products this installation runs. System-admin only, like every
      // tab in this group: it names every module in the release, so it answers
      // "what did this institution buy" — the fact `require_module_member`'s
      // 404 keeps from an admin of a different module.
      { value: "modules", label: "Modules", systemAdmin: true, render: () => <ModulesTab /> },
    ],
  },
  people: {
    label: "People",
    hint: "Who can sign in, and what they are allowed to do.",
    tabs: [
      { value: "users", label: "Users", render: () => <UsersPanel /> },
      {
        value: "vendor",
        label: "Vendor access",
        systemAdmin: true,
        render: () => <VendorAccessTab />,
      },
    ],
  },
  content: {
    label: "Content",
    hint: "What the system has been given to work with — models, institution documents, examples.",
    tabs: [
      { value: "components", label: "Components", systemAdmin: true, render: () => <ComponentsPanel /> },
      {
        value: "kb",
        label: "Knowledge Base",
        moduleAdmin: "irb_review",
        render: () => <KnowledgeBaseTab />,
      },
      {
        value: "calibration",
        label: "Calibration",
        moduleAdmin: "irb_review",
        render: () => <LearningTab />,
      },
    ],
  },
  records: {
    label: "Records",
    hint: "What has happened, and what is kept.",
    tabs: [
      { value: "audit", label: "Audit", render: () => <AuditPanel /> },
      {
        value: "documents",
        label: "Documents",
        moduleAdmin: "irb_review",
        render: () => <RemovedDocumentsPanel />,
      },
      { value: "retention", label: "Retention", systemAdmin: true, render: () => <RetentionPanel /> },
      { value: "signal", label: "Signal", systemAdmin: true, render: () => <SignalPanel /> },
    ],
  },
} as const;

type GroupKey = keyof typeof GROUPS;

/*
 * Concrete parameter type rather than `<T extends { moduleAdmin?: Module }>`,
 * which did not typecheck — `tsc -b` failed at every call site, in this file
 * and in `AdminPage.test.tsx`, for two reasons at once. A constraint whose
 * properties are all optional is a "weak type", so a tab object sharing none
 * of them (any tab without `moduleAdmin`) was rejected outright; and with
 * that fixed, `g.tabs` at the call sites is a UNION of the four `as const`
 * tuples, from which TypeScript infers `T` as the first member and then
 * rejects the rest. Naming the element type sidesteps both, and the function
 * never needed the caller's literal types — it returns tabs to render, not
 * tabs to switch on.
 */
export type AdminTab = {
  readonly value: string;
  readonly label: string;
  readonly moduleAdmin?: Module;
  readonly systemAdmin?: boolean;
  readonly render: () => ReactNode;
};

/**
 * The tabs this caller can actually open, in order.
 *
 * A pure function of the tab list, `module_roles` and the system tier — no
 * hooks, no fetch — because the property worth testing is "a tab whose server
 * router the caller cannot reach is not offered", and that is a statement
 * about data. Exported for `AdminPage.test.tsx`.
 *
 * `systemAdmin` short-circuits everything, which is the waterfall: the
 * install's administrator reaches every router, including the module-owned
 * ones they hold no role in (`AuthUser.is_module_admin` on the server says
 * so). Written as an early return rather than folded into the filter so it
 * cannot be read as "and also holds the module role".
 *
 * Fail-closed on an absent `moduleRoles`: while `/auth/me` is unresolved the
 * module-scoped tabs are hidden rather than shown-then-withdrawn. The panel
 * as a whole does not render until `me` resolves, so this costs nothing at
 * runtime and is the right default if that ever changes.
 */
export function visibleTabs(
  tabs: readonly AdminTab[],
  moduleRoles: Partial<Record<Module, ModuleRole>> | undefined,
  systemAdmin = false,
): AdminTab[] {
  if (systemAdmin) return [...tabs];
  return tabs.filter(
    (t) =>
      !t.systemAdmin &&
      (!t.moduleAdmin || moduleRoles?.[t.moduleAdmin] === "admin"),
  );
}

export default function AdminPage() {
  const [group, setGroup] = useState<string>("queue");
  const [tab, setTab] = useState<string>(GROUPS.queue.tabs[0].value);
  const me = useCurrentUser();
  const anyAdmin = useIsAnyModuleAdmin();
  const systemAdmin = useIsSystemAdmin();
  const roles = me.data?.module_roles;

  if (me.isLoading) {
    return (
      <div className="text-sm text-muted-foreground">
        Loading…
      </div>
    );
  }
  if (me.error || !me.data) {
    return (
      <div className="text-sm text-danger">
        {String(me.error ?? "Sign-in required")}
      </div>
    );
  }
  if (!anyAdmin) {
    return (
      <div className="">
        <Card>
          <CardHeader>
            <CardTitle>Admin only</CardTitle>
            <CardDescription>
              You're signed in as {me.data.email}. The admin panel is
              restricted to administrators.
            </CardDescription>
          </CardHeader>
        </Card>
      </div>
    );
  }

  // A group with nothing in it for this caller is not offered either — the
  // same rule as `visibleTabs`, one level up. Without this a module admin
  // lands on "Setup", every tab of which is now system-admin-only, and the
  // panel opens on an empty page telling them so.
  const openGroups = (Object.keys(GROUPS) as GroupKey[]).filter(
    (key) => visibleTabs(GROUPS[key].tabs, roles, systemAdmin).length > 0,
  );
  const activeGroup = openGroups.includes(group as GroupKey)
    ? group
    : (openGroups[0] ?? group);

  return (
    <div>
      <PageHeader
        title="Administration"
        description={`Signed in as ${me.data.email}`}
        actions={
          <Button asChild variant="outline">
            <Link to="/admin/brand">Branding setup</Link>
          </Button>
        }
      />

      {/* Two levels, not twelve tabs.
        *
        * Reported 2026-08-19: "less clutter on the admin panel. It has so many
        * tabs it is hard to understand." Twelve peers in one row give no clue
        * which of them you want, and they read as equally important when they
        * are not — Authentication is touched on day one, Signal maybe never.
        *
        * Nothing was removed. Each group answers one question: how is this
        * install configured, who can use it, what has it been taught, what has
        * it recorded. */}
      <Tabs
        defaultValue={activeGroup}
        value={activeGroup}
        onValueChange={(g) => {
          setGroup(g);
          // The first tab this caller can OPEN, not the first one declared:
          // a Consent-only admin selecting "Records" must not land on Audit,
          // which their session cannot reach.
          const open = visibleTabs(GROUPS[g as GroupKey].tabs, roles, systemAdmin);
          if (open.length > 0) setTab(open[0].value);
        }}
      >
        <TabsList>
          {openGroups.map((key) => (
            <TabsTrigger key={key} value={key}>
              {GROUPS[key].label}
            </TabsTrigger>
          ))}
        </TabsList>

        {openGroups.map((key) => {
          const g = GROUPS[key];
          // Filtered once per group: the sub-nav and the rendered panel must
          // agree, and a tab hidden from one but reachable through the other
          // is exactly the bug this is here to prevent.
          const open = visibleTabs(g.tabs, roles, systemAdmin);
          return (
            <TabsContent key={key} value={key} className="space-y-4">
              <p className="text-sm text-muted-foreground">{g.hint}</p>
              {/* Second level. A group with one member needs no sub-nav. */}
              {open.length > 1 && (
                <Tabs defaultValue={open[0].value} value={tab} onValueChange={setTab}>
                  <TabsList>
                    {open.map((s) => (
                      <TabsTrigger key={s.value} value={s.value}>
                        {s.label}
                      </TabsTrigger>
                    ))}
                  </TabsList>
                </Tabs>
              )}
              {open.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  Nothing here is available to your account.
                </p>
              ) : (
                (open.find((s) => s.value === tab) ?? open[0]).render()
              )}
            </TabsContent>
          );
        })}
      </Tabs>
    </div>
  );
}

// --- Authentication panel --------------------------------------------------

function AuthPanel() {
  const q = useAuthSettings();
  const mut = usePutAuthSettings();
  const [form, setForm] = useState<AuthSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) return <PanelLoading error={q.error} />;

  return (
    <Card>
      <CardHeader>
        <CardTitle>OIDC / SAML</CardTitle>
        <CardDescription>
          Choose how analysts authenticate. The bundled Authentik service
          can act as a SAML→OIDC broker; direct OIDC skips it when the
          partner IdP speaks OIDC natively.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Field label="Mode">
          <Select
            aria-label="Authentication mode"
            title="Authentication mode"
            value={form.mode}
            onChange={(e) =>
              setForm({ ...form, mode: e.target.value as typeof form.mode })
            }
          >
            <option value="authentik_bundled">
              Authentik (bundled broker)
            </option>
            <option value="direct_oidc">Direct OIDC</option>
          </Select>
        </Field>
        <Field label="OIDC issuer URL">
          <Input
            value={form.oidc_issuer ?? ""}
            placeholder="https://idp.partner.edu/realm"
            onChange={(e) =>
              setForm({ ...form, oidc_issuer: e.target.value || null })
            }
          />
        </Field>
        <Field label="OIDC client ID">
          <Input
            value={form.oidc_client_id ?? ""}
            placeholder="irb-explorer"
            onChange={(e) =>
              setForm({ ...form, oidc_client_id: e.target.value || null })
            }
          />
        </Field>
        <Field
          label="OIDC client secret"
          help="Type a new value to change. Leave as “********” to keep the stored value."
        >
          <Input
            type="password"
            value={form.oidc_client_secret ?? ""}
            onChange={(e) =>
              setForm({ ...form, oidc_client_secret: e.target.value || null })
            }
          />
        </Field>
        <Field
          label="Allowed email pattern (regex)"
          help="Leave empty to allow any email the IdP authenticates."
        >
          <Input
            value={form.allowed_email_pattern ?? ""}
            placeholder=".*@partner\\.edu$"
            onChange={(e) =>
              setForm({
                ...form,
                allowed_email_pattern: e.target.value || null,
              })
            }
          />
        </Field>
        <SaveBar
          mutation={mut}
          onClick={() => mut.mutate(form, { onSuccess: () => toast.success("Auth settings saved") })}
        />
      </CardContent>
    </Card>
  );
}

// --- Storage panel ---------------------------------------------------------

function StoragePanel() {
  const q = useStorageSettings();
  const mut = usePutStorageSettings();
  const [form, setForm] = useState<StorageSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) return <PanelLoading error={q.error} />;

  const isS3 = form.backend === "s3";

  return (
    <Card>
      <CardHeader>
        <CardTitle>Blob storage</CardTitle>
        <CardDescription>
          Filesystem is the default. S3-compatible covers MinIO, Ceph,
          NetApp StorageGRID, DO Spaces, Cloudflare R2.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Field label="Backend">
          <Select
            aria-label="Storage backend"
            title="Storage backend"
            value={form.backend}
            onChange={(e) =>
              setForm({
                ...form,
                backend: e.target.value as typeof form.backend,
              })
            }
          >
            <option value="local">Filesystem (STORAGE_DIR)</option>
            <option value="s3">S3-compatible</option>
          </Select>
        </Field>
        {isS3 && (
          <>
            <Field label="Bucket">
              <Input
                value={form.s3_bucket ?? ""}
                onChange={(e) =>
                  setForm({ ...form, s3_bucket: e.target.value || null })
                }
              />
            </Field>
            <Field
              label="Endpoint URL"
              help="Leave empty for AWS-native S3; required for MinIO, R2, Spaces, etc."
            >
              <Input
                value={form.s3_endpoint_url ?? ""}
                placeholder="https://minio.internal:9000"
                onChange={(e) =>
                  setForm({
                    ...form,
                    s3_endpoint_url: e.target.value || null,
                  })
                }
              />
            </Field>
            <Field label="Region">
              <Input
                value={form.s3_region ?? ""}
                placeholder="us-east-1"
                onChange={(e) =>
                  setForm({ ...form, s3_region: e.target.value || null })
                }
              />
            </Field>
            <Field label="Access key ID">
              <Input
                value={form.s3_access_key_id ?? ""}
                onChange={(e) =>
                  setForm({
                    ...form,
                    s3_access_key_id: e.target.value || null,
                  })
                }
              />
            </Field>
            <Field
              label="Secret access key"
              help="Leave as “********” to keep the stored value."
            >
              <Input
                type="password"
                value={form.s3_secret_access_key ?? ""}
                onChange={(e) =>
                  setForm({
                    ...form,
                    s3_secret_access_key: e.target.value || null,
                  })
                }
              />
            </Field>
          </>
        )}
        <SaveBar
          mutation={mut}
          onClick={() =>
            mut.mutate(form, {
              onSuccess: () => toast.success("Storage settings saved"),
            })
          }
        />
      </CardContent>
    </Card>
  );
}

// --- LLM panel -------------------------------------------------------------

const LLM_PROVIDERS: { value: LLMProvider; label: string }[] = [
  { value: "anthropic_direct", label: "Anthropic (direct)" },
  { value: "anthropic_bedrock", label: "AWS Bedrock (Claude)" },
  { value: "anthropic_vertex", label: "GCP Vertex AI (Claude)" },
  { value: "openai_direct", label: "OpenAI (direct)" },
  { value: "azure_openai", label: "Azure OpenAI" },
];

function LLMPanel() {
  const q = useLLMSettings();
  const mut = usePutLLMSettings();
  const [form, setForm] = useState<LLMSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) return <PanelLoading error={q.error} />;

  return (
    <Card>
      <CardHeader>
        <CardTitle>LLM provider</CardTitle>
        <CardDescription>
          Provider-specific credentials live in process env (Anthropic
          API key, AWS/GCP/Azure creds) for now and move into this panel
          in a follow-up. Model strings are provider-native.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Field label="Provider">
          <Select
            aria-label="LLM provider"
            title="LLM provider"
            value={form.provider}
            onChange={(e) =>
              setForm({ ...form, provider: e.target.value as LLMProvider })
            }
          >
            {LLM_PROVIDERS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </Select>
        </Field>
        <Field
          label="Model"
          help="Direct Anthropic: claude-opus-4-6. Bedrock: anthropic.claude-opus-4-…-v1:0. Vertex: claude-opus-4-6@2025… OpenAI: gpt-5. Azure: your deployment name."
        >
          <Input
            value={form.model}
            onChange={(e) => setForm({ ...form, model: e.target.value })}
          />
        </Field>
        <SaveBar
          mutation={mut}
          onClick={() =>
            mut.mutate(form, {
              onSuccess: () => toast.success("LLM settings saved"),
            })
          }
        />
      </CardContent>
    </Card>
  );
}

// --- Environment panel -------------------------------------------------------
//
// The in-app ".env" replacement: a typed allowlist, not a raw editor. The
// Anthropic key section only renders in local (desktop) mode — a server
// deploy's key comes from real process env / container secrets, and this
// panel's backend 404s there on purpose (src/api/admin/environment.py).

/** Bring back the Getting Started checklist.
 *
 *  The card auto-closes once setup is complete and can also be dismissed by
 *  hand. Both were one-way doors — the state is per-browser localStorage the
 *  server never sees, so a user who dismissed it had no route back to the one
 *  screen that explains where documents go. This is that route.
 */
function GettingStartedReset() {
  const [reopened, setReopened] = useState(false);
  return (
    <Card>
      <CardHeader>
        <CardTitle>Getting started checklist</CardTitle>
        <CardDescription>
          The setup checklist on the studies screen. It closes itself once
          everything required is done, and can be dismissed at any time.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <p className="text-sm text-muted-foreground">
          Reopening it shows the checklist again in this browser, including the
          note about which uploads go where. It is a display preference — no
          setup state is changed.
        </p>
        <Button
          variant="outline"
          onClick={() => {
            reopenGettingStarted();
            setReopened(true);
            toast.success("The checklist will show again on the studies screen.");
          }}
        >
          {reopened ? "Reopened" : "Show it again"}
        </Button>
      </CardContent>
    </Card>
  );
}

function EnvironmentPanel() {
  const q = useEnvironment();
  const putKey = usePutAnthropicKey();
  const putOffline = usePutOffline();
  const putFlags = usePutEnvironmentFlags();
  const [keyInput, setKeyInput] = useState("");

  if (q.isLoading || !q.data) return <PanelLoading error={q.error} />;
  const env = q.data;

  return (
    <div className="space-y-4">
      <GettingStartedReset />
      {env.local_mode ? (
        <Card>
          <CardHeader>
            <CardTitle>Anthropic API key</CardTitle>
            <CardDescription>
              Changeable here after first run — the setup screen only asks
              once. Stored on this Mac, never bundled in the app.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="text-sm">
              Status:{" "}
              {env.has_anthropic_key ? (
                <span className="font-medium text-success">key set</span>
              ) : env.offline ? (
                <span className="font-medium text-muted-foreground">
                  offline mode
                </span>
              ) : (
                <span className="font-medium text-destructive">
                  not configured
                </span>
              )}
            </div>
            <Field label="New Anthropic API key" help="Starts with sk-ant-…">
              <Input
                type="password"
                placeholder="sk-ant-…"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
              />
            </Field>
            <div className="flex items-center justify-end gap-3">
              <Button
                variant="outline"
                disabled={putOffline.isPending}
                onClick={() =>
                  putOffline.mutate(undefined, {
                    onSuccess: () => toast.success("Switched to offline mode"),
                    onError: (err) => toast.error(String(err)),
                  })
                }
              >
                Run offline instead
              </Button>
              <Button
                disabled={!keyInput || putKey.isPending}
                onClick={() =>
                  putKey.mutate(keyInput, {
                    onSuccess: () => {
                      toast.success("Anthropic key saved");
                      setKeyInput("");
                    },
                    onError: (err) => toast.error(String(err)),
                  })
                }
              >
                {putKey.isPending ? "Saving…" : "Save key"}
              </Button>
            </div>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardHeader>
          <CardTitle>Feature flags</CardTitle>
          <CardDescription>
            Previously env-only; now editable here and applied on next
            launch.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="flex items-center justify-between gap-4">
            <div>
              <Label htmlFor="brand-admin-toggle">
                Institution branding wizard
              </Label>
              <p className="text-xs text-muted-foreground">
                Enables /admin/brand. Takes effect on next launch.
              </p>
            </div>
            <input
              id="brand-admin-toggle"
              type="checkbox"
              className="h-4 w-4"
              checked={env.brand_admin_enabled}
              disabled={putFlags.isPending}
              onChange={(e) =>
                putFlags.mutate(
                  { brand_admin_enabled: e.target.checked },
                  {
                    onSuccess: () =>
                      toast.success("Saved — takes effect on next launch"),
                    onError: (err) => toast.error(String(err)),
                  },
                )
              }
            />
          </div>
        </CardContent>
      </Card>
    </div>
  );
}

// --- Retention panel -------------------------------------------------------

/** Dictation and the steer cap — the two analyst-feedback settings.
 *
 *  Neither was reachable before. `dictation_enabled` defaults off, which is
 *  the right default (SME ask 5.2 Q3), but with no control it was off
 *  permanently — an installed speech pack could never be used. And ask 4.1
 *  settled on a cap of 5 "that the institution can reverse and make unlimited
 *  in the admin panel"; the cap shipped and the panel did not.
 */
function FeedbackPanel() {
  const q = useFeedbackSettings();
  const mut = usePutFeedbackSettings();
  const [form, setForm] = useState<FeedbackSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) return <PanelLoading error={q.error} />;

  return (
    <div className="space-y-4">
    <Card>
      <CardHeader>
        <CardTitle>Analyst feedback</CardTitle>
        <CardDescription>
          Dictation, and how many times an analyst may send a check back to the
          model.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-2">
          <label className="flex items-center gap-2 text-sm font-medium">
            <input
              type="checkbox"
              checked={form.dictation_enabled}
              onChange={(e) =>
                setForm({ ...form, dictation_enabled: e.target.checked })
              }
            />
            Enable dictation
          </label>
          <p className="text-xs text-muted-foreground">
            Off by default. Turning it on shows a microphone on the feedback
            box; it does nothing until the speech-to-text component is
            installed (Content → Components). Audio is transcribed on this
            machine and never written to disk.
          </p>
        </div>

        <div className="space-y-2">
          <label className="text-sm font-medium" htmlFor="steer-cap">
            Steer rounds per check
          </label>
          <input
            id="steer-cap"
            type="number"
            min={0}
            max={5}
            value={form.max_steer_rounds}
            onChange={(e) =>
              setForm({ ...form, max_steer_rounds: Number(e.target.value) })
            }
            className="h-9 w-24 rounded-md border border-border bg-background px-2 text-sm"
          />
          <p className="text-xs text-muted-foreground">
            How many times an analyst may correct the model on one check before
            the disagreement has to be recorded as a decision instead.{" "}
            <b>0 means unlimited.</b> Every round is stored either way, so an
            uncapped loop is visible rather than invisible.
          </p>
        </div>

        <Button
          disabled={mut.isPending}
          onClick={() =>
            mut.mutate(form, {
              onSuccess: () => toast.success("Feedback settings saved."),
              onError: (err) =>
                toast.error(err instanceof Error ? err.message : "Save failed"),
            })
          }
        >
          {mut.isPending ? "Saving…" : "Save"}
        </Button>
      </CardContent>
    </Card>
    <LearningSwitchPanel />
    </div>
  );
}

/** Whether analyst corrections are collected as calibration candidates.
 *
 *  Off by default. SME ask 4.2 (2026-08-15) declined the learning loop and it
 *  was hard-gated off in source; the SME reversed that on 2026-09-14 through
 *  the product owner ("this should affect the BEHAVIOR of the system. They
 *  need an easy way to see what was done and how it will be integrated").
 *  This switch only decides whether corrections are collected. What is taught
 *  is decided one candidate at a time on Content → Calibration, by an IRB
 *  Review admin, who sees the exact prompt text before approving.
 */
function LearningSwitchPanel() {
  const q = useLearningSettings();
  const mut = usePutLearningSettings();
  const [form, setForm] = useState<LearningSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) return <PanelLoading error={q.error} />;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Learn from analyst corrections</CardTitle>
        <CardDescription>
          Whether an analyst's rewrite of a finding, or a steer that re-ran a
          check, is queued for an administrator to consider as a calibration
          example.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-2">
          <label className="flex items-center gap-2 text-sm font-medium">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
            />
            Learn from analyst corrections
          </label>
          <p className="text-xs text-muted-foreground">
            Off by default. Turning it on collects corrections into the queue
            on Content → Calibration; nothing reaches the model until an
            administrator approves a correction there, having read the exact
            text the check will be given, and publishes it. Corrections are
            de-identified on the way in, and a correction that cannot be
            verified clean is refused rather than queued. Turning it off again
            stops collection and leaves what was published in place.
          </p>
        </div>
        <Button
          disabled={mut.isPending}
          onClick={() =>
            mut.mutate(form, {
              onSuccess: () =>
                toast.success(
                  form.enabled
                    ? "Corrections will now be queued for review."
                    : "Corrections are no longer collected.",
                ),
              onError: (err) =>
                toast.error(err instanceof Error ? err.message : "Save failed"),
            })
          }
        >
          {mut.isPending ? "Saving…" : "Save"}
        </Button>
      </CardContent>
    </Card>
  );
}

function RetentionPanel() {
  const q = useRetentionSettings();
  const mut = usePutRetentionSettings();
  const sweep = useRunRetentionSweep();
  const [form, setForm] = useState<RetentionSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) return <PanelLoading error={q.error} />;

  return (
    <Card>
      <CardHeader>
        <CardTitle>Retention</CardTitle>
        <CardDescription>
          Sweeper deletes blob storage objects past the window and writes
          a tombstone on the owning DB row. Floor is 1095 days (3 years)
          per regulatory hygiene; the server rejects shorter windows.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Field
          label="Originals (days)"
          help="Applies to uploaded PDFs, parsed JSON, deidentified JSON."
        >
          <Input
            type="number"
            min={1095}
            value={form.originals_days}
            onChange={(e) =>
              setForm({
                ...form,
                originals_days: Number(e.target.value) || form.originals_days,
              })
            }
          />
        </Field>
        <Field label="LLM call transcripts (days)">
          <Input
            type="number"
            min={1095}
            value={form.llm_blobs_days}
            onChange={(e) =>
              setForm({
                ...form,
                llm_blobs_days:
                  Number(e.target.value) || form.llm_blobs_days,
              })
            }
          />
        </Field>
        <Field
          label="Sweep schedule (UTC cron)"
          help="When the retention sweeper runs. Default: 03:00 daily."
        >
          <Input
            value={form.sweep_cron}
            placeholder="0 3 * * *"
            onChange={(e) => setForm({ ...form, sweep_cron: e.target.value })}
          />
        </Field>
        <SaveBar
          mutation={mut}
          onClick={() =>
            mut.mutate(form, {
              onSuccess: () => toast.success("Retention settings saved"),
              onError: (err) => toast.error(String(err)),
            })
          }
        />
        <div className="flex items-center justify-between gap-3 border-t border-border pt-4">
          <div className="text-xs text-muted-foreground">
            Run the sweeper now to purge past-window blobs and tombstone
            their rows. Idempotent.
          </div>
          <Button
            variant="outline"
            size="sm"
            disabled={sweep.isPending}
            onClick={() =>
              sweep.mutate(undefined, {
                onSuccess: (r) =>
                  toast.success(
                    `Swept: ${r.documents_purged} documents, ${r.llm_calls_purged} LLM calls`,
                  ),
                onError: (err) => toast.error(String(err)),
              })
            }
          >
            {sweep.isPending ? "Sweeping…" : "Run sweep now"}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

// --- Signal panel ----------------------------------------------------------

function SignalPanel() {
  const q = useTelemetrySettings();
  const toggleMut = usePutTelemetryExportEnabled();
  const consentMut = usePostSignalConsent();

  const [consentedBy, setConsentedBy] = useState("");
  const [clauseVersion, setClauseVersion] = useState("");
  const [exportError, setExportError] = useState<string | null>(null);
  const [exportPending, setExportPending] = useState(false);

  if (q.isLoading || !q.data) return <PanelLoading error={q.error} />;

  const cfg = q.data;
  const consentRecorded = cfg.data_rights_consent;

  async function handleDownload() {
    setExportError(null);
    setExportPending(true);
    try {
      const res = await fetch("/api/admin/signal/export");
      if (res.status === 409) {
        const body = await res.json().catch(() => ({}));
        setExportError(
          (body as { detail?: string }).detail ??
            "Export not available (409 Conflict).",
        );
        return;
      }
      if (!res.ok) {
        setExportError(`Export failed: ${res.status} ${res.statusText}`);
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      const today = new Date().toISOString().slice(0, 10);
      anchor.href = url;
      anchor.download = `signal-bundle-${today}.json`;
      document.body.appendChild(anchor);
      anchor.click();
      document.body.removeChild(anchor);
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(String(err));
    } finally {
      setExportPending(false);
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Signal</CardTitle>
        <CardDescription>
          The signal bundle is content-free — it contains counts and rates
          keyed to rule IDs. It never includes protocol text, PHI, submission
          narratives, or individual determinations (outcome counts are
          aggregated per rule ID only).
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-6">

        {/* Status card */}
        <section className="rounded-md border border-border p-4 space-y-2 text-sm">
          <h3 className="font-medium">Status</h3>
          <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-muted-foreground">
            <span>Export enabled</span>
            <span className={cfg.export_enabled ? "text-success font-medium" : ""}>
              {cfg.export_enabled ? "Yes" : "No"}
            </span>
            <span>Data-rights consent</span>
            <span className={consentRecorded ? "text-success font-medium" : ""}>
              {consentRecorded ? "Recorded" : "Not recorded"}
            </span>
            {consentRecorded && (
              <>
                <span>Consent recorded by</span>
                <span>{cfg.consent_recorded_by ?? "—"}</span>
                <span>Consent recorded at</span>
                <span>
                  {cfg.consent_recorded_at
                    ? new Date(cfg.consent_recorded_at).toLocaleString()
                    : "—"}
                </span>
                <span>Clause version</span>
                <span>{cfg.consent_clause_version ?? "—"}</span>
              </>
            )}
            <span>Instance ID</span>
            <span className="font-mono text-xs">{cfg.instance_id ?? "—"}</span>
          </div>
        </section>

        {/* Export toggle */}
        <section className="space-y-1">
          <div className="flex items-center justify-between gap-4">
            <div>
              <Label htmlFor="signal-export-toggle">Enable export</Label>
              <p className="text-xs text-muted-foreground">
                Allow the operator to download the signal bundle. Requires
                data-rights consent to be recorded before a download is
                permitted.
              </p>
            </div>
            <input
              id="signal-export-toggle"
              type="checkbox"
              className="h-4 w-4"
              checked={cfg.export_enabled}
              disabled={toggleMut.isPending}
              onChange={(e) =>
                toggleMut.mutate(e.target.checked, {
                  onSuccess: () =>
                    toast.success(
                      e.target.checked
                        ? "Export enabled"
                        : "Export disabled",
                    ),
                  onError: (err) => toast.error(String(err)),
                })
              }
            />
          </div>
        </section>

        {/* Consent form */}
        <section className="space-y-3 border-t border-border pt-4">
          <h3 className="font-medium text-sm">Data-rights consent</h3>
          {consentRecorded ? (
            <p className="text-sm text-muted-foreground">
              Consent was recorded by{" "}
              <span className="font-medium text-foreground">
                {cfg.consent_recorded_by}
              </span>{" "}
              on{" "}
              {cfg.consent_recorded_at
                ? new Date(cfg.consent_recorded_at).toLocaleString()
                : "—"}{" "}
              (clause: {cfg.consent_clause_version ?? "—"}).
            </p>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-muted-foreground">
                Record the name of the person accepting the data-sharing
                clause and the clause version identifier from your data
                agreement. This creates a permanent audit-log entry.
              </p>
              <Field label="Consented by (full name or employee ID)">
                <Input
                  value={consentedBy}
                  placeholder="J. Smith"
                  onChange={(e) => setConsentedBy(e.target.value)}
                />
              </Field>
              <Field label="Clause version">
                <Input
                  value={clauseVersion}
                  placeholder="v1.0"
                  onChange={(e) => setClauseVersion(e.target.value)}
                />
              </Field>
              <div className="flex items-center justify-end gap-3">
                {consentMut.error ? (
                  <span className="text-xs text-destructive">
                    {String(consentMut.error)}
                  </span>
                ) : null}
                <Button
                  disabled={
                    consentMut.isPending ||
                    consentedBy.trim().length === 0 ||
                    clauseVersion.trim().length === 0
                  }
                  onClick={() =>
                    consentMut.mutate(
                      {
                        consented_by: consentedBy.trim(),
                        clause_version: clauseVersion.trim(),
                      },
                      {
                        onSuccess: () => {
                          toast.success("Consent recorded");
                          setConsentedBy("");
                          setClauseVersion("");
                        },
                        onError: (err) => toast.error(String(err)),
                      },
                    )
                  }
                >
                  {consentMut.isPending ? "Recording…" : "Record consent"}
                </Button>
              </div>
            </div>
          )}
        </section>

        {/* Download */}
        <section className="border-t border-border pt-4 space-y-2">
          <div className="flex items-center justify-between gap-4">
            <div>
              <p className="text-sm font-medium">Download signal bundle</p>
              <p className="text-xs text-muted-foreground">
                Counts and rates keyed to rule IDs — never protocol text,
                PHI, or individual determinations. Requires export enabled
                and data-rights consent.
              </p>
            </div>
            <Button
              variant="outline"
              disabled={exportPending}
              onClick={handleDownload}
            >
              {exportPending ? "Preparing…" : "Download signal bundle"}
            </Button>
          </div>
          {exportError ? (
            <p className="text-xs text-destructive">{exportError}</p>
          ) : null}
        </section>

      </CardContent>
    </Card>
  );
}

// --- Shared helpers --------------------------------------------------------

// --- Components (ML packs) panel -------------------------------------------

function fmtPackSize(bytes: number): string {
  if (!bytes) return "—";
  const mb = bytes / (1024 * 1024);
  return mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`;
}

// Every archive form the installer accepts. See the note at the <input> below
// for why the MIME entries are the load-bearing ones on macOS.
export const PACK_FILE_ACCEPT = [
  ".tar.gz",
  ".tgz",
  ".tar",
  ".zip",
  "application/gzip", // → org.gnu.gnu-zip-archive  (.tar.gz, .tgz, .gz)
  "application/x-tar", // → public.tar-archive       (.tar)
  "application/zip", // → public.zip-archive       (.zip)
].join(",");

const PACK_STATUS_TONE: Record<string, string> = {
  installed: "bg-success/10 text-success",
  downloading: "bg-warning/10 text-warning",
  error: "bg-destructive/10 text-destructive",
  available: "bg-muted text-muted-foreground",
};

function ComponentsPanel() {
  const packs = useMlPacks();
  const install = useInstallPack();
  const installFile = useInstallPackFile();
  const remove = useRemovePack();
  const fileRefs = useRef<Record<string, HTMLInputElement | null>>({});

  if (packs.isLoading) return <PanelLoading error={packs.error} />;
  const list = packs.data ?? [];

  return (
    <Card>
      <CardHeader>
        <CardTitle>Components (ML packs)</CardTitle>
        <CardDescription>
          Optional heavy ML components install on demand, outside the app
          bundle. Download from the catalog, or install a pack file you already
          have (the offline path). Installs persist per institution.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {list.length === 0 && (
          <p className="text-sm text-muted-foreground">No packs in the catalog.</p>
        )}
        {list.map((p) => (
          <div key={p.id} className="rounded-md border border-border p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="max-w-xl">
                <div className="flex items-center gap-2">
                  <span className="font-medium">{p.name}</span>
                  <span
                    className={cn(
                      "rounded-full px-2 py-0.5 text-xs font-medium",
                      PACK_STATUS_TONE[p.status] ?? PACK_STATUS_TONE.available,
                    )}
                  >
                    {p.status}
                  </span>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{p.description}</p>
                <p className="mt-1 text-xs text-muted-foreground">
                  v{p.version} · {fmtPackSize(p.size_bytes)} · {p.kind}
                </p>
                {p.error && (
                  <p className="mt-1 text-xs text-destructive">{p.error}</p>
                )}
                {!p.installed && !p.url_installable && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    Not published for download yet — this pack has no pinned
                    checksum in the catalog, so it can only be installed from a
                    pack file you build or receive. Accepts .tar.gz, .tgz, .tar
                    or .zip whose root holds{" "}
                    <code className="font-mono">{p.import_check || "the pack contents"}</code>.
                  </p>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {p.installed ? (
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={remove.isPending}
                    onClick={() =>
                      remove.mutate(p.id, {
                        onSuccess: () => toast.success(`${p.name} removed`),
                        onError: (e) => toast.error(String(e)),
                      })
                    }
                  >
                    Remove
                  </Button>
                ) : (
                  <>
                    <Button
                      size="sm"
                      title={
                        p.url_installable
                          ? undefined
                          : "Download requires a pinned checksum — use Install from file"
                      }
                      disabled={
                        p.status === "downloading" ||
                        install.isPending ||
                        !p.url_installable
                      }
                      onClick={() =>
                        install.mutate(p.id, {
                          onSuccess: () => toast.success(`Downloading ${p.name}…`),
                          onError: (e) => toast.error(String(e)),
                        })
                      }
                    >
                      {p.status === "downloading"
                        ? // A pack is hundreds of MB; a bare "Downloading…"
                          // reads as hung, so show percent when we have it.
                          p.progress === null
                          ? "Downloading…"
                          : `Downloading… ${p.progress}%`
                        : "Download"}
                    </Button>
                    <input
                      ref={(el) => {
                        fileRefs.current[p.id] = el;
                      }}
                      type="file"
                      // macOS only honours the MIME entries here: the desktop
                      // app's WKWebView open panel receives them via
                      // _acceptedMIMETypes() and maps each to a UTI, silently
                      // dropping the bare extensions. Without application/x-tar
                      // and application/zip, a plain .tar or a Finder-compressed
                      // .zip is greyed out and cannot be picked at all. The
                      // extensions stay for non-Mac browsers.
                      accept={PACK_FILE_ACCEPT}
                      className="hidden"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (!file) return;
                        installFile.mutate(
                          { packId: p.id, file },
                          {
                            onSuccess: () =>
                              toast.success(`Installed ${p.name} from file`),
                            onError: (err) => toast.error(String(err)),
                          },
                        );
                        e.target.value = "";
                      }}
                    />
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={installFile.isPending}
                      onClick={() => fileRefs.current[p.id]?.click()}
                    >
                      Install from file…
                    </Button>
                  </>
                )}
              </div>
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}

function Field({
  label,
  help,
  children,
}: {
  label: string;
  help?: string;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-1">
      <Label>{label}</Label>
      {children}
      {help ? (
        <p className="text-xs text-muted-foreground">{help}</p>
      ) : null}
    </div>
  );
}

function SaveBar({
  mutation,
  onClick,
}: {
  mutation: { isPending: boolean; error: unknown };
  onClick: () => void;
}) {
  return (
    <div className="flex items-center justify-end gap-3 pt-2">
      {mutation.error ? (
        <span className="text-xs text-destructive">
          {String(mutation.error)}
        </span>
      ) : null}
      <Button onClick={onClick} disabled={mutation.isPending}>
        {mutation.isPending ? "Saving…" : "Save"}
      </Button>
    </div>
  );
}

function PanelLoading({ error }: { error: unknown }) {
  return (
    <Card>
      <CardContent className="p-6 text-sm text-muted-foreground">
        {error ? (
          <span className="text-destructive">{String(error)}</span>
        ) : (
          "Loading…"
        )}
      </CardContent>
    </Card>
  );
}
