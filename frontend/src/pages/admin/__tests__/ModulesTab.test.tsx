/**
 * The Modules screen answers two questions an operator asks out loud: "why is
 * Consent missing?" — nobody deployed the code, or nobody switched it on, two
 * fixes — and, since 2026-09-05, "what else is there?", which is why the list
 * now includes modules the institution does not own.
 *
 * These tests hold that, and hold the places the screen must not lie: it must
 * not offer to enable a module whose code is absent (the server answers 422),
 * and it must not offer a Download the server would refuse for want of a
 * pinned checksum.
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
    description: "Informed-consent document management.",
    installed: true,
    code_present: true,
    enabled: false,
    availability: "owned",
    version: null,
    url_installable: false,
    installable: true,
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
      if (init?.method && init.method !== "GET") {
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
    //
    // `code_present: false` is the case being staged — nobody deployed this.
    // A row where the code IS still here reads "Removed" instead, which is a
    // different sentence with a different remedy; see the test below.
    mockModulesApi([moduleRow({ installed: false, code_present: false })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByTestId("consent-installed")).toHaveTextContent(/not installed/i),
    );
    expect(screen.getByTestId("consent-enabled")).toHaveTextContent(/off/i);
  });

  it("shows a module the institution does not own as a third state", async () => {
    // The reversal, on the screen. Consent's code is bundled, so `installed`
    // is true on an install that never bought it — availability is the only
    // column that can say so, and it says it without a price or a contact
    // form.
    //
    // Mutation: render availability from `installed` or from `enabled`. This
    // row would read "Owned" while nobody had ever decided about it.
    mockModulesApi([moduleRow({ availability: "available" })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByTestId("consent-availability")).toHaveTextContent(/available/i),
    );
    expect(screen.getByText(/informed-consent document management/i)).toBeInTheDocument();
  });

  it("disables the enable action when the code genuinely never arrived", async () => {
    // This used to key on `installed: false` alone, which made it an assertion
    // about the bug: a module an administrator REMOVED also reports
    // `installed: false`, and the server switches that one back on happily.
    // The row staged here is the other one — nobody deployed the code — and
    // `code_present: false` is what says so.
    //
    // Mutation: drop the `!m.code_present` term from `disabled`. The button
    // becomes clickable and its only possible outcome is a 422 toast.
    mockModulesApi([moduleRow({ installed: false, code_present: false })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^enable$/i })).toBeDisabled(),
    );
    expect(screen.getByRole("button", { name: /^enable$/i })).toHaveAttribute(
      "title",
      expect.stringMatching(/until its code is deployed/i),
    );
  });

  it("lets an administrator switch a module they removed back on", async () => {
    // The dead end, and the reason `code_present` exists. Removing IRB Review
    // sets `installed: false` — the product decision, and what the institution
    // sees — while its code is still in the release, so `activate` clears the
    // removal marker and finds it. The server proves this works
    // (`test_an_uninstalled_module_can_be_switched_back_on`); the screen used
    // to grey out the only button that could reach it, on the flagship module,
    // with a tooltip blaming a deployment that had happened. There was no
    // other route back: Remove is hidden once removed, Download needs a
    // pinned catalog URL, and Install-from-file needs a pack that does not
    // exist for a module that ships in the release.
    //
    // Mutation: go back to `disabled={(!m.installed && !m.enabled) || busy}`.
    // Both assertions fail and the product becomes unrecoverable from its own
    // admin screen.
    const calls = mockModulesApi([
      moduleRow({
        id: "irb_review",
        display_name: "IRB Review",
        installed: false,
        code_present: true,
      }),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^enable$/i })).toBeEnabled(),
    );
    expect(screen.getByRole("button", { name: /^enable$/i })).toHaveAttribute(
      "title",
      expect.stringMatching(/was removed.*brings it straight back/i),
    );
    fireEvent.click(screen.getByRole("button", { name: /^enable$/i }));
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.method === "POST" &&
            c.url.endsWith("/api/admin/modules/irb_review/enable"),
        ),
      ).toBe(true),
    );
  });

  it("says Removed, not Not installed, when the code is still here", async () => {
    // Both are `installed: false` and they are not the same situation: one
    // needs a deployment (or the pack back), the other needs a click. The
    // badge is where the screen stops calling them the same thing.
    //
    // Mutation: render the badge from `installed` alone. This row reads "Not
    // installed" — which points the administrator at a deployment for a
    // removal they performed themselves a minute ago.
    mockModulesApi([moduleRow({ installed: false, code_present: true })]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByTestId("consent-installed")).toHaveTextContent(/^removed$/i),
    );
  });

  it("leaves the action live for a module whose code IS present", async () => {
    // The other half: a blanket `disabled` would pass the test above and make
    // the screen useless.
    mockModulesApi([moduleRow()]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^enable$/i })).toBeEnabled(),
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

  it("offers Remove for every installed module, including the original", async () => {
    // The 409 is gone and so is the hidden button. What an administrator asks
    // for is "stop running this", and that is what the server now does for
    // every module — including IRB Review, which presents as not installed
    // afterwards.
    //
    // Mutation: reinstate a `bundled` check that hides Remove. This fails, and
    // the screen would be refusing on the server's behalf for a refusal the
    // server no longer makes.
    const calls = mockModulesApi([
      moduleRow({ id: "irb_review", display_name: "IRB Review", enabled: true }),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => screen.getByRole("button", { name: /remove/i }));
    fireEvent.click(screen.getByRole("button", { name: /remove/i }));

    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.method === "DELETE" && c.url.endsWith("/api/admin/modules/irb_review"),
        ),
      ).toBe(true),
    );
  });

  it("offers no Remove for a module already removed, or never deployed", async () => {
    // The other direction, so the test above cannot be satisfied by rendering
    // Remove unconditionally. Both rows are `installed: false` and neither has
    // anything left to remove — which is why Remove keys on `installed` and
    // Enable does not: there is nothing to take away, and there IS something
    // to switch on.
    //
    // Mutation: render Remove on `code_present`. The removed row grows a
    // button that removes what is already gone.
    mockModulesApi([
      moduleRow({ installed: false, code_present: false }),
      moduleRow({ id: "irb_review", display_name: "IRB Review", installed: false }),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => screen.getAllByRole("button", { name: /^enable$/i }));
    expect(screen.queryByRole("button", { name: /remove/i })).toBeNull();
  });

  it("offers no install controls for a module this release cannot run", async () => {
    // A catalog entry a LATER release will carry. It is listed on purpose —
    // that is how an administrator learns the product exists — and both
    // install endpoints answer 404 for it, because this build could not mount
    // it if the archive were perfect.
    //
    // Mutation: render "Install from file" unconditionally, as it was. An
    // administrator uploads a valid pack and is told 404 about a file that was
    // fine.
    mockModulesApi([
      moduleRow({
        id: "billing",
        display_name: "Billing",
        installed: false,
        code_present: false,
        availability: "available",
        installable: false,
        url_installable: true,
      }),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => screen.getByText(/billing/i));
    expect(screen.queryByRole("button", { name: /install from file/i })).toBeNull();
    expect(screen.queryByRole("button", { name: /download/i })).toBeNull();
  });

  it("offers Download only when the catalog pins a checksum", async () => {
    // A module is executable code, so the server refuses an unpinned URL
    // install outright. A button whose only outcome is that refusal is not a
    // feature — while the offline path is always there, because somebody
    // carried that file here themselves.
    //
    // Mutation: render Download unconditionally. This fails on the first
    // assertion, and an admin gets a 422 telling them about a catalog they
    // cannot edit.
    mockModulesApi([moduleRow({ url_installable: false })]);
    const { unmount } = renderWithProviders(<ModulesTab />);
    await waitFor(() => screen.getByRole("button", { name: /install from file/i }));
    expect(screen.queryByRole("button", { name: /download/i })).toBeNull();
    unmount();

    mockModulesApi([moduleRow({ url_installable: true })]);
    renderWithProviders(<ModulesTab />);
    await waitFor(() => expect(screen.getByRole("button", { name: /download/i })).toBeEnabled());
  });

  it("greys the row for a module the institution does not own", async () => {
    // "Greyed out but visible as a possible install" was the ask, and an
    // outline badge reading "Available" was not it: the row for a product this
    // institution has never had rendered identically to the one it runs, in
    // every part of the row a person actually looks at. Dimming is what makes
    // the difference legible before anybody reads a badge.
    //
    // Both assertions are needed. Mutation: dim every row (or none). The owned
    // row's assertion catches the first, the unowned row's catches the second,
    // and neither alone would.
    mockModulesApi([
      moduleRow({ id: "irb_review", display_name: "IRB Review", enabled: true }),
      moduleRow({ availability: "available" }),
    ]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => expect(screen.getByTestId("consent-row")).toHaveClass("opacity-60"));
    expect(screen.getByTestId("irb_review-row")).not.toHaveClass("opacity-60");
  });

  it("offers an unowned module as something to acquire, and still lets it be acquired", async () => {
    // The two halves of the constraint, in one test, because either alone is a
    // bug. The wording has to change — "Enable" is a verb for a product you
    // have — and the control has to keep working, since enabling IS what
    // creates ownership and there is no other route to it from this screen.
    // Greying a button whose only purpose is to end the greying is the same
    // dead end `code_present` was added to fix, one column over.
    //
    // Mutation A: leave the label as "Enable". The first assertion fails and
    // the screen is back to showing a product nobody bought as one they
    // operate. Mutation B: add `|| isUnowned(m)` to the button's `disabled`,
    // or gate the mutation on `availability`. The click posts nothing and an
    // institution cannot buy the module the screen exists to advertise.
    const calls = mockModulesApi([moduleRow({ availability: "available" })]);
    renderWithProviders(<ModulesTab />);

    const action = await screen.findByRole("button", { name: /add to this install/i });
    expect(screen.queryByRole("button", { name: /^enable$/i })).toBeNull();
    expect(action).toBeEnabled();
    expect(action).toHaveAttribute(
      "title",
      expect.stringMatching(/not part of this install yet/i),
    );

    fireEvent.click(action);
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.method === "POST" && c.url.endsWith("/api/admin/modules/consent/enable"),
        ),
      ).toBe(true),
    );
  });

  it("still says Enable for a module the institution owns", async () => {
    // The counter-test, so the one above cannot be satisfied by relabelling
    // every row. An owned module is operated, not acquired.
    //
    // Mutation: drop the `isUnowned` term from `actionLabel`. This row reads
    // "Add to this install" for a product already paid for.
    mockModulesApi([moduleRow()]);
    renderWithProviders(<ModulesTab />);

    await waitFor(() => expect(screen.getByRole("button", { name: /^enable$/i })).toBeEnabled());
    expect(screen.queryByRole("button", { name: /add to this install/i })).toBeNull();
  });

  it("posts the pack to the offline install endpoint", async () => {
    // Mutation: point the file path at `/install` (the URL route). The archive
    // is discarded and the server downloads something else — or refuses,
    // having been given no reason to think a file was offered.
    const calls = mockModulesApi([moduleRow()]);
    const { container } = renderWithProviders(<ModulesTab />);

    await waitFor(() => screen.getByRole("button", { name: /install from file/i }));
    const input = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, {
      target: { files: [new File(["x"], "consent.tar.gz", { type: "application/gzip" })] },
    });

    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.method === "POST" &&
            c.url.endsWith("/api/admin/modules/consent/install-file"),
        ),
      ).toBe(true),
    );
  });
});
