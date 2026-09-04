/** The admin panel's twelve tabs, grouped into four.
 *
 *  Reported 2026-08-19: "less clutter on the admin panel. It has so many tabs
 *  it is hard to understand." Twelve peers in one row give no clue which one
 *  you want, and they read as equally important when they are not —
 *  Authentication is touched on day one, Signal maybe never.
 *
 *  The risk in a change like this is losing something. Nothing was removed,
 *  and this asserts it: every panel that had a tab before still has a home.
 */
import { describe, it, expect } from "vitest";

import { GROUPS, visibleTabs } from "./AdminPage";

/** Every tab value the flat row carried before the regrouping. */
const BEFORE = [
  "auth",
  "storage",
  "llm",
  "environment",
  "retention",
  "users",
  "signal",
  "components",
  "kb",
  "calibration",
  "documents",
  "audit",
];

const allTabs = Object.values(GROUPS).flatMap((g) => g.tabs.map((t) => t.value));

describe("admin grouping", () => {
  it("keeps every section that existed before", () => {
    // A subset check, not equality: the guarantee is that regrouping never
    // LOSES a section. Adding one later (Analyst feedback did, on 2026-08-19)
    // is a normal change and should not fail this.
    for (const value of BEFORE) {
      expect(allTabs).toContain(value);
    }
  });

  it("lists each section exactly once", () => {
    expect(new Set(allTabs).size).toBe(allTabs.length);
  });

  it("reduces the top row to four", () => {
    expect(Object.keys(GROUPS)).toHaveLength(4);
  });

  it("gives every group a hint saying what it is for", () => {
    for (const g of Object.values(GROUPS)) {
      expect(g.hint.length).toBeGreaterThan(20);
      expect(g.label.length).toBeGreaterThan(0);
    }
  });

  it("never leaves a group empty", () => {
    for (const g of Object.values(GROUPS)) {
      expect(g.tabs.length).toBeGreaterThan(0);
    }
  });
});

/** The four sections whose server routers moved to (or always were)
 *  `require_module_admin(Module.IRB_REVIEW)` — `src/api/admin/__init__.py`'s
 *  `irb_router`. Audit joined them on 2026-09-04; the other three were
 *  already there and had the same dead-tab problem unnoticed.
 *
 *  This list is the frontend's copy of a server fact, so it is written out
 *  literally rather than derived from `GROUPS` — a test that read the answer
 *  off the thing it is checking would pass no matter what `GROUPS` said. */
const IRB_ONLY_TABS = ["kb", "calibration", "documents", "audit"];

describe("tabs a caller cannot reach are not offered", () => {
  it("hides every IRB-Review-owned tab from an admin of another module", () => {
    // Mutation: drop `moduleAdmin: "irb_review"` from any of the four tabs in
    // GROUPS, or make `visibleTabs` return `tabs` unfiltered — either shows
    // the tab to a Consent-only admin and fails here.
    const consentOnly = { consent: "admin" } as const;
    const shown = Object.values(GROUPS).flatMap((g) =>
      visibleTabs(g.tabs, consentOnly).map((t) => t.value),
    );
    for (const value of IRB_ONLY_TABS) {
      expect(shown).not.toContain(value);
    }
    // The other half: everything install-wide is still offered. Without this,
    // a `visibleTabs` that returned `[]` unconditionally would pass above.
    expect(shown).toContain("llm");
    expect(shown).toContain("users");
    expect(shown).toContain("vendor");
  });

  it("shows them all to an IRB Review admin", () => {
    const irbAdmin = { irb_review: "admin" } as const;
    const shown = Object.values(GROUPS).flatMap((g) =>
      visibleTabs(g.tabs, irbAdmin).map((t) => t.value),
    );
    for (const value of allTabs) {
      expect(shown).toContain(value);
    }
  });

  it("hides them from an IRB Review analyst, not just from another module", () => {
    // `require_module_admin` 403s an analyst who IS in the module. A filter
    // written as "has any role in irb_review" would pass the two tests above
    // and fail this one.
    const analyst = { irb_review: "analyst" } as const;
    const shown = Object.values(GROUPS).flatMap((g) =>
      visibleTabs(g.tabs, analyst).map((t) => t.value),
    );
    for (const value of IRB_ONLY_TABS) {
      expect(shown).not.toContain(value);
    }
  });

  it("hides them while /auth/me is still unresolved", () => {
    const shown = Object.values(GROUPS).flatMap((g) =>
      visibleTabs(g.tabs, undefined).map((t) => t.value),
    );
    for (const value of IRB_ONLY_TABS) {
      expect(shown).not.toContain(value);
    }
  });
});
