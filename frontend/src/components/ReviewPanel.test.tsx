/** A finding leaves Stage 4 by being pasted into an email to the PI. One
 *  button on the finding does that, and what it copies is the three things
 *  the analyst would otherwise select by hand: the text, the evidence, and
 *  the citation in the form a letter uses. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ useReview: vi.fn() }));

vi.mock("@/hooks/useReview", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/useReview")>();
  const noop = () => ({ mutate: vi.fn(), isPending: false });
  const empty = () => ({ data: undefined, isLoading: false, error: null });
  return {
    ...actual,
    useReview: mocks.useReview,
    useRunReview: noop,
    useReopenFinding: noop,
    useDisposeFinding: noop,
    useClarificationLetter: empty,
    useDraftClarificationLetter: noop,
    useConfirmClarificationLetter: noop,
  };
});

// Provenance, feedback and context hooks all fetch; none of them is under
// test here, and a bare fetch in jsdom would only add noise.
vi.mock("@/hooks/useFeedback", () => {
  const noop = () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), isPending: false });
  const empty = () => ({ data: undefined, isLoading: false, error: null });
  return {
    useElementHistory: empty,
    useRecordFeedback: noop,
    useRerun: noop,
    useDictationCapability: empty,
    useTranscribe: noop,
  };
});
vi.mock("@/hooks/useKB", () => ({
  useCallContext: () => ({ data: undefined, isLoading: false, error: null }),
}));

import { ReviewPanel } from "./ReviewPanel";

const CHECK = {
  id: "chk-1",
  check_id: "informed_consent",
  outcome: "fail_major",
  evidence_excerpt: "A blood sample will be collected at each visit.",
  reasoning: "The consent form does not describe the blood draw.",
  confidence: "high",
  citation_section_id: "45_CFR_46.111(a)(4)",
  prompt_version: "v3",
  llm_call_id: null,
  created_at: "2026-09-14T00:00:00Z",
};

const FINDING = {
  id: "f-1",
  check_id: "informed_consent",
  severity: "major",
  status: "pending",
  finding_text: "The consent form omits the risks of the blood draw.",
  modified_text: null,
  clarification_request: null,
  evidence_excerpt: "A blood sample will be collected at each visit.",
  citation_section_id: "45_CFR_46.111(a)(4)",
  analyst_reason_code: null,
  analyst_decided_at: null,
  created_at: "2026-09-14T00:00:00Z",
  lint_flags: [],
};

function renderPanel(finding: Record<string, unknown> = FINDING) {
  mocks.useReview.mockReturnValue({
    data: {
      submission_id: "sub-1",
      review_type: "convened_initial",
      running: false,
      current_step: null,
      checks_done: 1,
      checks_expected: 1,
      checks: [CHECK],
      required_docs: null,
      findings: [finding],
      stage_applicability: "applicable",
      stage_entered_at: null,
      stage_completed_at: null,
      completion: {
        complete: false,
        total_checks: 1,
        checks_expected: 1,
        checks_missing: 0,
        findings_total: 1,
        findings_pending: 1,
        findings_terminal: 0,
      },
    },
    isLoading: false,
    error: null,
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ReviewPanel submissionId="sub-1" studyId="study-1" reviewApplicable />
    </QueryClientProvider>,
  );
}

describe("ReviewPanel — copy a finding", () => {
  let writeText: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    mocks.useReview.mockReset();
    writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
  });
  afterEach(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  });

  it("copies text, evidence and citation as an analyst would paste them", async () => {
    renderPanel();
    await userEvent.click(screen.getByRole("button", { name: "Copy finding" }));
    expect(writeText).toHaveBeenCalledWith(
      [
        "Finding (major): The consent form omits the risks of the blood draw.",
        'Evidence: "A blood sample will be collected at each visit."',
        "Citation: 45 CFR 46.111(a)(4)",
      ].join("\n"),
    );
  });

  it("copies the analyst's wording once the finding has been modified", async () => {
    renderPanel({
      ...FINDING,
      status: "modified",
      modified_text: "Add the risks of venipuncture to the consent form.",
      analyst_decided_at: "2026-09-14T00:00:00Z",
    });
    await userEvent.click(screen.getByRole("button", { name: "Copy finding" }));
    expect(writeText.mock.calls[0][0]).toMatch(
      /^Finding \(major\): Add the risks of venipuncture to the consent form\./,
    );
  });
});
