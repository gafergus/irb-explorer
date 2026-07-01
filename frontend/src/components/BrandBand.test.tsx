import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { BrandContext } from "@/hooks/useBrand";
import type { BrandResponse } from "@/api/client";
import { BrandBand } from "./BrandBand";

function withBrand(partial: Partial<BrandResponse> | null) {
  return (
    <BrandContext.Provider value={partial as BrandResponse | null}>
      <BrandBand />
    </BrandContext.Provider>
  );
}

describe("BrandBand", () => {
  it("shows a band with the institution name and logo when a brand is active", () => {
    render(withBrand({ source_url: "https://www.mit.edu/", logo_url: "/api/brand/assets/abc" }));
    expect(screen.getByText("mit.edu")).toBeInTheDocument(); // www. stripped
    expect(screen.getByRole("img")).toHaveAttribute("src", "/api/brand/assets/abc");
  });

  it("still renders the colored band when the kit has no logo", () => {
    render(withBrand({ source_url: "https://iu.edu/", logo_url: null }));
    expect(screen.getByText("iu.edu")).toBeInTheDocument();
    expect(screen.queryByRole("img")).toBeNull();
  });

  it("renders nothing when no brand kit is active", () => {
    const { container } = render(withBrand(null));
    expect(container).toBeEmptyDOMElement();
  });
});
