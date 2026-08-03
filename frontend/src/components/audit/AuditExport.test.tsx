import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { AuditExport } from "./AuditExport";
import { EMPTY_AUDIT_FILTER } from "@/hooks/useAdmin";

describe("AuditExport", () => {
  it("states plainly what is about to leave the instance", () => {
    render(<AuditExport filter={EMPTY_AUDIT_FILTER} total={1284} />);
    expect(screen.getByText(/1,284 events/)).toBeInTheDocument();
    // Full is the default, so the warning must name what full includes.
    expect(screen.getByText(/names, emails and filenames/)).toBeInTheDocument();
  });

  it("offers all three formats", () => {
    render(<AuditExport filter={EMPTY_AUDIT_FILTER} total={3} />);
    for (const fmt of ["CSV", "JSONL", "PDF"]) {
      expect(screen.getByText(fmt)).toBeInTheDocument();
    }
  });

  it("labels the redaction control for screen readers", () => {
    render(<AuditExport filter={EMPTY_AUDIT_FILTER} total={3} />);
    // Native <select> needs aria-label AND title per the repo's a11y rule.
    const select = screen.getByLabelText("Export redaction mode");
    expect(select).toHaveAttribute("title", "Export redaction mode");
  });
});
