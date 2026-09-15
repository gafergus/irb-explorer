/** Confirmed findings must arrive at Stage 5 as stipulations.
 *
 *  Reported by an SME on 2026-08-19: "The system had several findings which I
 *  confirmed, but when I pushed to stage 5, the determination, none of the
 *  findings were pulled in as stipulations."
 *
 *  Neither half of that path was wrong. The server computed the drafts and
 *  returned them as `draft_stipulations`, with unit tests passing. This
 *  component read `state.stipulations` — the SAVED rows, which are empty on a
 *  determination nobody has filled in yet — and never looked at the drafts.
 *  The only occurrence of `draft_stipulations` anywhere in the frontend was
 *  the generated type definition.
 *
 *  So the analyst confirmed findings, opened Stage 5, and got an empty form,
 *  which is exactly what was reported.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";

const mocks = vi.hoisted(() => ({ useDetermination: vi.fn() }));
vi.mock("@/hooks/useDetermination", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/hooks/useDetermination")>();
  const noop = () => ({ mutate: vi.fn(), isPending: false });
  return {
    ...actual,
    useDetermination: mocks.useDetermination,
    useRunDetermination: noop,
    useDecideDetermination: noop,
    useSetStipulations: noop,
    useDraftLetter: noop,
    useConfirmLetter: noop,
    useSubmitRevision: noop,
    useJudgeStipulation: noop,
    useFinalize: noop,
  };
});

import { DeterminationPanel } from "./DeterminationPanel";

const DRAFTS = [
  {
    seq: 1,
    text: "The consent form is missing the risks associated with the blood draw. Please see the consent form template and add these risks accordingly.",
    citation_section_id: "45_CFR_46.111(a)(4)",
    citation: "45 CFR 46.111(a)(4)",
    source_check_id: "informed_consent",
    source_finding_id: "finding-1",
    severity: "major",
    lint_flags: [],
  },
  {
    seq: 2,
    text: "Please clarify which team members will obtain consent.",
    citation_section_id: "45_CFR_46.111(a)(1)",
    citation: "45 CFR 46.111(a)(1)",
    source_check_id: "risks_minimized",
    source_finding_id: "finding-2",
    severity: "minor",
    lint_flags: [],
  },
];

function state(overrides: Record<string, unknown> = {}) {
  return {
    submission_id: "sub-1",
    suggested_outcome: "contingent",
    outcome: null,
    rationale: null,
    decided_by: null,
    decided_at: null,
    stage_applicability: "applicable",
    stage_completed_at: null,
    stipulations: [],
    draft_stipulations: DRAFTS,
    revision_cycle: 0,
    revisions: [],
    all_stipulations_adequate: false,
    letter: null,
    ...overrides,
  };
}

function renderPanel(data: Record<string, unknown>) {
  mocks.useDetermination.mockReturnValue({ data, isLoading: false, error: null });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <DeterminationPanel submissionId="sub-1" studyId="study-1" reviewComplete />
    </QueryClientProvider>,
  );
}

describe("DeterminationPanel — findings reaching Stage 5", () => {
  beforeEach(() => mocks.useDetermination.mockReset());

  it("seeds the stipulation form from the server's drafts", async () => {
    // The defect: this form came up empty despite confirmed findings.
    renderPanel(state());
    await waitFor(() =>
      expect(
        screen.getByDisplayValue(/missing the risks associated with the blood draw/i),
      ).toBeInTheDocument(),
    );
    expect(
      screen.getByDisplayValue(/which team members will obtain consent/i),
    ).toBeInTheDocument();
  });

  it("carries each draft's citation across, not just its text", async () => {
    // A stipulation without its citation cannot be checked against the
    // regulation it rests on.
    renderPanel(state());
    await waitFor(() =>
      expect(screen.getByDisplayValue("45_CFR_46.111(a)(4)")).toBeInTheDocument(),
    );
  });

  it("prefers saved stipulations over drafts once they exist", async () => {
    // Re-seeding from drafts after the analyst has edited and saved would
    // silently throw their wording away.
    const saved = [
      { id: "s1", seq: 1, text: "Analyst-edited stipulation.", citation_section_id: null, adequacy: null, lint_flags: [] },
    ];
    renderPanel(state({ stipulations: saved }));
    await waitFor(() =>
      expect(screen.getByDisplayValue("Analyst-edited stipulation.")).toBeInTheDocument(),
    );
    expect(
      screen.queryByDisplayValue(/missing the risks associated/i),
    ).not.toBeInTheDocument();
  });

  it("shows an empty form when there is genuinely nothing to stipulate", async () => {
    // A clean review heading for plain approval must not invent rows.
    renderPanel(state({ draft_stipulations: [], suggested_outcome: "approved" }));
    await waitFor(() =>
      expect(
        screen.queryByDisplayValue(/missing the risks associated/i),
      ).not.toBeInTheDocument(),
    );
  });
});

/** SME round two, item 5: "copy paste should be added as a feature."
 *
 *  Each of the three outputs an analyst moves out of Stage 5 — the outcome
 *  line, a stipulation, the letter — gets a button, and what lands on the
 *  clipboard is plain prose in the form a letter or an email would carry. */
describe("DeterminationPanel — copy buttons", () => {
  let writeText: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    mocks.useDetermination.mockReset();
    writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
  });
  afterEach(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  });

  it("copies the recorded outcome with its rationale", async () => {
    renderPanel(
      state({
        outcome: "contingent",
        decided_by: "analyst",
        decided_at: "2026-09-14T00:00:00Z",
        rationale: "Consent omits the blood-draw risks.",
      }),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Copy outcome" }));
    expect(writeText).toHaveBeenCalledWith(
      "Determination: Contingent (modifications required)\n" +
        "Rationale: Consent omits the blood-draw risks.",
    );
  });

  it("copies one stipulation, numbered and with its citation spelled out", async () => {
    renderPanel(state());
    const button = await screen.findByRole("button", { name: "Copy stipulation 2" });
    await userEvent.click(button);
    expect(writeText).toHaveBeenCalledWith(
      "2. Please clarify which team members will obtain consent. (45 CFR 46.111(a)(1))",
    );
  });

  it("copies the letter as plain text, not markdown", async () => {
    renderPanel(
      state({
        outcome: "contingent",
        decided_by: "analyst",
        decided_at: "2026-09-14T00:00:00Z",
        letter: {
          id: "L1",
          template_id: "contingent",
          rendered_markdown:
            "# IRB Determination — Contingent Approval\n\n**Date:** 2026-09-14\n\nDear Dr. Example,",
          confirmed_at: null,
          created_at: "2026-09-14T00:00:00Z",
        },
      }),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Copy letter" }));
    expect(writeText).toHaveBeenCalledWith(
      "IRB Determination — Contingent Approval\n\nDate: 2026-09-14\n\nDear Dr. Example,",
    );
  });
});

/** SME round two, item 3: "at stage 5, once a determination letter is issued,
 *  the analyst should have the option to close the study, OR to push through a
 *  response from a PI — if an analyst wants VIA to review the response from
 *  the PI, he/she should be able to do that."
 *
 *  Two doors, both behind a confirmed letter. Before it, neither: nothing has
 *  been issued for a PI to respond to. */
describe("DeterminationPanel — after the letter", () => {
  beforeEach(() => mocks.useDetermination.mockReset());

  const LETTER = {
    id: "L1",
    template_id: "contingent",
    rendered_markdown: "# Contingent",
    created_at: "2026-09-14T00:00:00Z",
  };
  const decidedContingent = (overrides: Record<string, unknown>) =>
    state({
      outcome: "contingent",
      decided_by: "analyst",
      decided_at: "2026-09-14T00:00:00Z",
      study_id: "study-1",
      study_status: "active",
      stipulations: [
        {
          id: "s1",
          seq: 1,
          text: "Add the blood-draw risks to the consent form.",
          citation_section_id: "45_CFR_46.111(a)(4)",
          adequacy: null,
          source_check_id: "informed_consent",
          proposed_adequacy: null,
          lint_flags: [],
        },
      ],
      ...overrides,
    });

  it("offers neither action while the letter is only a draft", async () => {
    renderPanel(decidedContingent({ letter: { ...LETTER, confirmed_at: null }, letter_confirmed: false }));
    await screen.findByRole("button", { name: /confirm & issue letter/i });
    expect(screen.queryByRole("button", { name: /close study/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /record pi response/i })).not.toBeInTheDocument();
  });

  it("offers neither action before any letter exists", async () => {
    renderPanel(decidedContingent({ letter: null, letter_confirmed: false }));
    await screen.findByRole("button", { name: /generate pi letter/i });
    expect(screen.queryByRole("button", { name: /close study/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /record pi response/i })).not.toBeInTheDocument();
  });

  it("offers both actions once the letter is confirmed", async () => {
    renderPanel(
      decidedContingent({
        letter: { ...LETTER, confirmed_at: "2026-09-14T01:00:00Z" },
        letter_confirmed: true,
      }),
    );
    expect(await screen.findByRole("button", { name: "Close study" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "Record PI response" })).toBeEnabled();
  });

  it("shows the re-review's proposal beside the analyst's own control, unmarked", async () => {
    renderPanel(
      decidedContingent({
        letter: { ...LETTER, confirmed_at: "2026-09-14T01:00:00Z" },
        letter_confirmed: true,
        revision_cycle: 1,
        stipulations: [
          {
            id: "s1",
            seq: 1,
            text: "Add the blood-draw risks to the consent form.",
            citation_section_id: "45_CFR_46.111(a)(4)",
            adequacy: null,
            source_check_id: "informed_consent",
            proposed_adequacy: "adequate",
            proposed_from_check_id: "informed_consent",
            proposed_check_outcome: "pass",
            proposed_at: "2026-09-15T00:00:00Z",
            lint_flags: [],
          },
        ],
        revisions: [
          {
            id: "rev-1",
            cycle: 1,
            kind: "pi_response",
            pi_response: "PI revised the consent form.",
            created_at: "2026-09-15T00:00:00Z",
            documents: [
              {
                id: "d1",
                kind: "consent",
                filename: "consent-v2.pdf",
                parse_status: "done",
                deid_status: "done",
                created_at: "2026-09-15T00:00:00Z",
              },
            ],
            review: {
              running: false,
              current_step: null,
              checks: [
                {
                  check_id: "informed_consent",
                  outcome: "pass",
                  reasoning: "The revised form lists the blood-draw risks.",
                },
              ],
              findings: [],
              reviewed_at: "2026-09-15T00:05:00Z",
              documents_processing: false,
              documents_readable: 1,
            },
          },
        ],
      }),
    );
    const proposal = await screen.findByTestId("proposal-1");
    expect(proposal).toHaveTextContent(/VIA proposes adequate/i);
    expect(proposal).toHaveTextContent(/Informed consent/);
    // Proposed, not marked: the analyst's buttons are both still neutral and
    // final approval is still shut.
    expect(screen.getByRole("button", { name: "adequate" })).not.toHaveClass("border-success");
    expect(screen.getByRole("button", { name: /issue final approval/i })).toBeDisabled();
    // The card shows what arrived and what VIA found.
    expect(screen.getByText("consent-v2.pdf")).toBeInTheDocument();
    expect(screen.getByText(/lists the blood-draw risks/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /review again/i })).toBeEnabled();
  });

  it("does not offer a review while the response documents are still being processed", async () => {
    renderPanel(
      decidedContingent({
        letter: { ...LETTER, confirmed_at: "2026-09-14T01:00:00Z" },
        letter_confirmed: true,
        revision_cycle: 1,
        revisions: [
          {
            id: "rev-1",
            cycle: 1,
            kind: "pi_response",
            pi_response: "",
            created_at: "2026-09-15T00:00:00Z",
            documents: [
              {
                id: "d1",
                kind: "other",
                filename: "response.pdf",
                parse_status: "pending",
                deid_status: "pending",
                created_at: "2026-09-15T00:00:00Z",
              },
            ],
            review: {
              running: false,
              current_step: null,
              checks: [],
              findings: [],
              reviewed_at: null,
              documents_processing: true,
              documents_readable: 0,
            },
          },
        ],
      }),
    );
    expect(await screen.findByRole("button", { name: /ask via to review/i })).toBeDisabled();
    expect(screen.getByText(/being parsed and de-identified/i)).toBeInTheDocument();
  });
});
