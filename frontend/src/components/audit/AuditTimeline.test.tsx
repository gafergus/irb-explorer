import { describe, it, expect, afterEach, vi } from "vitest";
import { screen, fireEvent, waitFor } from "@testing-library/react";
import { AuditTimeline } from "./AuditTimeline";
import { EMPTY_AUDIT_FILTER } from "@/hooks/useAdmin";
import { auditRow, mockAuditApi } from "@/test/mockAuditApi";
import { renderAudit } from "@/test/renderAudit";

afterEach(() => vi.unstubAllGlobals());

/** Two pages of a 3-event result, served by cursor. */
function pagedEvents() {
  return (url: URL) => {
    const cursor = url.searchParams.get("cursor");
    if (!cursor) {
      return {
        events: [auditRow({ id: "a", seq: 3 }), auditRow({ id: "b", seq: 2 })],
        next_cursor: "2",
        total: 3,
      };
    }
    return {
      events: [auditRow({ id: "c", seq: 1, event_type: "juris.gate_ran" })],
      next_cursor: null,
      total: 3,
    };
  };
}

describe("AuditTimeline", () => {
  it("says how many of the total are on screen", async () => {
    mockAuditApi({ events: pagedEvents() });
    renderAudit(<AuditTimeline filter={EMPTY_AUDIT_FILTER} />);
    // 100-of-1,284 shown with no notice reads as "that is the record".
    await waitFor(() => expect(screen.getByText(/Showing 2 of 3 events/)).toBeInTheDocument());
  });

  it("fetches the next page and APPENDS it", async () => {
    const api = mockAuditApi({ events: pagedEvents() });
    renderAudit(<AuditTimeline filter={EMPTY_AUDIT_FILTER} />);

    await waitFor(() => expect(screen.getByText("Load more")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Load more"));

    // The second request carries the cursor the first page returned...
    await waitFor(() =>
      expect(api.requestsTo("events").at(-1)?.searchParams.get("cursor")).toBe("2"),
    );
    // ...and the new row joins the old ones rather than replacing them.
    await waitFor(() => expect(screen.getByText("juris.gate_ran")).toBeInTheDocument());
    expect(screen.getAllByText("llm.call")).toHaveLength(2);
    expect(screen.getByText(/Showing 3 of 3 events/)).toBeInTheDocument();
  });

  it("drops the control once next_cursor is null", async () => {
    const api = mockAuditApi({ events: pagedEvents() });
    renderAudit(<AuditTimeline filter={EMPTY_AUDIT_FILTER} />);

    await waitFor(() => expect(screen.getByText("Load more")).toBeInTheDocument());
    fireEvent.click(screen.getByText("Load more"));

    await waitFor(() => expect(screen.queryByText("Load more")).toBeNull());
    expect(api.requestsTo("events")).toHaveLength(2); // exhausted, not looping
  });

  it("never offers Load more when the first page is the last", async () => {
    mockAuditApi({
      events: { events: [auditRow()], next_cursor: null, total: 1 },
    });
    renderAudit(<AuditTimeline filter={EMPTY_AUDIT_FILTER} />);
    await waitFor(() => expect(screen.getByText(/Showing 1 of 1 events/)).toBeInTheDocument());
    expect(screen.queryByText("Load more")).toBeNull();
  });

  it("labels its timestamps as UTC", async () => {
    mockAuditApi({ events: { events: [auditRow()], next_cursor: null, total: 1 } });
    renderAudit(<AuditTimeline filter={EMPTY_AUDIT_FILTER} />);
    await waitFor(() => expect(screen.getByText("Timestamps in UTC")).toBeInTheDocument());
  });
});
