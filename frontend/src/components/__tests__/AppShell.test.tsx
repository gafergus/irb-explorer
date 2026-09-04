/**
 * Two things this file proves that nothing else did:
 *
 * 1. Nav is genuinely driven by the caller's `module_roles`, not a fixed
 *    list — `useNav` (hook-level, with an injected routes map that covers
 *    Consent too, since Consent has no shipped page yet to assert a link
 *    against) and `AppShell` itself (render-level, against the real
 *    `MODULE_ROUTES`).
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

const SYNTHETIC_ROUTES = { irb_review: "/studies", consent: "/consent" };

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

  it("lists only the modules the caller actually holds a role in", async () => {
    mockFetchRoutes({ "/auth/me": baseUser({ module_roles: { irb_review: "analyst" } }) });
    const { result } = renderHook(() => useNav(SYNTHETIC_ROUTES), { wrapper });

    const labels = () => result.current.map((i) => i.label);
    await waitFor(() => expect(labels()).toContain("IRB Review"));
    expect(labels()).not.toContain("Consent");
  });

  it("lists every module with a console for a system admin who holds no module role", async () => {
    // The waterfall, in nav. A system administrator's `module_roles` is
    // empty and the server's `require_module_member` lets them into every
    // module anyway, so nav built from `module_roles` alone would show the
    // person who runs the install no consoles at all.
    //
    // Mutation: drop the third argument from `navItemsForModules` in
    // `useNav`, or make it read `moduleRoles` regardless. Both labels go.
    mockFetchRoutes({
      "/auth/me": baseUser({ module_roles: {}, is_system_admin: true }),
    });
    const { result } = renderHook(() => useNav(SYNTHETIC_ROUTES), { wrapper });

    await waitFor(() => {
      const labels = result.current.map((i) => i.label);
      expect(labels).toContain("IRB Review");
      expect(labels).toContain("Consent");
    });
  });

  it("does not list a module for a caller who is neither a member nor a system admin", async () => {
    // The other half, so "show everything" would not pass the test above.
    mockFetchRoutes({
      "/auth/me": baseUser({
        module_roles: { irb_review: "admin" },
        is_system_admin: false,
      }),
    });
    const { result } = renderHook(() => useNav(SYNTHETIC_ROUTES), { wrapper });

    await waitFor(() => expect(result.current.length).toBeGreaterThan(0));
    expect(result.current.map((i) => i.label)).not.toContain("Consent");
  });

  it("lists every module the caller holds a role in, when there is more than one", async () => {
    mockFetchRoutes({
      "/auth/me": baseUser({
        module_roles: { irb_review: "analyst", consent: "analyst" },
      }),
    });
    const { result } = renderHook(() => useNav(SYNTHETIC_ROUTES), { wrapper });

    await waitFor(() => {
      const labels = result.current.map((i) => i.label);
      expect(labels).toContain("IRB Review");
      expect(labels).toContain("Consent");
    });
  });
});

describe("AppShell", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows IRB Review (and no Administration) for an ordinary irb_review caller, against the real route map", async () => {
    mockFetchRoutes({
      "/auth/me": baseUser({ module_roles: { irb_review: "analyst" } }),
      "/app-info": APP_INFO,
    });
    renderWithProviders(<AppShell />);

    await waitFor(() =>
      expect(screen.getAllByRole("link", { name: "IRB Review" }).length).toBeGreaterThan(0),
    );
    expect(screen.queryByRole("link", { name: "Administration" })).not.toBeInTheDocument();
  });

  it("shows no IRB Review link for a caller who holds no role in it — proof this is not the old hardcoded pair", async () => {
    mockFetchRoutes({
      // No `irb_review` in module_roles at all — the pre-fix `NAV` constant
      // would have shown "Studies" regardless of this.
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
