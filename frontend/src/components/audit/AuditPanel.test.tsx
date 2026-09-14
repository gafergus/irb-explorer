import { describe, it, expect, afterEach, vi } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import { AuditPanel } from "./AuditPanel";
import { auditRow, mockAuditApi } from "@/test/mockAuditApi";
import { renderAudit } from "@/test/renderAudit";

afterEach(() => vi.unstubAllGlobals());

const BROKEN_CHAIN = {
  ok: false,
  rows_checked: 412,
  first_divergent_id: "evt-00412",
  first_divergent_at: "2026-07-19T11:04:33.221000",
  head_hash: "a".repeat(64),
  seq: 412,
};

describe("chain-integrity banner", () => {
  it("names the divergent row when verification fails", async () => {
    mockAuditApi({ verify: BROKEN_CHAIN });
    renderAudit(<AuditPanel />);

    await waitFor(() =>
      expect(screen.getByText(/chain integrity check failed/i)).toBeInTheDocument(),
    );
    // "Something is wrong" is not actionable; the row and its timestamp are.
    const banner = screen.getByText(/chain integrity check failed/i).closest("div")!;
    expect(screen.getByText("evt-00412")).toBeInTheDocument();
    expect(banner.textContent).toContain("2026-07-19T11:04:33");
  });

  it("does NOT block export — a broken chain is evidence to investigate", async () => {
    // Refusing to export here would deny an investigator the very record
    // they need to investigate the break (spec §6.4).
    mockAuditApi({
      verify: BROKEN_CHAIN,
      events: { events: [auditRow()], next_cursor: null, total: 1 },
    });
    renderAudit(<AuditPanel />);

    await waitFor(() =>
      expect(screen.getByText(/chain integrity check failed/i)).toBeInTheDocument(),
    );
    for (const fmt of ["CSV", "JSONL", "PDF"]) {
      expect(screen.getByText(fmt).closest("a")).toHaveAttribute("href");
    }
    // And the rest of the screen keeps working too.
    expect(screen.getByLabelText("Filter from date")).toBeInTheDocument();
    expect(screen.getByText(/Showing 1 of 1 events/)).toBeInTheDocument();
  });

  it("stays silent when the chain verifies", async () => {
    mockAuditApi(); // default verify: ok
    renderAudit(<AuditPanel />);
    await waitFor(() => expect(screen.getByText("Export")).toBeInTheDocument());
    expect(screen.queryByText(/chain integrity check failed/i)).toBeNull();
  });
});

describe("URL-synced filter state", () => {
  it("restores a filter from a pasted URL and sends it to the API", async () => {
    const api = mockAuditApi();
    renderAudit(<AuditPanel />, {
      route: "/admin?submission_id=sub-42&event_types=juris.*&payload_contains=opus",
    });

    await waitFor(() => expect(api.requestsTo("events").length).toBeGreaterThan(0));
    const q = api.requestsTo("events").at(-1)!.searchParams;
    expect(q.get("submission_id")).toBe("sub-42");
    expect(q.getAll("event_types")).toEqual(["juris.*"]);
    expect(q.get("payload_contains")).toBe("opus");
    // And the restored value is visible in the control, not just in flight.
    expect(screen.getByLabelText("Filter by submission id")).toHaveValue("sub-42");
  });

  it("writes filter changes into the URL, so the view is bookmarkable", async () => {
    const api = mockAuditApi();
    renderAudit(<AuditPanel />, { route: "/admin?tab=audit" });

    fireEvent.change(screen.getByLabelText("Filter by submission id"), {
      target: { value: "sub-7" },
    });

    await waitFor(() =>
      expect(api.requestsTo("events").at(-1)?.searchParams.get("submission_id")).toBe(
        "sub-7",
      ),
    );
    // The export link is built from the same filter, so a URL that round-trips
    // is also a scope that round-trips.
    expect(screen.getByText("CSV").closest("a")?.getAttribute("href")).toContain(
      "submission_id=sub-7",
    );
  });

  it("round-trips a filter: URL in, same URL out", async () => {
    const api = mockAuditApi();
    renderAudit(<AuditPanel />, { route: "/admin?submission_id=sub-9" });

    // Change something else; the pre-existing filter field must survive.
    fireEvent.change(screen.getByLabelText("Search payload text"), {
      target: { value: "opus" },
    });

    await waitFor(() => {
      const q = api.requestsTo("events").at(-1)!.searchParams;
      expect(q.get("submission_id")).toBe("sub-9");
      expect(q.get("payload_contains")).toBe("opus");
    });
  });

  it("leaves non-filter params in the URL alone", async () => {
    const api = mockAuditApi();
    renderAudit(<AuditPanel />, { route: "/admin?tab=audit&submission_id=sub-1" });

    fireEvent.click(screen.getByText("Clear"));

    await waitFor(() =>
      expect(api.requestsTo("events").at(-1)?.searchParams.has("submission_id")).toBe(
        false,
      ),
    );
    // `tab` is not the audit filter's to delete.
    expect(screen.getByLabelText("Filter by submission id")).toHaveValue("");
  });
});

describe("pinned to one submission (the study record's panel)", () => {
  it("sends the pinned id, locks the field, and ignores a different id in the URL", async () => {
    const api = mockAuditApi();
    // A pasted or stale URL naming ANOTHER submission must not show that
    // submission's trail inside this study's page.
    renderAudit(<AuditPanel submissionId="sub-pinned" />, {
      route: "/studies/s1?submission_id=sub-other",
    });

    await waitFor(() => expect(api.requestsTo("events").length).toBeGreaterThan(0));
    expect(api.requestsTo("events").at(-1)!.searchParams.get("submission_id")).toBe("sub-pinned");
    const field = screen.getByLabelText("Filter by submission id");
    expect(field).toHaveValue("sub-pinned");
    expect(field).toBeDisabled();
    expect(screen.getByText("CSV").closest("a")?.getAttribute("href")).toContain(
      "submission_id=sub-pinned",
    );
  });

  it("keeps the pin through Clear", async () => {
    const api = mockAuditApi();
    renderAudit(<AuditPanel submissionId="sub-pinned" />, {
      route: "/studies/s1?payload_contains=opus",
    });
    await waitFor(() =>
      expect(api.requestsTo("events").at(-1)?.searchParams.get("payload_contains")).toBe("opus"),
    );
    fireEvent.click(screen.getByText("Clear"));
    await waitFor(() =>
      expect(api.requestsTo("events").at(-1)?.searchParams.has("payload_contains")).toBe(false),
    );
    expect(api.requestsTo("events").at(-1)!.searchParams.get("submission_id")).toBe("sub-pinned");
  });
});
