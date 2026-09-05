/**
 * Two things this file proves that nothing else did:
 *
 * 1. Nav is genuinely server data — `GET /api/modules`, which answers with the
 *    modules that are BOTH switched on and enterable by this caller — and not
 *    a list the frontend keeps. It used to be built from `module_roles`
 *    against a `MODULE_ROUTES` map here, which knew nothing about entitlement
 *    and so offered links to disabled modules; these tests were rewritten with
 *    that change, and now stub the endpoint rather than injecting a route map.
 * 2. The elevation banner is actually mounted where "every page" requires
 *    it — through `AppShell`, for an elevated caller — and does NOT appear
 *    for an ordinary one. `ElevatedBanner.test.tsx` only proved the pure
 *    renderer; an implementation that never mounted it, or that broke
 *    `useActiveGrant`, would still pass every test that existed before
 *    this file.
 */
import type { ReactNode } from "react";
import { renderHook, screen, waitFor } from "@testing-library/react";
import { QueryClientProvider, QueryClient } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AppShell, useNav } from "../AppShell";
import { renderWithProviders } from "@/test/utils";
import type { CurrentUser, VendorGrant } from "@/api/admin";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={client}>
      <MemoryRouter>{children}</MemoryRouter>
    </QueryClientProvider>
  );
}

/** What `GET /api/modules` answers for an install running both modules. */
const BOTH_MODULES = [
  {
    id: "irb_review",
    display_name: "IRB Review",
    nav: [{ label: "IRB Review", path: "/studies" }],
  },
  { id: "consent", display_name: "Consent", nav: [{ label: "Consent", path: "/consent" }] },
];

const ONLY_IRB = [BOTH_MODULES[0]];

function baseUser(overrides: Partial<CurrentUser> = {}): CurrentUser {
  return {
    id: "u1",
    subject_id: "test:u1",
    email: "analyst@example.test",
    display_name: null,
    institution: null,
    module_roles: {},
    is_system_admin: false,
    is_super_admin: false,
    ...overrides,
  };
}

/** Routes a request to canned JSON by the last path segment (or a whole
 *  suffix for the module-role endpoints, which share `/users`/`/grants`
 *  tails with other admin routes only this file's tests exercise). */
function mockFetchRoutes(routes: Record<string, unknown>) {
  const fn = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://test.local");
    const path = url.pathname;
    for (const [suffix, body] of Object.entries(routes)) {
      if (path.endsWith(suffix)) {
        return new Response(JSON.stringify(body), { status: 200 });
      }
    }
    throw new Error(`unstubbed route in AppShell test: ${path}`);
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

const APP_INFO = { corpus_version: "2026-08-01", corpus_pinned_at: "2026-08-01" };

describe("useNav", () => {
  afterEach(() => vi.restoreAllMocks());

  it("lists exactly what the server says this caller may enter", async () => {
    // The server has already applied both facts — entitlement and this
    // caller's roles — so the hook renders the answer rather than recomputing
    // it from `module_roles`.
    //
    // Mutation: derive the list from `data.module_roles` again. This caller's
    // roles say `irb_review` only, so Consent would vanish even though the
    // server offered it.
    mockFetchRoutes({
      "/api/modules": BOTH_MODULES,
      "/auth/me": baseUser({ module_roles: { irb_review: "analyst" } }),
    });
    const { result } = renderHook(() => useNav(), { wrapper });

    await waitFor(() => expect(result.current.map((i) => i.label)).toContain("Consent"));
    expect(result.current.map((i) => i.label)).toContain("IRB Review");
  });

  it("does not list a module the server withheld, even one the caller holds a role in", async () => {
    // The property the old client-side map could not have: a role may be held
    // in a module the institution switched off, and `app.py` mounts nothing
    // for it — so a nav item would be a link to a 404.
    //
    // Mutation: fall back to `module_roles` when `/api/modules` is empty or
    // still loading. Consent reappears and this fails.
    mockFetchRoutes({
      "/api/modules": ONLY_IRB,
      "/auth/me": baseUser({ module_roles: { irb_review: "analyst", consent: "analyst" } }),
    });
    const { result } = renderHook(() => useNav(), { wrapper });

    await waitFor(() => expect(result.current.map((i) => i.label)).toContain("IRB Review"));
    expect(result.current.map((i) => i.label)).not.toContain("Consent");
  });

  it("lists every module a system admin may enter, holding no module role", async () => {
    // The waterfall, decided server-side by `AuthUser.has_module` — which is
    // the point of moving nav there. A system administrator's `module_roles`
    // is empty and they reach every module anyway.
    mockFetchRoutes({
      "/api/modules": BOTH_MODULES,
      "/auth/me": baseUser({ module_roles: {}, is_system_admin: true }),
    });
    const { result } = renderHook(() => useNav(), { wrapper });

    await waitFor(() => {
      const labels = result.current.map((i) => i.label);
      expect(labels).toContain("IRB Review");
      expect(labels).toContain("Consent");
    });
  });

  it("shows no module destinations at all while /auth/me is unresolved", async () => {
    // Fail-closed: no session, no destinations — not even ones the modules
    // endpoint might have answered from a warm cache.
    mockFetchRoutes({ "/api/modules": BOTH_MODULES });
    const { result } = renderHook(() => useNav(), { wrapper });

    await waitFor(() => expect(result.current).toEqual([]));
  });
});

describe("AppShell", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows IRB Review (and no Administration) for an ordinary irb_review caller, against the real route map", async () => {
    mockFetchRoutes({
      "/api/modules": ONLY_IRB,
      "/auth/me": baseUser({ module_roles: { irb_review: "analyst" } }),
      "/app-info": APP_INFO,
    });
    renderWithProviders(<AppShell />);

    await waitFor(() =>
      expect(screen.getAllByRole("link", { name: "IRB Review" }).length).toBeGreaterThan(0),
    );
    expect(screen.queryByRole("link", { name: "Administration" })).not.toBeInTheDocument();
  });

  it("shows no IRB Review link when the server offers none — proof this is not the old hardcoded pair", async () => {
    mockFetchRoutes({
      // The server returns nothing for this caller: no role, or the module is
      // switched off. The pre-fix `NAV` constant would have shown "Studies"
      // regardless of either.
      "/api/modules": [],
      "/auth/me": baseUser({ module_roles: {} }),
      "/app-info": APP_INFO,
    });
    renderWithProviders(<AppShell />);

    await waitFor(() =>
      expect(screen.getAllByRole("link", { name: "Documentation" }).length).toBeGreaterThan(0),
    );
    expect(screen.queryByRole("link", { name: "IRB Review" })).not.toBeInTheDocument();
  });

  it("offers Administration to a module admin who is not a system admin", async () => {
    // The panel door is `isAnyModuleAdmin`, not the system tier: a module
    // admin still has the Users screen and their own module's tabs inside.
    //
    // Mutation: gate the link on `isSystemAdmin` instead. The link goes.
    mockFetchRoutes({
      "/api/modules": ONLY_IRB,
      "/auth/me": baseUser({
        module_roles: { irb_review: "admin" },
        is_system_admin: false,
      }),
      "/app-info": APP_INFO,
    });
    renderWithProviders(<AppShell />);

    await waitFor(() =>
      expect(
        screen.getAllByRole("link", { name: "Administration" }).length,
      ).toBeGreaterThan(0),
    );
  });

  it("offers Administration to a system admin holding no module role at all", async () => {
    // And the tier alone is enough. Mutation: revert the link's gate to the
    // old `ADMIN in module_roles.values()` derivation — this caller has no
    // module roles, so the link disappears.
    mockFetchRoutes({
      "/api/modules": BOTH_MODULES,
      "/auth/me": baseUser({ module_roles: {}, is_system_admin: true }),
      "/app-info": APP_INFO,
    });
    renderWithProviders(<AppShell />);

    await waitFor(() =>
      expect(
        screen.getAllByRole("link", { name: "Administration" }).length,
      ).toBeGreaterThan(0),
    );
  });

  it("mounts the elevation banner for a caller with a live grant", async () => {
    const grant: VendorGrant = {
      id: "g1",
      user_id: "u1",
      granted_by: "u2",
      // Deliberately null on THIS grant: it stands for a row written before
      // migration 0031, and the users-list fallback is what has to answer.
      granted_by_name: null,
      reason: "investigating a defect",
      granted_at: "2026-09-01T00:00:00Z",
      expires_at: "2026-09-04T17:00:00Z",
      revoked_at: null,
      active: true,
    };
    mockFetchRoutes({
      "/auth/me": baseUser({
        module_roles: { irb_review: "admin" },
        // `useActiveGrant` only fetches the grants list for a SYSTEM admin
        // now — `GET /vendor/grants` moved behind `require_system_admin`, so
        // asking as a module admin would 403 on every render.
        is_system_admin: true,
        is_super_admin: true,
      }),
      "/api/modules": ONLY_IRB,
      "/app-info": APP_INFO,
      "/vendor/grants": [grant],
      "/admin/users": [
        { id: "u2", email: "dr.chen@uni.test", display_name: null, institution: null, role: "admin", created_at: "2026-09-01T00:00:00Z", last_login_at: null },
      ],
    });
    renderWithProviders(<AppShell />);

    const banner = await screen.findByRole("status");
    expect(banner).toHaveTextContent("dr.chen@uni.test");
    expect(banner).toHaveTextContent(/expires/i);
  });

  it("names the granter from the grant's own snapshot, not the users list", async () => {
    // Mutation: drop the `mine.granted_by_name` branch from `useActiveGrant`
    // — the banner falls back to the users list, which here does not contain
    // u2 at all (that account is gone), and shows nothing.
    const grant: VendorGrant = {
      id: "g1",
      user_id: "u1",
      granted_by: "u2",
      granted_by_name: "Dr. Chen",
      reason: "investigating a defect",
      granted_at: "2026-09-01T00:00:00Z",
      expires_at: "2026-09-04T17:00:00Z",
      revoked_at: null,
      active: true,
    };
    mockFetchRoutes({
      "/auth/me": baseUser({
        module_roles: { irb_review: "admin" },
        is_system_admin: true,
        is_super_admin: true,
      }),
      "/app-info": APP_INFO,
      "/vendor/grants": [grant],
      "/admin/users": [],
    });
    renderWithProviders(<AppShell />);

    const banner = await screen.findByRole("status");
    expect(banner).toHaveTextContent("Dr. Chen");
  });

  it("shows no elevation banner for an ordinary, non-elevated caller", async () => {
    mockFetchRoutes({
      "/api/modules": ONLY_IRB,
      "/auth/me": baseUser({ module_roles: { irb_review: "analyst" } }),
      "/app-info": APP_INFO,
    });
    renderWithProviders(<AppShell />);

    await waitFor(() =>
      expect(screen.getAllByRole("link", { name: "IRB Review" }).length).toBeGreaterThan(0),
    );
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });
});
