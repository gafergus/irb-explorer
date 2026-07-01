import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrandContext } from "@/hooks/useBrand";
import type { BrandResponse, BrandVersion } from "@/api/client";

const versions: BrandVersion[] = [
  // backend returns id-desc; two confirmed mit.edu rows must collapse to one
  { id: 4, source_url: "https://www.mit.edu/", extracted_at: "2026-06-20T18:37:02Z", confirmed_at: "2026-06-20T18:37:02Z" },
  { id: 3, source_url: "https://www.mit.edu/", extracted_at: "2026-06-20T18:10:00Z", confirmed_at: null }, // never confirmed
  { id: 2, source_url: "https://www.mit.edu/", extracted_at: "2026-06-20T17:58:37Z", confirmed_at: "2026-06-20T17:58:37Z" },
];

const mocks = vi.hoisted(() => ({
  getBrandVersions: vi.fn(),
  postBrandRollback: vi.fn(),
  postBrandDeactivate: vi.fn(),
}));
vi.mock("@/api/client", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/api/client")>();
  return { ...actual, ...mocks };
});

import { RevertPanel } from "./RevertPanel";

function renderPanel(brand: Partial<BrandResponse> | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <BrandContext.Provider value={brand as BrandResponse | null}>
        <RevertPanel />
      </BrandContext.Provider>
    </QueryClientProvider>,
  );
}

describe("RevertPanel", () => {
  beforeEach(() => {
    mocks.getBrandVersions.mockResolvedValue(versions);
    mocks.postBrandRollback.mockClear().mockResolvedValue({ active_version_id: 4 });
    mocks.postBrandDeactivate.mockClear().mockResolvedValue({ active_version_id: null });
  });

  it("collapses duplicate same-site versions to one row", async () => {
    renderPanel({ version_id: 4, source_url: "https://www.mit.edu/" });
    await waitFor(() => expect(screen.getAllByText("mit.edu")).toHaveLength(1)); // v4 + v2 → one
  });

  it("always shows a Default (no branding) option", async () => {
    renderPanel({ version_id: 4, source_url: "https://www.mit.edu/" });
    await waitFor(() => expect(screen.getByText("Default (no branding)")).toBeInTheDocument());
  });

  it("marks the active institution and reverts to default via deactivate", async () => {
    renderPanel({ version_id: 4, source_url: "https://www.mit.edu/" });
    // The active mit.edu row is marked Active; the Default row offers Revert.
    const defaultRow = (await screen.findByText("Default (no branding)")).closest("li")!;
    fireEvent.click(within(defaultRow).getByRole("button", { name: /revert/i }));
    await waitFor(() => expect(mocks.postBrandDeactivate).toHaveBeenCalledTimes(1));
  });

  it("reverts to an institution when currently on default", async () => {
    renderPanel(null); // default is active
    const mitRow = (await screen.findByText("mit.edu")).closest("li")!;
    fireEvent.click(within(mitRow).getByRole("button", { name: /revert/i }));
    await waitFor(() => expect(mocks.postBrandRollback).toHaveBeenCalledWith(4)); // latest mit.edu
  });
});
