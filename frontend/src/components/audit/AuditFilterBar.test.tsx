import { describe, it, expect } from "vitest";
import { auditExportUrl, auditFilterParams, EMPTY_AUDIT_FILTER } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";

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
