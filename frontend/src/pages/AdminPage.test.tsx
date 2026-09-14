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
import type { Module, ModuleRole } from "@/api/roles";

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

  it("reduces the top row to five, and the queue comes first", () => {
    // Four groups on 2026-08-19; the Queue joined on 2026-09-14 as the
    // landing group, ahead of Setup — the one screen an IRB office opens
    // every morning should not be behind the one it configures once.
    expect(Object.keys(GROUPS)).toHaveLength(5);
    expect(Object.keys(GROUPS)[0]).toBe("queue");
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

/** The four sections behind `require_module_admin(Module.IRB_REVIEW)` —
 *  `src/api/admin/__init__.py`'s `irb_router`. The queue joined on
 *  2026-09-14: every analyst's workload is a staffing view of IRB Review's
 *  own work.
 *
 *  Audit was briefly a fourth, on 2026-09-04, and left again the same day:
 *  once migration 0030 gave every audit row a module, the trail stopped
 *  belonging to one module and the filter — not the door — became what
 *  decides who sees what.
 *
 *  This list is the frontend's copy of a server fact, so it is written out
 *  literally rather than derived from `GROUPS` — a test that read the answer
 *  off the thing it is checking would pass no matter what `GROUPS` said. */
const IRB_ONLY_TABS = ["queue", "kb", "calibration", "documents"];

/** The sections behind `require_system_admin` — `api/admin/__init__.py`'s
 *  install-wide `router`. Every one of these was reachable by an admin of ANY
 *  module until 2026-09-04, which is how a Consent-only admin could set this
 *  install's LLM provider and repoint its IdP. Written out literally, same
 *  reason as above. */
const SYSTEM_ONLY_TABS = [
  "auth",
  "llm",
  "feedback",
  "storage",
  "environment",
  // Which modules this install runs — `api/admin/modules.py`, gated on
  // `require_system_admin` for the same reason the rest of this list is: it
  // names every module in the release.
  "modules",
  "vendor",
  "components",
  "retention",
  "signal",
];

/** The sections behind `require_any_module_admin` — any admin may open them,
 *  and something else decides what they see once inside: `_must_administer`
 *  per module for Users, and the caller's audit scopes for Audit.
 *
 *  `visibleTabs` does not filter these at all, because it runs only after
 *  `AdminPage`'s own `!anyAdmin` early return — an analyst never reaches the
 *  panel, so a per-tab check here would be a second copy of that one. The
 *  server says the same thing twice for the same reason: the gate refuses,
 *  and `visible_scopes` would return `[]` if it did not.
 *
 *  Exactly two, and the "classified" test below asserts the whole partition,
 *  so a third tab drifting into this bucket — offered to every module admin
 *  with nothing narrowing its content — fails rather than ships. */
const ANY_ADMIN_TABS = ["users", "audit"];

function shownTo(
  moduleRoles: Partial<Record<Module, ModuleRole>> | undefined,
  systemAdmin = false,
): string[] {
  return Object.values(GROUPS).flatMap((g) =>
    visibleTabs(g.tabs, moduleRoles, systemAdmin).map((t) => t.value),
  );
}

describe("every tab is classified", () => {
  it("puts each tab in exactly one of the three buckets", () => {
    // The lists above are hand-written copies of a server fact, so the thing
    // that can rot is a tab appearing in GROUPS and in none of them — it
    // would then be offered to everyone by `visibleTabs`'s default branch
    // and nobody would notice until a 403 in the browser.
    const classified = [
      ...IRB_ONLY_TABS,
      ...SYSTEM_ONLY_TABS,
      ...ANY_ADMIN_TABS,
    ];
    expect(new Set(classified).size).toBe(classified.length);
    expect([...allTabs].sort()).toEqual([...classified].sort());
  });
});

describe("tabs a caller cannot reach are not offered", () => {
  it("hides every IRB-Review-owned tab from an admin of another module", () => {
    // Mutation: drop `moduleAdmin: "irb_review"` from any of the three tabs in
    // GROUPS, or make `visibleTabs` return `tabs` unfiltered — either shows
    // the tab to a Consent-only admin and fails here.
    const shown = shownTo({ consent: "admin" });
    for (const value of IRB_ONLY_TABS) {
      expect(shown).not.toContain(value);
    }
    // The other half: what a module admin CAN still reach. Without this, a
    // `visibleTabs` that returned `[]` unconditionally would pass above.
    for (const value of ANY_ADMIN_TABS) {
      expect(shown).toContain(value);
    }
  });

  it("offers the audit trail to an admin of any module, including Consent", () => {
    // The UI half of what migration 0030 fixed. A Consent-only install has
    // exactly one admin, and hiding the Audit tab from them hid their own
    // module's trail — the `OPEN-AUDIT-SCOPE` complaint, re-created in the
    // frontend after the server had stopped making it. What they see through
    // it is scoped server-side; that is `tests/auth/
    // test_audit_scope_visibility.py`, not this file's business.
    //
    // Mutation: put `moduleAdmin: "irb_review"` back on the Audit tab in
    // GROUPS. This fails, and so does the classification test above.
    expect(shownTo({ consent: "admin" })).toContain("audit");
    expect(shownTo({ irb_review: "admin" })).toContain("audit");
  });

  it("hides every install-wide tab from an admin of BOTH modules", () => {
    // The property the whole tier exists for, at the tab layer: two module
    // admin roles do not add up to running the install, so the settings,
    // vendor, retention, signal and components tabs stay hidden.
    //
    // Mutation: drop `systemAdmin: true` from any tab in GROUPS, or make
    // `visibleTabs` ignore the flag. That tab appears here.
    const shown = shownTo({ irb_review: "admin", consent: "admin" });
    for (const value of SYSTEM_ONLY_TABS) {
      expect(shown).not.toContain(value);
    }
    // And what they DO get: their own modules' content, plus staffing.
    for (const value of [...IRB_ONLY_TABS, ...ANY_ADMIN_TABS]) {
      expect(shown).toContain(value);
    }
  });

  it("shows every tab to a system admin holding no module role at all", () => {
    // The waterfall. A system admin's `module_roles` is empty and they reach
    // every router, IRB Review's included.
    //
    // Mutation: remove the `if (systemAdmin) return [...tabs]` early return
    // from `visibleTabs`. Every tab in both other buckets disappears.
    const shown = shownTo({}, true);
    for (const value of allTabs) {
      expect(shown).toContain(value);
    }
  });

  it("hides IRB-Review tabs from an IRB Review analyst, not just from another module", () => {
    // `require_module_admin` 403s an analyst who IS in the module. A filter
    // written as "has any role in irb_review" would pass the tests above and
    // fail this one.
    const shown = shownTo({ irb_review: "analyst" });
    for (const value of IRB_ONLY_TABS) {
      expect(shown).not.toContain(value);
    }
  });

  it("hides everything gated while /auth/me is still unresolved", () => {
    // Fail-closed: no roles known, no system tier claimed.
    const shown = shownTo(undefined);
    for (const value of [...IRB_ONLY_TABS, ...SYSTEM_ONLY_TABS]) {
      expect(shown).not.toContain(value);
    }
  });

  it("keeps the any-admin bucket to exactly the two tabs that filter content", () => {
    // `visibleTabs`'s default branch offers an unflagged tab to everyone who
    // reaches the panel, so a tab landing here by omission is offered to every
    // module admin with nothing narrowing what it shows. That is a decision,
    // and it should be made on purpose rather than by forgetting a flag.
    //
    // Mutation: drop `systemAdmin: true` from any install-wide tab. It falls
    // into this bucket and this fails, naming it.
    const ungated = Object.values(GROUPS).flatMap((g) =>
      g.tabs.filter((t) => !("systemAdmin" in t) && !("moduleAdmin" in t)),
    );
    expect(ungated.map((t) => t.value).sort()).toEqual([...ANY_ADMIN_TABS].sort());
  });
});
