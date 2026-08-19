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

import { GROUPS } from "./AdminPage";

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
