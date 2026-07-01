import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { BrandKit } from "@/api/client";

// postBrandConfirm hits the network; stub it so confirm resolves in jsdom.
// Everything else in the module stays real (types are erased at runtime).
vi.mock("@/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/client")>();
  return { ...actual, postBrandConfirm: vi.fn().mockResolvedValue({ active_version_id: 7 }) };
});

import { PreviewAndConfirmPanel } from "./BrandSetupPage";

const KIT: BrandKit = {
  primary: "#807070", secondary: "#560e12", accent: "#ae8b09",
  surface: "#ffffff", surface_alt: "#f7f7f7", text: "#111827", text_muted: "#6b7280",
  heading_font: { family: "Inter", source: "google", weight: 700, asset_id: null },
  body_font: { family: "Inter", source: "google", weight: 400, asset_id: null },
  radius_px: 6, logo_asset_id: null, favicon_asset_id: null, light_dark_intent: "light",
};

const PRIOR = ":root { --primary: 0 0% 0%; }"; // the stale pre-preview brand vars

function renderPanel() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <PreviewAndConfirmPanel versionId={7} appliedKit={KIT} />
    </QueryClientProvider>,
  );
}

describe("PreviewAndConfirmPanel brand activation", () => {
  beforeEach(() => {
    // Seed #brand-vars as the ThemeProvider would have: the previously-active kit.
    const style = document.createElement("style");
    style.id = "brand-vars";
    style.textContent = PRIOR;
    document.head.appendChild(style);
  });

  it("keeps the activated kit applied after confirming and navigating away", async () => {
    const { unmount } = renderPanel();

    // Mounting applies the live preview vars over the prior ones.
    const vars = () => document.getElementById("brand-vars")?.textContent ?? "";
    const applied = vars();
    expect(applied).not.toBe(PRIOR);
    expect(applied).toContain("--primary:");

    fireEvent.click(screen.getByRole("button", { name: /confirm & activate/i }));
    await waitFor(() => expect(screen.getByText(/activated/i)).toBeInTheDocument());

    // Navigating away from /admin/brand unmounts the panel. The cleanup must NOT
    // revert to the stale prior vars — that was the "applying does nothing" bug.
    unmount();
    expect(vars()).toBe(applied);
    expect(vars()).not.toBe(PRIOR);
  });
});
