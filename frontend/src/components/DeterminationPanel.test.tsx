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
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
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
