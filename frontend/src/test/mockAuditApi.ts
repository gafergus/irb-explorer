import { vi } from "vitest";

/** A stub for the five audit endpoints, routed by the last path segment.
 *
 *  Shared by the audit component tests so each one overrides only the
 *  response it is actually about, and so a test that forgets an endpoint
 *  fails loudly (unknown route) rather than hanging on a pending query.
 */
type Handler = unknown | ((url: URL) => unknown);

const DEFAULTS: Record<string, Handler> = {
  facets: { event_types: ["llm.call", "juris.gate_ran"], users: [] },
  summary: {
    total: 0,
    failures: 0,
    by_type: [],
    by_day: [],
    distinct_submissions: 0,
  },
  verify: {
    ok: true,
    rows_checked: 0,
    first_divergent_id: null,
    first_divergent_at: null,
    head_hash: "0".repeat(64),
    seq: 0,
  },
  "export-capability": {
    full: { available: true, reason: null },
    redacted: { available: true, reason: null },
    pdf_max_events: 5000,
  },
  events: { events: [], next_cursor: null, total: 0 },
};

export function mockAuditApi(overrides: Record<string, Handler> = {}) {
  const routes = { ...DEFAULTS, ...overrides };
  const urls: URL[] = [];

  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://test.local");
    urls.push(url);
    const key = url.pathname.split("/").pop() ?? "";
    if (!(key in routes)) throw new Error(`unstubbed audit route: ${url.pathname}`);
    const handler = routes[key];
    const body = typeof handler === "function"
      ? (handler as (u: URL) => unknown)(url)
      : handler;
    return {
      ok: true,
      status: 200,
      json: async () => body,
      text: async () => JSON.stringify(body),
    } as unknown as Response;
  });

  vi.stubGlobal("fetch", fetchMock);
  return {
    urls,
    fetchMock,
    /** Every request made to one endpoint, newest last. */
    requestsTo: (endpoint: string) =>
      urls.filter((u) => u.pathname.endsWith(`/${endpoint}`)),
  };
}

/** One audit row, with only the fields a test cares about spelled out. */
export function auditRow(over: Record<string, unknown> = {}) {
  return {
    id: "evt-1",
    timestamp: "2026-08-02T09:15:00",
    event_type: "llm.call",
    submission_id: null,
    user_id: null,
    user_id_fk: null,
    seq: 1,
    prev_hash: null,
    row_hash: null,
    payload: {},
    ...over,
  };
}
