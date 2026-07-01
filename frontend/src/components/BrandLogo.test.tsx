import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { BrandContext } from "@/hooks/useBrand";
import type { BrandResponse } from "@/api/client";
import { BrandLogo } from "./BrandLogo";

function withBrand(partial: Partial<BrandResponse> | null) {
  return (
    <BrandContext.Provider value={partial as BrandResponse | null}>
      <BrandLogo />
    </BrandContext.Provider>
  );
}

describe("BrandLogo", () => {
  it("renders the institution logo when the active brand has one", () => {
    render(withBrand({ logo_url: "/api/brand/assets/abc", source_url: "https://www.mit.edu/" }));
    const img = screen.getByRole("img");
    expect(img).toHaveAttribute("src", "/api/brand/assets/abc");
    expect(img).toHaveAccessibleName(/logo/i);
  });

  it("renders nothing when there is no logo", () => {
    const { container } = render(withBrand({ logo_url: null }));
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing when there is no active brand at all", () => {
    const { container } = render(withBrand(null));
    expect(container).toBeEmptyDOMElement();
  });
});
