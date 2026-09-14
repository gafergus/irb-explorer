/** The queue table — SME round two, item 4 (2026-09-14).
 *
 *  What is pinned: the default order is oldest first; sorting by any column
 *  works and keeps "no value" rows last in either direction; the assign
 *  control appears only when the caller may assign; Claim appears only on
 *  rows nobody holds; a live run is visible on its row.
 */
import { describe, it, expect, vi } from "vitest";
import { fireEvent, screen, within } from "@testing-library/react";

import { renderWithProviders } from "@/test/utils";
import type { QueueRow } from "@/hooks/useQueue";
import { formatAge } from "@/hooks/useQueue";

import { QueueTable, sortRows } from "./QueueTable";
import { assignableUsers } from "./QueuePanel";

function row(over: Partial<QueueRow> & { submission_id: string }): QueueRow {
  return {
    submission_kind: "initial",
    study_id: `study-${over.submission_id}`,
    study_title: `Study ${over.submission_id}`,
    protocol_number: null,
    pi_name: "Dr. PI",
    study_status: "active",
    assignee_id: null,
    assignee_name: null,
    assigned_at: null,
    current_stage: "intake",
    stage_since: "2026-09-01T09:00:00",
    settled: false,
    created_at: "2026-09-01T09:00:00",
    live_run: false,
    ...over,
  };
}

const ROWS: QueueRow[] = [
  row({ submission_id: "b", created_at: "2026-09-02T00:00:00", protocol_number: "IRB-2", assignee_id: "u1", assignee_name: "Dana" }),
  row({ submission_id: "a", created_at: "2026-09-01T00:00:00", protocol_number: null }),
  row({ submission_id: "c", created_at: "2026-09-03T00:00:00", protocol_number: "IRB-10", current_stage: "review", live_run: true }),
];

describe("sortRows", () => {
  it("defaults to oldest first", () => {
    expect(sortRows(ROWS, { key: "created_at", dir: "asc" }).map((r) => r.submission_id)).toEqual(["a", "b", "c"]);
  });

  it("keeps rows with no value last in either direction", () => {
    const asc = sortRows(ROWS, { key: "protocol_number", dir: "asc" }).map((r) => r.submission_id);
    const desc = sortRows(ROWS, { key: "protocol_number", dir: "desc" }).map((r) => r.submission_id);
    // Numeric-aware: IRB-2 before IRB-10.
    expect(asc).toEqual(["b", "c", "a"]);
    expect(desc).toEqual(["c", "b", "a"]);
  });

  it("orders stages by the pipeline, not alphabetically", () => {
    const sorted = sortRows(ROWS, { key: "current_stage", dir: "asc" }).map((r) => r.current_stage);
    expect(sorted).toEqual(["intake", "intake", "review"]);
  });

  it("does not mutate its input", () => {
    const before = ROWS.map((r) => r.submission_id);
    sortRows(ROWS, { key: "study_title", dir: "desc" });
    expect(ROWS.map((r) => r.submission_id)).toEqual(before);
  });
});

describe("QueueTable", () => {
  it("renders oldest first, links each row to its study, and marks a live run", () => {
    renderWithProviders(<QueueTable rows={ROWS} />);
    const bodies = screen.getAllByRole("row").slice(1);
    expect(bodies.map((r) => r.getAttribute("data-testid"))).toEqual([
      "queue-row-a",
      "queue-row-b",
      "queue-row-c",
    ]);
    expect(within(bodies[0]).getByRole("link", { name: "Study a" })).toHaveAttribute("href", "/studies/study-a");
    expect(within(screen.getByTestId("queue-row-c")).getByText("run in progress")).toBeInTheDocument();
    expect(within(screen.getByTestId("queue-row-a")).queryByText("run in progress")).toBeNull();
    // Assignee as text when nobody may assign.
    expect(within(screen.getByTestId("queue-row-b")).getByText("Dana")).toBeInTheDocument();
    expect(within(screen.getByTestId("queue-row-a")).getByText("unassigned")).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).toBeNull();
  });

  it("re-sorts when a column header is clicked, and flips on the second click", () => {
    renderWithProviders(<QueueTable rows={ROWS} />);
    const header = screen.getByRole("button", { name: /Protocol #/ });
    fireEvent.click(header);
    let ids = screen.getAllByRole("row").slice(1).map((r) => r.getAttribute("data-testid"));
    expect(ids).toEqual(["queue-row-b", "queue-row-c", "queue-row-a"]);
    expect(header).toHaveAttribute("aria-sort", "ascending");
    fireEvent.click(header);
    ids = screen.getAllByRole("row").slice(1).map((r) => r.getAttribute("data-testid"));
    expect(ids).toEqual(["queue-row-c", "queue-row-b", "queue-row-a"]);
    expect(header).toHaveAttribute("aria-sort", "descending");
  });

  it("offers an assign select per row to an admin, and clears via the blank option", async () => {
    const onAssign = vi.fn(async () => ({}));
    const onClear = vi.fn(async () => ({}));
    renderWithProviders(
      <QueueTable
        rows={ROWS}
        assignables={[
          { id: "u1", label: "Dana" },
          { id: "u2", label: "Eli" },
        ]}
        onAssign={onAssign}
        onClear={onClear}
      />,
    );
    const selectA = within(screen.getByTestId("queue-row-a")).getByRole("combobox");
    expect(selectA).toHaveValue("");
    fireEvent.change(selectA, { target: { value: "u2" } });
    expect(onAssign).toHaveBeenCalledWith("a", "u2");

    const selectB = within(screen.getByTestId("queue-row-b")).getByRole("combobox");
    expect(selectB).toHaveValue("u1");
    fireEvent.change(selectB, { target: { value: "" } });
    expect(onClear).toHaveBeenCalledWith("b");
  });

  it("keeps a snapshot name selectable when its holder is no longer assignable", () => {
    const rows = [row({ submission_id: "z", assignee_id: "gone", assignee_name: "Former Analyst" })];
    renderWithProviders(
      <QueueTable rows={rows} assignables={[{ id: "u1", label: "Dana" }]} onAssign={async () => ({})} />,
    );
    const select = screen.getByRole("combobox");
    expect(select).toHaveValue("gone");
    expect(within(select).getByText("Former Analyst")).toBeInTheDocument();
  });

  it("shows Claim only on rows nobody holds, and says 'yours' on the caller's", () => {
    const onClaim = vi.fn(async () => ({}));
    const rows = [
      row({ submission_id: "free" }),
      row({ submission_id: "mine", assignee_id: "me", assignee_name: "Me" }),
      row({ submission_id: "theirs", assignee_id: "u9", assignee_name: "Someone" }),
    ];
    renderWithProviders(<QueueTable rows={rows} onClaim={onClaim} currentUserId="me" />);
    expect(within(screen.getByTestId("queue-row-free")).getByRole("button", { name: "Claim" })).toBeInTheDocument();
    expect(within(screen.getByTestId("queue-row-mine")).queryByRole("button", { name: "Claim" })).toBeNull();
    expect(within(screen.getByTestId("queue-row-mine")).getByText("yours")).toBeInTheDocument();
    expect(within(screen.getByTestId("queue-row-theirs")).queryByRole("button", { name: "Claim" })).toBeNull();
    fireEvent.click(within(screen.getByTestId("queue-row-free")).getByRole("button", { name: "Claim" }));
    expect(onClaim).toHaveBeenCalledWith("free");
  });

  it("says so when nothing is waiting", () => {
    renderWithProviders(<QueueTable rows={[]} emptyText="Nothing is open." />);
    expect(screen.getByText("Nothing is open.")).toBeInTheDocument();
  });
});

describe("assignableUsers", () => {
  it("offers only members of IRB Review, labelled, admins marked, sorted", () => {
    const users = [
      { id: "c", email: "c@x", display_name: "Cara", module_roles: { consent: "admin" } },
      { id: "b", email: "b@x", display_name: "Bea", module_roles: { irb_review: "admin" } },
      { id: "a", email: "a@x", display_name: null, module_roles: { irb_review: "analyst" } },
    ];
    // Only the fields `assignableUsers` reads are supplied.
    expect(assignableUsers(users as never)).toEqual([
      { id: "a", label: "a@x" },
      { id: "b", label: "Bea (admin)" },
    ]);
  });
});

describe("formatAge", () => {
  const now = new Date("2026-09-14T12:00:00Z");
  it("is coarse and treats a naive timestamp as UTC", () => {
    expect(formatAge("2026-09-14T11:59:40", now)).toBe("under a minute");
    expect(formatAge("2026-09-14T11:15:00", now)).toBe("45m");
    expect(formatAge("2026-09-14T09:45:00", now)).toBe("2h 15m");
    expect(formatAge("2026-09-14T10:00:00Z", now)).toBe("2h");
    expect(formatAge("2026-09-11T08:00:00", now)).toBe("3d 4h");
    expect(formatAge("2026-09-07T12:00:00", now)).toBe("7d");
  });
  it("never goes negative on a clock skew", () => {
    expect(formatAge("2026-09-14T12:05:00", now)).toBe("under a minute");
  });
});
