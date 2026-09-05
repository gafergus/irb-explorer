import { screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SignInPage } from "../SignInPage";
import { renderWithProviders } from "@/test/utils";

describe("SignInPage", () => {
  afterEach(() => {
    // `vi.spyOn(global, "fetch")` otherwise stays installed for whatever
    // test runs next in this file (or after it) and its mocked Response
    // — already consumed — bleeds into an unrelated test's assertions.
    vi.restoreAllMocks();
  });

  it("names the active provider", async () => {
    // A demo must not silently exercise a different path from the one that
    // ships, and the login screen is where that becomes visible.
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ provider: "mock", setup_required: false })),
    );
    renderWithProviders(<SignInPage />);
    await waitFor(() =>
      expect(screen.getByTestId("active-provider")).toHaveTextContent("mock"),
    );
  });

  it("shows one sign-in action for every provider", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ provider: "oidc", setup_required: false })),
    );
    renderWithProviders(<SignInPage />);
    await waitFor(() =>
      expect(screen.getAllByRole("button", { name: /sign in/i })).toHaveLength(1),
    );
    // Both the federated (mock/oidc) branch and the local username/password
    // form render a single button named "Sign in" — the count alone can't
    // tell them apart, so a bug that rendered the wrong branch for `oidc`
    // would still pass the assertion above. The local form's username
    // field is what actually distinguishes them.
    expect(screen.queryByLabelText(/username/i)).not.toBeInTheDocument();
  });

  it("renders the username/password form only for the local provider", async () => {
    vi.spyOn(global, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ provider: "local", setup_required: false })),
    );
    renderWithProviders(<SignInPage />);
    await waitFor(() =>
      expect(screen.getByTestId("active-provider")).toHaveTextContent("local"),
    );
    expect(screen.getByLabelText(/^username$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
  });
});
