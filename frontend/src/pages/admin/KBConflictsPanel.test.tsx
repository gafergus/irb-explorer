/**
 * The Conflicts panel: both quotes visible, Confirm and Dismiss reach the
 * right endpoints, a dismissal cannot be sent without a reason, and the
 * document-row summary says what an administrator has to act on.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

import type { components } from "@/api/types.gen";
import {
  ConflictCheckStatus,
  KBConflictsPanel,
  conflictSummary,
} from "./KBConflictsPanel";

type KBConflictOut = components["schemas"]["KBConflictOut"];

function conflict(over: Partial<KBConflictOut> = {}): KBConflictOut {
  return {
    id: "c1",
    kb_chunk_id: "ch1",
    kb_document_id: "d1",
    section_id: "45_CFR_46.110",
    citation: "45 CFR 46.110",
    kind: "permits_forbidden",
    policy_quote: "greater than minimal risk",
    regulation_quote: "no more than minimal risk",
    rationale: "The policy permits expedited review above the risk ceiling.",
    detected_at: "2026-09-14T12:00:00",
    corpus_version: "test",
    disposition: "open",
    dispositioned_by_name: null,
    dispositioned_at: null,
    dismissal_reason: null,
    chunk_heading: "Expedited review",
    chunk_seq: 0,
    ...over,
  };
}

function jsonResponse(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

function mockApi(rows: KBConflictOut[]) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://test.local");
    const method = (init?.method ?? "GET").toUpperCase();
    if (method === "GET" && url.pathname === "/api/admin/kb/documents/d1/conflicts") {
      return jsonResponse(200, rows);
    }
    const m = url.pathname.match(
      /^\/api\/admin\/kb\/documents\/d1\/conflicts\/([^/]+)\/(confirm|dismiss)$/,
    );
    if (m && method === "POST") {
      const body = init?.body ? JSON.parse(String(init.body)) : null;
      calls.push({ method, path: url.pathname, body });
      const target = rows.find((r) => r.id === m[1])!;
      target.disposition = m[2] === "confirm" ? "confirmed" : "dismissed";
      target.dismissal_reason = body?.reason ?? null;
      return jsonResponse(200, target);
    }
    throw new Error(`unexpected ${method} ${url.pathname}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  return { calls };
}

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <KBConflictsPanel documentId="d1" />
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("KBConflictsPanel", () => {
  it("shows both quotes, the citation, the kind and the rationale", async () => {
    mockApi([conflict()]);
    renderPanel();
    expect(await screen.findByText(/greater than minimal risk/)).toBeTruthy();
    expect(screen.getByText(/no more than minimal risk/)).toBeTruthy();
    expect(screen.getAllByText("45 CFR 46.110").length).toBeGreaterThan(0);
    expect(screen.getByText(/Permits what the regulation forbids/)).toBeTruthy();
    expect(screen.getByText(/above the risk ceiling/)).toBeTruthy();
    expect(screen.getByText(/flagged 2026-09-14/)).toBeTruthy();
  });

  it("says so when there are none", async () => {
    mockApi([]);
    renderPanel();
    expect(
      await screen.findByText(/No conflicts with the regulation were found/),
    ).toBeTruthy();
  });

  it("confirms through the confirm endpoint", async () => {
    const api = mockApi([conflict()]);
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(api.calls).toHaveLength(1));
    expect(api.calls[0].path).toBe("/api/admin/kb/documents/d1/conflicts/c1/confirm");
    expect(await screen.findByText("confirmed")).toBeTruthy();
  });

  it("dismisses only with a reason, and sends it", async () => {
    const api = mockApi([conflict()]);
    renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Dismiss…" }));
    const send = screen.getByRole("button", { name: "Dismiss" });
    expect((send as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Why is this not a conflict/), {
      target: { value: "Stricter than § 46.110, not in conflict with it." },
    });
    fireEvent.click(send);
    await waitFor(() => expect(api.calls).toHaveLength(1));
    expect(api.calls[0].path).toBe("/api/admin/kb/documents/d1/conflicts/c1/dismiss");
    expect(api.calls[0].body).toEqual({
      reason: "Stricter than § 46.110, not in conflict with it.",
    });
    expect(await screen.findByText(/Stricter than § 46.110/)).toBeTruthy();
  });

  it("shows who decided and why on a decided row", async () => {
    mockApi([
      conflict({
        disposition: "dismissed",
        dispositioned_by_name: "Dana Admin",
        dispositioned_at: "2026-09-14T13:00:00",
        dismissal_reason: "Predates the 2018 rule.",
      }),
    ]);
    renderPanel();
    expect(await screen.findByText(/Dismissed by Dana Admin on 2026-09-14/)).toBeTruthy();
    expect(screen.getByText(/Predates the 2018 rule/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Dismiss…" })).toBeNull();
  });
});

describe("conflictSummary", () => {
  it("is silent with nothing to act on", () => {
    expect(conflictSummary({ open_conflict_count: 0, confirmed_conflict_count: 0 })).toBeNull();
  });
  it("counts what was found and what is still open", () => {
    expect(conflictSummary({ open_conflict_count: 1, confirmed_conflict_count: 0 })).toBe(
      "1 conflict found",
    );
    expect(conflictSummary({ open_conflict_count: 2, confirmed_conflict_count: 1 })).toBe(
      "3 conflicts found (2 open)",
    );
    expect(conflictSummary({ open_conflict_count: 0, confirmed_conflict_count: 2 })).toBe(
      "2 confirmed conflicts",
    );
  });
});

describe("ConflictCheckStatus", () => {
  it("renders nothing when the check finished", () => {
    const { container } = render(<ConflictCheckStatus status="done" detail={null} />);
    expect(container.textContent).toBe("");
  });
  it("names a capped or unavailable check as incomplete, with the detail", () => {
    render(<ConflictCheckStatus status="capped" detail="Checked 5 of 9 passages." />);
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toContain("may be incomplete");
    expect(alert.textContent).toContain("Checked 5 of 9 passages.");
  });
  it("calls an unavailable check a configuration problem, not a clean result", () => {
    render(<ConflictCheckStatus status="unavailable" detail="No embedding pack." />);
    expect(screen.getByRole("alert").textContent).toContain("not a clean result");
  });
  it("offers to run the check wherever it has not finished, and not while it runs", () => {
    // Functional test W3: an import with no embedding pack left the document
    // on `unavailable` with nothing on the screen to do about it after the
    // pack was installed. The button is the way back from every stopped state.
    for (const status of ["pending", "unavailable", "capped", "failed"]) {
      const onRun = vi.fn();
      const { unmount } = render(
        <ConflictCheckStatus status={status} detail="why" onRun={onRun} />,
      );
      fireEvent.click(screen.getByRole("button", { name: /run the regulation check/i }));
      expect(onRun).toHaveBeenCalledTimes(1);
      unmount();
    }
    render(<ConflictCheckStatus status="running" detail={null} onRun={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /run the regulation check/i })).toBeNull();
  });
});
