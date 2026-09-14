import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { BrandKit, ExtractStatus } from "@/api/client";

import { ConfirmTokensPanel, ExtractionNotice } from "./BrandSetupPage";

// SME round two (WP-6): branding "fails with no error". The pipeline records
// what happened in raw_kit.extraction; the wizard must show it above the
// tokens whenever the kit was built from fallbacks, and stay silent when the
// extraction succeeded — or when the row predates the record (no key).

const KIT: BrandKit = {
  primary: "#000000", secondary: "#1e1e1e", accent: "#000000",
  surface: "#ffffff", surface_alt: "#f7f7f7", text: "#111827", text_muted: "#6b7280",
  heading_font: { family: "Inter", source: "system", weight: 400, asset_id: null },
  body_font: { family: "Inter", source: "system", weight: 400, asset_id: null },
  radius_px: 6, logo_asset_id: null, favicon_asset_id: null, light_dark_intent: "light",
};

function status(extraction: ExtractStatus["raw_kit"]["extraction"] | undefined): ExtractStatus {
  const raw_kit: ExtractStatus["raw_kit"] = {
    primary_candidates: ["#000000"],
    secondary_candidates: ["#1e1e1e"],
    accent_candidates: ["#000000"],
  };
  if (extraction) raw_kit.extraction = extraction;
  return {
    version_id: 3,
    status: "ready",
    raw_kit,
    applied_kit: KIT,
    contrast_report: { all_pass: true, tokens: [] },
  };
}

function renderPanel(extracted: ExtractStatus) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ConfirmTokensPanel
        extracted={extracted}
        applied={KIT}
        onApplied={() => {}}
        onContinue={() => {}}
      />
    </QueryClientProvider>,
  );
}

describe("ExtractionNotice", () => {
  it("names the stage and the error when the kit was built from fallbacks", () => {
    render(
      <ExtractionNotice
        extraction={{
          status: "fallback_scraped",
          stage: "vision",
          error: "Anthropic API key is not configured",
          error_type: "RuntimeError",
        }}
      />,
    );
    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent(/extraction failed at the vision step/i);
    expect(notice).toHaveTextContent("Anthropic API key is not configured");
    expect(notice).toHaveTextContent(/built from fallbacks/i);
    expect(notice).toHaveTextContent(/confirm only if it looks right/i);
  });

  it("says when nothing from the site survived", () => {
    render(
      <ExtractionNotice
        extraction={{ status: "fallback_default", stage: "vision", error: "boom", error_type: "RuntimeError" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(/nothing usable from the site/i);
  });

  it("renders nothing when the extraction succeeded", () => {
    const { container } = render(<ExtractionNotice extraction={{ status: "ok" }} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing for a version recorded before the status existed", () => {
    const { container } = render(<ExtractionNotice extraction={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("ConfirmTokensPanel", () => {
  it("shows the notice above the tokens and leaves Continue enabled", () => {
    renderPanel(
      status({ status: "fallback_scraped", stage: "vision", error: "boom", error_type: "RuntimeError" }),
    );
    const notice = screen.getByRole("alert");
    const primary = screen.getByText("Primary");
    // DOCUMENT_POSITION_FOLLOWING: the notice comes before the first token.
    expect(notice.compareDocumentPosition(primary) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByRole("button", { name: /continue/i })).toBeEnabled();
  });

  it("shows no notice when the extraction succeeded", () => {
    renderPanel(status({ status: "ok" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
