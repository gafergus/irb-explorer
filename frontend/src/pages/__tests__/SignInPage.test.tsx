import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SignInPage } from "../SignInPage";
import { renderWithProviders } from "@/test/utils";

describe("SignInPage", () => {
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
  });
});
