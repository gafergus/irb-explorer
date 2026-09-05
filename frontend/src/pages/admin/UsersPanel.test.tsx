/** Task 12b: the Users panel's per-module grant/revoke controls.
 *
 * Task 10 built the backend (`PUT`/`DELETE
 * /api/admin/users/{id}/modules/{module}`, refusing with 409 when a change
 * would leave a module with no administrator) with no screen calling it —
 * an admin could see only the retired "Legacy role" column, and could not
 * revoke anybody. These tests are about what made that true: real roles
 * have to render for BOTH modules (not just whichever one every test
 * happens to exercise), a grant/revoke has to call the right endpoint with
 * the right module and role (not a fixed one), a 409 has to reach the
 * screen — visibly, and staying there — as the server's own sentence, and
 * a successful change has to invalidate the current-user query too, so nav
 * cannot keep claiming access that was just revoked.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { AdminUser, SystemAdminRow } from "@/api/admin";
import { useModules } from "@/api/modules";
import { UsersPanel } from "./UsersPanel";

const ME = {
  id: "u-admin",
  subject_id: "s-admin",
  email: "admin@e.com",
  display_name: null,
  institution: null,
  module_roles: { irb_review: "admin" },
  is_super_admin: false,
};

function user(over: Partial<AdminUser> = {}): AdminUser {
  return {
    id: "u-alice",
    email: "alice@e.com",
    display_name: null,
    institution: "Test University",
    role: "user",
    created_at: "2026-01-01T00:00:00Z",
    last_login_at: null,
    module_roles: {},
    ...over,
  };
}

// Alice holds roles in BOTH modules, and they differ ("admin" vs
// "analyst") — a component that reads `module_roles.irb_review` for every
// column (hardcoding the module instead of using the one each `<td>` is
// actually rendering) would show the same value twice and every test
// touching only the IRB Review column would still pass.
const ALICE = user({
  id: "u-alice",
  email: "alice@e.com",
  module_roles: { irb_review: "admin", consent: "analyst" },
});
const BOB = user({
  id: "u-bob",
  email: "bob@e.com",
  module_roles: {},
});

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

/** A stub for `/api/auth/me` + `/api/admin/users` + the two grant/revoke
 *  routes. Users are mutated in place on a successful grant/revoke, the way
 *  the real backend's next `GET /api/admin/users` would reflect it — so a
 *  test can drive a change and then assert on what re-rendered, not only on
 *  what was requested. */
function mockUsersApi(initialUsers: AdminUser[]) {
  const users = initialUsers.map((u) => ({
    ...u,
    module_roles: { ...u.module_roles },
  }));
  const putCalls: { userId: string; module: string; role: string }[] = [];
  const deleteCalls: { userId: string; module: string }[] = [];
  let meCalls = 0;
  let navCalls = 0;
  let putFailure: { status: number; detail: string } | null = null;

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://test.local");
    const method = (init?.method ?? "GET").toUpperCase();

    if (method === "GET" && url.pathname === "/api/auth/me") {
      meCalls += 1;
      return jsonResponse(200, ME);
    }
    // Nav's source since it became server data (`@/api/modules`). Counted for
    // the same reason `/auth/me` is: a role change has to reach it.
    if (method === "GET" && url.pathname === "/api/modules") {
      navCalls += 1;
      return jsonResponse(200, []);
    }
    if (method === "GET" && url.pathname === "/api/admin/users") {
      return jsonResponse(200, users);
    }
    const m = url.pathname.match(/^\/api\/admin\/users\/([^/]+)\/modules\/([^/]+)$/);
    if (m) {
      const [, userId, module] = m;
      const target = users.find((u) => u.id === userId);
      if (!target) throw new Error(`no such user in stub: ${userId}`);

      if (method === "PUT") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { role: string };
        putCalls.push({ userId, module, role: body.role });
        if (putFailure) {
          return jsonResponse(putFailure.status, { detail: putFailure.detail });
        }
        target.module_roles = { ...target.module_roles, [module]: body.role };
        return jsonResponse(200, { user_id: userId, module, role: body.role });
      }
      if (method === "DELETE") {
        deleteCalls.push({ userId, module });
        const next = { ...target.module_roles };
        delete (next as Record<string, string>)[module];
        target.module_roles = next;
        return jsonResponse(200, { user_id: userId, module, role: null });
      }
    }
    throw new Error(`unstubbed route: ${method} ${url.pathname}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return {
    putCalls,
    deleteCalls,
    meCallCount: () => meCalls,
    navCallCount: () => navCalls,
    failNextPut: (status: number, detail: string) => {
      putFailure = { status, detail };
    },
  };
}

/** Holds the nav query the way `AppShell` does in the real app.
 *
 *  `invalidateQueries` only refetches a query something is observing, and
 *  `UsersPanel` on its own observes `["modules"]` never — so without a
 *  subscriber the invalidation is real and invisible. In the app the panel is
 *  always rendered inside `AppShell`, whose `useNav` holds exactly this query;
 *  this is that, and nothing else. */
function NavProbe() {
  useModules();
  return null;
}

function renderPanel({ withNav = false } = {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      {withNav && <NavProbe />}
      <UsersPanel />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("UsersPanel", () => {
  it("renders each user's real module role, per module, not just the legacy column", async () => {
    mockUsersApi([ALICE, BOB]);
    renderPanel();

    const aliceIrb = (await screen.findByRole("combobox", {
      name: /alice@e\.com role in IRB Review/i,
    })) as HTMLSelectElement;
    const aliceConsent = (await screen.findByRole("combobox", {
      name: /alice@e\.com role in Consent/i,
    })) as HTMLSelectElement;
    const bobIrb = (await screen.findByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    })) as HTMLSelectElement;
    const bobConsent = (await screen.findByRole("combobox", {
      name: /bob@e\.com role in Consent/i,
    })) as HTMLSelectElement;

    // Alice holds a DIFFERENT role in each module; Bob holds none in
    // either. A component that read `module_roles.irb_review` for every
    // column (hardcoding the module) would show "admin" in both of Alice's
    // selects instead of "admin" then "analyst" — this catches that
    // specifically, not just "some role rendered somewhere".
    expect(aliceIrb.value).toBe("admin");
    expect(aliceConsent.value).toBe("analyst");
    expect(bobIrb.value).toBe("");
    expect(bobConsent.value).toBe("");
  });

  it("grants a role in IRB Review via PUT naming the role actually picked", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    const bobIrb = await screen.findByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    });
    // Deliberately "analyst", not "admin" — an implementation that always
    // grants admin regardless of the option picked would pass a test that
    // only checked *a* PUT happened, but fails this one on the role value.
    fireEvent.change(bobIrb, { target: { value: "analyst" } });

    await waitFor(() => expect(api.putCalls).toHaveLength(1));
    expect(api.putCalls[0]).toEqual({
      userId: "u-bob",
      module: "irb_review",
      role: "analyst",
    });
  });

  it("grants a role in Consent via PUT — the module is not hardcoded to IRB Review", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    const bobConsent = await screen.findByRole("combobox", {
      name: /bob@e\.com role in Consent/i,
    });
    fireEvent.change(bobConsent, { target: { value: "admin" } });

    await waitFor(() => expect(api.putCalls).toHaveLength(1));
    // If `handleChange` (or the cell it's wired from) hardcoded
    // `module: "irb_review"`, this would fire the same PUT the IRB Review
    // test above expects instead of one naming Consent, and this
    // assertion would fail even though *a* PUT happened.
    expect(api.putCalls[0]).toEqual({
      userId: "u-bob",
      module: "consent",
      role: "admin",
    });
  });

  it("revokes IRB Review access via DELETE when set back to No access", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    const aliceIrb = await screen.findByRole("combobox", {
      name: /alice@e\.com role in IRB Review/i,
    });
    fireEvent.change(aliceIrb, { target: { value: "" } });

    await waitFor(() => expect(api.deleteCalls).toHaveLength(1));
    expect(api.deleteCalls[0]).toEqual({ userId: "u-alice", module: "irb_review" });
    // And not a PUT in disguise.
    expect(api.putCalls).toHaveLength(0);
  });

  it("revokes Consent access via DELETE — again, not the IRB Review module", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    const aliceConsent = await screen.findByRole("combobox", {
      name: /alice@e\.com role in Consent/i,
    });
    fireEvent.change(aliceConsent, { target: { value: "" } });

    await waitFor(() => expect(api.deleteCalls).toHaveLength(1));
    expect(api.deleteCalls[0]).toEqual({ userId: "u-alice", module: "consent" });
  });

  it("surfaces the server's own 409 explanation, visibly and persistently, in the alert region", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    api.failNextPut(409, "irb_review would be left with no administrator.");
    renderPanel();

    const bobIrb = (await screen.findByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    })) as HTMLSelectElement;
    fireEvent.change(bobIrb, { target: { value: "admin" } });

    // `findByRole("alert")` excludes hidden/off-screen nodes by default —
    // unlike `findByText`, which resolves on the text existing in the DOM
    // at all, regardless of whether a CSS/`hidden`-attribute trick keeps it
    // off screen. Querying by role is what actually proves an admin could
    // SEE this, not merely that the string is present somewhere in markup.
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(
      /irb_review would be left with no administrator\./,
    );

    // The refused change did not apply: Bob's select reverts to "No
    // access" — proof this isn't an optimistic update that shows the
    // picked value regardless of what the server actually did.
    await waitFor(() => expect(bobIrb.value).toBe(""));

    // Force enough REAL time to pass that a short-lived `setTimeout(() =>
    // setError(null), N)` clearing the alert a tick after it appeared would
    // already have fired. The revert-value `waitFor` above resolves almost
    // immediately (nothing in it is actually async once the mocked fetch
    // settles), so without this delay a "clear the alert 30ms later" bug
    // would go unnoticed — the assertion below would run before those 30ms
    // had elapsed and see the alert still there by accident, not by proof.
    await new Promise((resolve) => setTimeout(resolve, 100));

    // The explanation is STILL there after that wait — not a toast that
    // already faded, and not state a timer quietly cleared once the
    // immediate assertions above were satisfied. A UI has not "explained
    // the refusal" if the sentence is gone by the time an admin has
    // finished reading the screen.
    expect(screen.getByRole("alert")).toHaveTextContent(
      /irb_review would be left with no administrator\./,
    );
  });

  it("invalidates the current-user query on a successful change, so nav cannot lie", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    // Let the initial /auth/me fetch (mount-time, via useCurrentUser) settle
    // before counting — the assertion is about a SECOND fetch, triggered by
    // the mutation's invalidation, not the first one every render does.
    await screen.findByRole("combobox", { name: /bob@e\.com role in IRB Review/i });
    const before = api.meCallCount();

    const bobIrb = screen.getByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    });
    fireEvent.change(bobIrb, { target: { value: "analyst" } });

    await waitFor(() => expect(api.putCalls).toHaveLength(1));
    // A grant/revoke that invalidates only `["admin", "users"]` (as this
    // code did before this fix) would leave `meCallCount()` unchanged here
    // — the admin panel's own door (`isAnyModuleAdmin`) would keep reading
    // the stale `/auth/me` response until some unrelated refetch happened.
    await waitFor(() => expect(api.meCallCount()).toBeGreaterThan(before));
  });

  it("invalidates the module list too, since that is where nav comes from", async () => {
    // Nav moved off `module_roles` and onto `GET /api/modules`, so
    // invalidating `["auth", "me"]` alone stopped being enough: an admin who
    // revokes their own role in a module would keep that module's nav item —
    // a link the server now refuses — until an unrelated refetch.
    //
    // Mutation: drop the `MODULE_NAV_KEY` invalidation from either mutation in
    // `useAdmin.ts`. The test above still passes; this one fails.
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel({ withNav: true });

    await screen.findByRole("combobox", { name: /bob@e\.com role in IRB Review/i });
    await waitFor(() => expect(api.navCallCount()).toBeGreaterThan(0));
    const before = api.navCallCount();

    fireEvent.change(
      screen.getByRole("combobox", { name: /bob@e\.com role in IRB Review/i }),
      { target: { value: "analyst" } },
    );

    await waitFor(() => expect(api.putCalls).toHaveLength(1));
    await waitFor(() => expect(api.navCallCount()).toBeGreaterThan(before));
  });
});

/** The system-administrator column.
 *
 * Two things worth holding, and the second is the one a screenshot would
 * miss: the column must not be shown to a module admin at all. They DO reach
 * this screen (`require_any_module_admin`) and they do NOT reach
 * `/api/admin/system-admins` (`require_system_admin`), so a rendered
 * checkbox there would be a control that 403s — and `useSystemAdmins` would
 * fire a request that fails on every render.
 */
function mockSystemAdminApi(opts: { meIsSystemAdmin: boolean }) {
  const me = { ...ME, is_system_admin: opts.meIsSystemAdmin };
  const rows: SystemAdminRow[] = [
    {
      user_id: "u-admin",
      email: "admin@e.com",
      display_name: null,
      granted_by: null,
      granted_by_name: null,
      granted_at: "2026-01-01T00:00:00Z",
    },
  ];
  const calls: { method: string; path: string }[] = [];
  let deleteFailure: string | null = null;

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://test.local");
    const method = (init?.method ?? "GET").toUpperCase();
    calls.push({ method, path: url.pathname });

    if (url.pathname === "/api/auth/me") return jsonResponse(200, me);
    if (url.pathname === "/api/admin/users")
      return jsonResponse(200, [user({ id: "u-admin", email: "admin@e.com" }), ALICE]);
    if (url.pathname === "/api/admin/system-admins" && method === "GET")
      return jsonResponse(200, rows);
    const m = url.pathname.match(/^\/api\/admin\/system-admins\/([^/]+)$/);
    if (m && method === "PUT") {
      rows.push({
        user_id: m[1],
        email: "alice@e.com",
        display_name: null,
        granted_by: "u-admin",
        granted_by_name: "Admin One",
        granted_at: "2026-02-01T00:00:00Z",
      });
      return jsonResponse(200, rows[rows.length - 1]);
    }
    if (m && method === "DELETE") {
      if (deleteFailure) return jsonResponse(409, { detail: deleteFailure });
      return jsonResponse(204, null);
    }
    throw new Error(`unstubbed route: ${method} ${url.pathname}`);
  });

  vi.stubGlobal("fetch", fetchMock);
  return {
    calls,
    failNextDelete: (detail: string) => {
      deleteFailure = detail;
    },
  };
}

describe("UsersPanel system-administrator column", () => {
  it("offers the control to a system admin and reflects who holds the tier", async () => {
    // Mutation: render the column unconditionally AND drop the
    // `systemAdminIds` lookup (checked={false}) — the second assertion
    // fails, and the tier stops being visible on the one screen that shows
    // access.
    mockSystemAdminApi({ meIsSystemAdmin: true });
    renderPanel();

    // `waitFor`, not a bare assertion: the users list and the system-admin
    // list are two queries, and the checkbox exists (unchecked) from the
    // moment the first resolves.
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", {
          name: "admin@e.com is a system administrator",
        }),
      ).toBeChecked(),
    );
    expect(
      screen.getByRole("checkbox", {
        name: "alice@e.com is a system administrator",
      }),
    ).not.toBeChecked();
  });

  it("hides the column from a module admin, and asks nothing on their behalf", async () => {
    // The half a screenshot would miss. `enabled` on `useSystemAdmins` is
    // what keeps the request from firing; the column gate is what keeps a
    // 403ing control off the screen. Mutation: drop either — the checkbox
    // appears, or `/api/admin/system-admins` shows up in `calls`.
    const api = mockSystemAdminApi({ meIsSystemAdmin: false });
    renderPanel();

    await screen.findByText("alice@e.com");
    expect(
      screen.queryByRole("checkbox", {
        name: "alice@e.com is a system administrator",
      }),
    ).not.toBeInTheDocument();
    expect(
      api.calls.some((c) => c.path === "/api/admin/system-admins"),
    ).toBe(false);
  });

  it("grants the tier through PUT and reflects it without a reload", async () => {
    const api = mockSystemAdminApi({ meIsSystemAdmin: true });
    renderPanel();

    const box = await screen.findByRole("checkbox", {
      name: "alice@e.com is a system administrator",
    });
    fireEvent.click(box);

    await waitFor(() =>
      expect(
        api.calls.some(
          (c) => c.method === "PUT" && c.path === "/api/admin/system-admins/u-alice",
        ),
      ).toBe(true),
    );
    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", {
          name: "alice@e.com is a system administrator",
        }),
      ).toBeChecked(),
    );
  });

  it("shows the server's own sentence when the last system admin cannot go", async () => {
    // 409 with a detail, not a status code. Mutation: have
    // `useRevokeSystemAdmin` throw `Request failed: 409` without reading
    // `detail` — the administrator who just tried to remove themselves is
    // told a number instead of why.
    const api = mockSystemAdminApi({ meIsSystemAdmin: true });
    api.failNextDelete("The install would be left with no system administrator.");
    renderPanel();

    await waitFor(() =>
      expect(
        screen.getByRole("checkbox", {
          name: "admin@e.com is a system administrator",
        }),
      ).toBeChecked(),
    );
    fireEvent.click(
      screen.getByRole("checkbox", {
        name: "admin@e.com is a system administrator",
      }),
    );

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("no system administrator");
    expect(alert).toHaveTextContent("admin@e.com");
  });
});
