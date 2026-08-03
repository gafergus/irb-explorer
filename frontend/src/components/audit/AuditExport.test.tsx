import { describe, it, expect, afterEach, vi } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import { AuditExport } from "./AuditExport";
import { EMPTY_AUDIT_FILTER } from "@/hooks/useAdmin";
import { mockAuditApi } from "@/test/mockAuditApi";
import { renderAudit } from "@/test/renderAudit";

afterEach(() => vi.unstubAllGlobals());

/** Every export link on the panel, in DOM order (CSV, JSONL, PDF). */
function exportHrefs(): string[] {
  return ["CSV", "JSONL", "PDF"].map(
    (label) => screen.getByText(label).closest("a")?.getAttribute("href") ?? "",
  );
}

describe("AuditExport", () => {
  it("states plainly what is about to leave the instance", () => {
    mockAuditApi();
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={1284} />);
    expect(screen.getByText(/1,284 events/)).toBeInTheDocument();
    // Full is the default, so the warning must name what full includes.
    expect(screen.getByText(/names, emails and filenames/)).toBeInTheDocument();
  });

  it("offers all three formats", () => {
    mockAuditApi();
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={3} />);
    for (const fmt of ["CSV", "JSONL", "PDF"]) {
      expect(screen.getByText(fmt)).toBeInTheDocument();
    }
  });

  it("labels the redaction control for screen readers", () => {
    mockAuditApi();
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={3} />);
    // Native <select> needs aria-label AND title per the repo's a11y rule.
    const select = screen.getByLabelText("Export redaction mode");
    expect(select).toHaveAttribute("title", "Export redaction mode");
  });

  // --- The security-relevant path ------------------------------------------
  //
  // Asserting only the default (full) mode is not coverage: a component that
  // printed "including names, emails and filenames" in BOTH modes, or that
  // dropped the redaction argument and always exported full, would pass a
  // test that never touches the select or the hrefs.

  it("switching to redacted changes BOTH the warning and every export href", async () => {
    mockAuditApi();
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={12} />);

    expect(exportHrefs().every((h) => h.includes("redaction=full"))).toBe(true);

    fireEvent.change(screen.getByLabelText("Export redaction mode"), {
      target: { value: "redacted" },
    });

    // The words the operator reads...
    expect(
      screen.getByText(/identities pseudonymised and filenames removed/),
    ).toBeInTheDocument();
    expect(screen.queryByText(/names, emails and filenames/)).toBeNull();
    // ...and the bytes that would actually leave, which is the part that
    // matters. All three, not just the one that happens to be first.
    for (const href of exportHrefs()) {
      expect(href).toContain("redaction=redacted");
      expect(href).not.toContain("redaction=full");
    }
  });

  it("disables the redacted option, with the reason, when it cannot be served", async () => {
    // The 503 arrives on a navigation the panel cannot intercept, so the
    // pre-flight is the only place this is catchable.
    mockAuditApi({
      "export-capability": {
        full: { available: true, reason: null },
        redacted: {
          available: false,
          reason: "Redacted export requires SETTINGS_ENCRYPTION_KEY to be set.",
        },
        pdf_max_events: 5000,
      },
    });
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={12} />);

    await waitFor(() =>
      expect(screen.getByText(/SETTINGS_ENCRYPTION_KEY/)).toBeInTheDocument(),
    );
    const redacted = screen
      .getByLabelText("Export redaction mode")
      .querySelector('option[value="redacted"]');
    expect(redacted).toBeDisabled();
  });

  it("disables PDF over the cap the server reports, and says where to go instead", async () => {
    mockAuditApi();
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={5001} />);

    await waitFor(() =>
      expect(screen.getByText("PDF").closest("button")).toBeDisabled(),
    );
    expect(screen.getByText(/capped at 5,000 events/)).toBeInTheDocument();
    expect(screen.getByText(/use CSV or\s+JSONL/)).toBeInTheDocument();
    // The uncapped formats stay available — the cap is a PDF limit, not an
    // export limit.
    expect(screen.getByText("CSV").closest("a")).toBeInTheDocument();
    expect(screen.getByText("JSONL").closest("a")).toBeInTheDocument();
  });

  it("leaves PDF available at exactly the cap", async () => {
    mockAuditApi();
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={5000} />);
    await waitFor(() => expect(screen.getByText("PDF").closest("a")).toBeInTheDocument());
  });

  it("takes the cap from the server rather than a hardcoded 5,000", async () => {
    mockAuditApi({
      "export-capability": {
        full: { available: true, reason: null },
        redacted: { available: true, reason: null },
        pdf_max_events: 10,
      },
    });
    renderAudit(<AuditExport filter={EMPTY_AUDIT_FILTER} total={11} />);
    await waitFor(() =>
      expect(screen.getByText("PDF").closest("button")).toBeDisabled(),
    );
    expect(screen.getByText(/capped at 10 events/)).toBeInTheDocument();
  });
});
