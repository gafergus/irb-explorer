import { describe, it, expect, afterEach, vi } from "vitest";
import { screen, fireEvent } from "@testing-library/react";
import {
  auditExportUrl,
  auditFilterParams,
  auditFilterFromParams,
  EMPTY_AUDIT_FILTER,
} from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { AuditFilterBar, endOfDay } from "./AuditFilterBar";
import { mockAuditApi } from "@/test/mockAuditApi";
import { renderAudit } from "@/test/renderAudit";

const FILTER: AuditFilterState = {
  event_types: ["juris.*", "llm.call"],
  submission_id: "sub-1",
  payload_contains: "opus",
};

describe("auditFilterParams", () => {
  it("repeats event_types so the backend binds them as a list", () => {
    const p = auditFilterParams(FILTER);
    expect(p.getAll("event_types")).toEqual(["juris.*", "llm.call"]);
  });

  it("omits absent fields rather than sending empty strings", () => {
    const p = auditFilterParams(EMPTY_AUDIT_FILTER);
    expect(p.has("submission_id")).toBe(false);
    expect(p.has("start")).toBe(false);
  });
});

describe("auditExportUrl", () => {
  it("carries the SAME filter the browse query uses", () => {
    // This is the frontend half of "what you see is what you download":
    // the export URL must not drift from the params the events query sends.
    const browse = auditFilterParams(FILTER);
    const url = new URL(auditExportUrl(FILTER, "csv", "full"), "http://x");
    for (const key of new Set(browse.keys())) {
      expect(url.searchParams.getAll(key)).toEqual(browse.getAll(key));
    }
  });

  it("adds format and redaction without disturbing the filter", () => {
    const url = new URL(auditExportUrl(FILTER, "jsonl", "redacted"), "http://x");
    expect(url.searchParams.get("format")).toBe("jsonl");
    expect(url.searchParams.get("redaction")).toBe("redacted");
    expect(url.searchParams.get("submission_id")).toBe("sub-1");
  });
});

// --- The end-date bound ------------------------------------------------------
//
// `<input type="date">` emits "2026-08-02"; the API parses that to midnight
// and applies `timestamp <= end`. Left alone, From = To returned ZERO events
// and a July export silently omitted all of July 31 while the manifest
// claimed the full range. On a compliance record that is the worst available
// failure — the shortfall is invisible.

/** Does `filt` include an event at `ts`? Same bounds the server applies. */
function covers(filt: AuditFilterState, ts: string): boolean {
  const t = new Date(ts).getTime();
  const startOk = !filt.start || t >= new Date(filt.start).getTime();
  const endOk = !filt.end || t <= new Date(filt.end).getTime();
  return startOk && endOk;
}

describe("end-date bound", () => {
  it("widens a date to the end of that day", () => {
    expect(endOfDay("2026-08-02")).toBe("2026-08-02T23:59:59.999");
    expect(endOfDay("")).toBeUndefined();
  });

  it("From = To covers that whole day, not just its first instant", () => {
    const filt: AuditFilterState = {
      start: "2026-08-02",
      end: endOfDay("2026-08-02"),
      event_types: [],
    };
    expect(covers(filt, "2026-08-02T00:00:00")).toBe(true);
    expect(covers(filt, "2026-08-02T14:32:07")).toBe(true);
    expect(covers(filt, "2026-08-02T23:59:59")).toBe(true);
    expect(covers(filt, "2026-08-03T00:00:00")).toBe(false);
  });

  it("a month range includes its final day", () => {
    const july: AuditFilterState = {
      start: "2026-07-01",
      end: endOfDay("2026-07-31"),
      event_types: [],
    };
    expect(covers(july, "2026-07-31T18:00:00")).toBe(true); // the omitted day
    expect(covers(july, "2026-08-01T00:00:01")).toBe(false);
  });

  it("the To input emits an end-of-day bound; From stays at midnight", () => {
    mockAuditApi();
    const onChange = vi.fn();
    renderAudit(
      <AuditFilterBar value={EMPTY_AUDIT_FILTER} onChange={onChange} total={0} />,
    );

    fireEvent.change(screen.getByLabelText("Filter to date"), {
      target: { value: "2026-08-02" },
    });
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ end: "2026-08-02T23:59:59.999" }),
    );

    fireEvent.change(screen.getByLabelText("Filter from date"), {
      target: { value: "2026-08-02" },
    });
    expect(onChange).toHaveBeenLastCalledWith(
      expect.objectContaining({ start: "2026-08-02" }),
    );
  });

  it("shows the operator which clock the bounds are in", () => {
    // Timestamps are naive UTC in the database; the date input is a local
    // wall-clock date. Unlabelled, the operator compares two clocks.
    mockAuditApi();
    renderAudit(
      <AuditFilterBar value={EMPTY_AUDIT_FILTER} onChange={vi.fn()} total={0} />,
    );
    expect(screen.getByText(/From \(UTC\)/)).toBeInTheDocument();
    expect(screen.getByText(/To \(inclusive, UTC\)/)).toBeInTheDocument();
  });

  it("round-trips the widened bound through the URL unchanged", () => {
    const filt: AuditFilterState = {
      start: "2026-07-01",
      end: endOfDay("2026-07-31"),
      event_types: [],
    };
    expect(auditFilterFromParams(auditFilterParams(filt)).end).toBe(filt.end);
  });
});

afterEach(() => vi.unstubAllGlobals());
