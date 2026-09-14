/** The copied text goes into email and Word, so it must be prose: no
 *  markdown markers, and the citation in the form a letter would use. */
import { describe, expect, it } from "vitest";

import {
  citationText,
  findingClipboardText,
  outcomeClipboardText,
  plainText,
  stipulationClipboardText,
} from "./clipboardText";

describe("citationText", () => {
  it("turns the corpus key into the form a letter uses", () => {
    expect(citationText("45_CFR_46.111(a)(4)")).toBe("45 CFR 46.111(a)(4)");
    expect(citationText("21_CFR_50.25")).toBe("21 CFR 50.25");
    expect(citationText(null)).toBeNull();
  });
});

describe("plainText", () => {
  it("strips the markdown a rendered letter carries", () => {
    const letter = [
      "# IRB Determination — Contingent Approval",
      "",
      "**Date:** 2026-09-14",
      "**To:** Dr. Example",
      "",
      "The IRB reviewed the study under the **expedited** pathway and *may* approve it.",
      "",
      "## Stipulations Requiring Response",
      "",
      "1. Add the risks of the blood draw (see `45 CFR 46.111(a)(4)`).",
      "2. Clarify who obtains consent.",
      "",
      "---",
      "",
      "> Please respond by [the portal](https://example.org/portal).",
    ].join("\n");

    expect(plainText(letter)).toBe(
      [
        "IRB Determination — Contingent Approval",
        "",
        "Date: 2026-09-14",
        "To: Dr. Example",
        "",
        "The IRB reviewed the study under the expedited pathway and may approve it.",
        "",
        "Stipulations Requiring Response",
        "",
        "1. Add the risks of the blood draw (see 45 CFR 46.111(a)(4)).",
        "2. Clarify who obtains consent.",
        "",
        "Please respond by the portal.",
      ].join("\n"),
    );
  });

  it("leaves signature lines and escaped blanks alone", () => {
    // A consent form is made of fill-in blanks. Those are content, not
    // emphasis, and an escaped blank is the parser's doing (see CLAUDE.md,
    // "The parser damages text").
    expect(plainText("Signature: ________  Date: \\_\\_\\_\\_")).toBe(
      "Signature: ________  Date: ____",
    );
    expect(plainText("study_title and snake_case_ids")).toBe(
      "study_title and snake_case_ids",
    );
  });
});

describe("findingClipboardText", () => {
  it("composes text, quoted evidence and citation on their own lines", () => {
    expect(
      findingClipboardText({
        finding_text: "The consent form omits the risks of the blood draw.",
        status: "pending",
        severity: "major",
        evidence_excerpt: "  A blood sample will be collected at each visit.  ",
        citation_section_id: "45_CFR_46.111(a)(4)",
      }),
    ).toBe(
      [
        "Finding (major): The consent form omits the risks of the blood draw.",
        'Evidence: "A blood sample will be collected at each visit."',
        "Citation: 45 CFR 46.111(a)(4)",
      ].join("\n"),
    );
  });

  it("uses the analyst's edit once the finding is modified", () => {
    expect(
      findingClipboardText({
        finding_text: "model wording",
        modified_text: "analyst wording",
        status: "modified",
        severity: "minor",
        evidence_excerpt: null,
        citation_section_id: null,
      }),
    ).toBe("Finding (minor): analyst wording");
  });

  it("does not use a stale edit on a finding that is not in the modified state", () => {
    // A rejected-then-reopened finding can still carry modified_text; the
    // screen shows finding_text, and the clipboard must match the screen.
    expect(
      findingClipboardText({
        finding_text: "model wording",
        modified_text: "old edit",
        status: "pending",
        severity: "major",
      }),
    ).toBe("Finding (major): model wording");
  });
});

describe("stipulationClipboardText", () => {
  it("numbers the stipulation and parenthesises its citation", () => {
    expect(stipulationClipboardText(2, "Clarify who obtains consent. ", "45_CFR_46.116")).toBe(
      "2. Clarify who obtains consent. (45 CFR 46.116)",
    );
    expect(stipulationClipboardText(1, "No citation yet", "")).toBe("1. No citation yet");
  });
});

describe("outcomeClipboardText", () => {
  it("adds the rationale only when one was recorded", () => {
    expect(outcomeClipboardText("Contingent (modifications required)", "  ")).toBe(
      "Determination: Contingent (modifications required)",
    );
    expect(outcomeClipboardText("Approved", "Risks are minimal.")).toBe(
      "Determination: Approved\nRationale: Risks are minimal.",
    );
  });
});
