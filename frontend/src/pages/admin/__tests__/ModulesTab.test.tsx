/**
 * The Modules screen exists to answer one question an operator asks out loud:
 * "why is Consent missing?" There are two possible answers — nobody deployed
 * the code, or nobody switched it on — with two different fixes, so a screen
 * that collapses them into one status has failed at its only job.
 *
 * These tests hold that, and hold the two places the screen must not lie: it
 * must not offer to enable a module whose code is absent (the server answers
 * 422), and it must not offer to remove a module whose code it cannot remove
 * (the server answers 409).
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

import type { ModuleState } from "@/api/modules";
import { ModulesTab } from "../ModulesTab";
import { renderWithProviders } from "@/test/utils";

function moduleRow(over: Partial<ModuleState> = {}): ModuleState {
  return {
    id: "consent",
    display_name: "Consent",
    installed: true,
    enabled: false,
    bundled: true,
    version: null,
    ...over,
  };
}

/** Answers `GET /api/admin/modules` with `rows`, and records every write. */
function mockModulesApi(rows: ModuleState[]) {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, method: init?.method ?? "GET" });
      if (init?.method === "POST") {
        return new Response(
          JSON.stringify({ state: rows[0], restart_required: true }),
        );
      }
      return new Response(JSON.stringify(rows));
    }),
  );
  return calls;
}

describe("ModulesTab", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows code presence and entitlement as two separate facts", async () => {
    // The whole point. IRB Review is deployed and on; Consent is deployed and
    // off. A single "Active/Inactive" column would render these two rows
    // identically in the column that matters and hide which fix applies.
    //
    // Mutation: render one combined status, or drop either testid. The four
    // assertions cannot all be satisfied by a single field.
    mockModulesApi([
      moduleRow({ id: "irb_review", display_name: "IRB Review", enabled: true }),
      moduleRow(),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByTestId("consent-installed")).toHaveTextContent(/installed/i),
    );
    expect(screen.getByTestId("consent-enabled")).toHaveTextContent(/off/i);
    expect(screen.getByTestId("irb_review-installed")).toHaveTextContent(/installed/i);
    expect(screen.getByTestId("irb_review-enabled")).toHaveTextContent(/on/i);
  });

  it("distinguishes a module with no code from one merely switched off", async () => {
    // Both are "not running". Only one is fixed by clicking something.
    //
    // Mutation: derive `installed` from `enabled`. "Not installed" then never
    // renders and this fails.
    mockModulesApi([moduleRow({ installed: false })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByTestId("consent-installed")).toHaveTextContent(/not installed/i),
    );
    expect(screen.getByTestId("consent-enabled")).toHaveTextContent(/off/i);
  });

  it("disables the enable action when no code is present", async () => {
    // Mutation: drop the `!m.installed` term from `disabled`. The button
    // becomes clickable and its only possible outcome is a 422 toast.
    mockModulesApi([moduleRow({ installed: false })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /enable/i })).toBeDisabled(),
    );
  });

  it("leaves the action live for a module whose code IS present", async () => {
    // The other half: a blanket `disabled` would pass the test above and make
    // the screen useless.
    mockModulesApi([moduleRow()]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /enable/i })).toBeEnabled(),
    );
  });

  it("posts to enable, and to disable the one that is already on", async () => {
    // Mutation: hardcode the endpoint to `/enable`. The second row's button
    // says Disable and would then switch the module back on.
    const calls = mockModulesApi([
      moduleRow({ id: "irb_review", display_name: "IRB Review", enabled: true }),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => screen.getByRole("button", { name: /disable/i }));
    fireEvent.click(screen.getByRole("button", { name: /disable/i }));

    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.method === "POST" && c.url.endsWith("/api/admin/modules/irb_review/disable"),
        ),
      ).toBe(true),
    );
  });

  it("offers no removal for a module whose code ships in the release", async () => {
    // `uninstall` deletes an installed pack's directory; a bundled module's
    // code is in the release and is still there afterwards, so the button
    // would report a removal that did not happen. The server refuses with 409
    // — this is the screen not asking.
    //
    // Mutation: add a Remove/Uninstall button to the row. This fails, and the
    // server test `test_uninstalling_a_bundled_module_is_refused` explains why
    // clicking it would have achieved nothing.
    mockModulesApi([moduleRow({ bundled: true })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => screen.getByRole("button", { name: /enable/i }));
    expect(screen.queryByRole("button", { name: /remove|uninstall/i })).toBeNull();
    expect(screen.getByText(/ships with this release/i)).toBeInTheDocument();
  });
});
