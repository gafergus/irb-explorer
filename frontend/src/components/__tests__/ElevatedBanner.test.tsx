import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ElevatedBanner } from "../ElevatedBanner";

describe("ElevatedBanner", () => {
  it("names who granted the access and when it ends", () => {
    // Vendor access to a system holding human-subjects data must never be
    // ambient. Someone looking at the screen should be able to tell.
    render(
      <ElevatedBanner
        grantedBy="dr.chen@uni.test"
        expiresAt="2026-09-04T17:00:00Z"
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("dr.chen@uni.test");
    expect(screen.getByRole("status")).toHaveTextContent(/expires/i);
  });

  it("renders nothing when the session is not elevated", () => {
    const { container } = render(<ElevatedBanner />);
    expect(container).toBeEmptyDOMElement();
  });
});
