/** Task 12b: the Users panel's per-module grant/revoke controls.
 *
 * Task 10 built the backend (`PUT`/`DELETE
 * /api/admin/users/{id}/modules/{module}`, refusing with 409 when a change
 * would leave a module with no administrator) with no screen calling it —
 * an admin could see only the retired "Legacy role" column, and could not
 * revoke anybody. These tests are about the three things that made that
 * true: real roles have to render, a grant/revoke has to call the right
 * endpoint with the right module and role (not a fixed one), and a 409 has
 * to reach the screen as the server's own sentence, not a generic failure.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { AdminUser } from "@/api/admin";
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
    subject_id: "s-alice",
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

const ALICE = user({
  id: "u-alice",
  email: "alice@e.com",
  module_roles: { irb_review: "admin" },
});
const BOB = user({
  id: "u-bob",
  subject_id: "s-bob",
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
  let putFailure: { status: number; detail: string } | null = null;

  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://test.local");
    const method = (init?.method ?? "GET").toUpperCase();

    if (method === "GET" && url.pathname === "/api/auth/me") {
      return jsonResponse(200, ME);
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
    failNextPut: (status: number, detail: string) => {
      putFailure = { status, detail };
    },
  };
}

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <UsersPanel />
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("UsersPanel", () => {
  it("renders each user's real module role, not just the legacy column", async () => {
    mockUsersApi([ALICE, BOB]);
    renderPanel();

    const aliceSelect = (await screen.findByRole("combobox", {
      name: /alice@e\.com role in IRB Review/i,
    })) as HTMLSelectElement;
    const bobSelect = (await screen.findByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    })) as HTMLSelectElement;

    // Alice holds "admin" in irb_review per module_roles; Bob holds none.
    // A wrong implementation that always shows "No access" (ignoring
    // module_roles entirely, e.g. rendering only the legacy `role` column)
    // would fail this — Alice's select would read "" instead of "admin".
    expect(aliceSelect.value).toBe("admin");
    expect(bobSelect.value).toBe("");
  });

  it("grants a role via PUT naming the module and the role actually picked", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    const bobSelect = await screen.findByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    });
    // Deliberately "analyst", not "admin" — an implementation that always
    // grants admin regardless of the option picked would pass a test that
    // only checked *a* PUT happened, but fails this one on the role value.
    fireEvent.change(bobSelect, { target: { value: "analyst" } });

    await waitFor(() => expect(api.putCalls).toHaveLength(1));
    expect(api.putCalls[0]).toEqual({
      userId: "u-bob",
      module: "irb_review",
      role: "analyst",
    });
  });

  it("revokes via DELETE when set back to No access", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    renderPanel();

    const aliceSelect = await screen.findByRole("combobox", {
      name: /alice@e\.com role in IRB Review/i,
    });
    fireEvent.change(aliceSelect, { target: { value: "" } });

    await waitFor(() => expect(api.deleteCalls).toHaveLength(1));
    expect(api.deleteCalls[0]).toEqual({ userId: "u-alice", module: "irb_review" });
    // And not a PUT in disguise.
    expect(api.putCalls).toHaveLength(0);
  });

  it("surfaces the server's own 409 explanation, not a generic failure", async () => {
    const api = mockUsersApi([ALICE, BOB]);
    api.failNextPut(
      409,
      "irb_review would be left with no administrator.",
    );
    renderPanel();

    const bobSelect = (await screen.findByRole("combobox", {
      name: /bob@e\.com role in IRB Review/i,
    })) as HTMLSelectElement;
    fireEvent.change(bobSelect, { target: { value: "admin" } });

    // The exact sentence the server sent, not "an error occurred" or the
    // raw status code — a UI that swallowed `detail` and showed a generic
    // message would fail this assertion even though *some* error appeared.
    await screen.findByText(
      /irb_review would be left with no administrator\./,
    );

    // Nothing generic stands in for it either.
    expect(screen.queryByText(/^Request failed$/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/^409$/)).not.toBeInTheDocument();

    // The refused change did not apply: Bob's select still reads "No
    // access", not "admin" — proof this isn't an optimistic update that
    // shows the picked value regardless of what the server actually did.
    await waitFor(() => expect(bobSelect.value).toBe(""));
  });
});
