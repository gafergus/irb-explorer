/**
 * The Calibration screen is the SME's sentence, per candidate: "what was done
 * and how it will be integrated" (2026-09-14). These tests hold the three
 * panels — what the model said, what the analyst changed it to, and the
 * prompt text approving it would produce — and hold that the third panel is
 * the server's rendered text rather than a description of it.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fireEvent, screen, waitFor } from "@testing-library/react";

import LearningTab from "../LearningTab";
import { renderWithProviders } from "@/test/utils";

const CANDIDATE = {
  id: "c1",
  check_id: "data_monitoring",
  element_type: "finding",
  kind: "false_positive",
  situation: 'On "Adequate provision for monitoring data" the model returned fail_major: No plan.',
  correct_behavior: "The DSMB charter on page 4 satisfies this.",
  status: "pending",
  phi_gate_passed: true,
  phi_gate_note: "de-identified at promotion: 0 Presidio span(s) (at intake)",
  review_reason_code: null,
  promoted_to: null,
  source_feedback_id: null,
  created_by_name: "Ada Analyst",
  reviewed_by_name: null,
  reviewed_at: null,
  created_at: "2026-09-14T10:00:00",
};

const EFFECT = {
  candidate_id: "c1",
  check_id: "data_monitoring",
  check_label: "Adequate provision for monitoring data to ensure subject safety",
  prompt_id: "check_data_monitoring",
  example_number: 3,
  rendered_example: "Example 1 (false_positive):\n  Situation: …",
  prompt_slot:
    "\n----- INSTITUTIONAL CALIBRATION EXAMPLES (this IRB only) -----\n…\nExample 3 (false_positive):\n  Situation: On \"Adequate provision…\n----- END INSTITUTIONAL CALIBRATION EXAMPLES -----\n",
  active_example_count: 2,
  active_version: "1",
  de_identified: true,
};

function mockLearningApi(over: {
  enabled?: boolean;
  candidates?: unknown[];
  publishable?: unknown[];
} = {}) {
  const calls: { url: string; method: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      calls.push({ url, method: init?.method ?? "GET" });
      if (url.endsWith("/learning/status")) {
        return new Response(
          JSON.stringify({
            enabled: over.enabled ?? true,
            reason: over.enabled === false ? "A system administrator can turn the loop on under Admin → Setup → Analyst feedback." : "",
          }),
        );
      }
      if (url.includes("/learning/candidates/c1/effect")) {
        return new Response(JSON.stringify(EFFECT));
      }
      if (url.includes("/learning/candidates")) {
        return new Response(JSON.stringify(over.candidates ?? [CANDIDATE]));
      }
      if (url.endsWith("/learning/publishable")) {
        return new Response(JSON.stringify(over.publishable ?? []));
      }
      if (url.includes("/publish-approved")) {
        return new Response(JSON.stringify({ id: "s2", version: 2 }));
      }
      if (url.includes("/preview")) {
        return new Response(JSON.stringify({ has_active_set: false, rendered_block: "" }));
      }
      if (url.endsWith("/learning/sets")) {
        return new Response(JSON.stringify([]));
      }
      return new Response("{}", { status: 404 });
    }),
  );
  return calls;
}

describe("LearningTab", () => {
  afterEach(() => vi.restoreAllMocks());

  it("shows the three panels, and the third is the rendered prompt slot", async () => {
    mockLearningApi();
    renderWithProviders(<LearningTab />);

    await waitFor(() => expect(screen.getByTestId("effect-panel")).toBeInTheDocument());
    expect(screen.getByText("What the model said")).toBeInTheDocument();
    expect(screen.getByText(/the model returned fail_major/i)).toBeInTheDocument();
    expect(screen.getByText("What the analyst changed it to")).toBeInTheDocument();
    expect(screen.getByText("The DSMB charter on page 4 satisfies this.")).toBeInTheDocument();
    // The third panel names the check and shows the server's text verbatim.
    expect(screen.getByTestId("effect-panel")).toHaveTextContent(/Example 3/);
    expect(screen.getByTestId("effect-panel")).toHaveTextContent(
      /Adequate provision for monitoring data to ensure subject safety/,
    );
    expect(screen.getByTestId("prompt-slot").textContent).toBe(EFFECT.prompt_slot);
  });

  it("says where the switch is when the loop is off", async () => {
    mockLearningApi({ enabled: false, candidates: [] });
    renderWithProviders(<LearningTab />);
    await waitFor(() => expect(screen.getByTestId("learning-off")).toBeInTheDocument());
    expect(screen.getByTestId("learning-off")).toHaveTextContent(/Setup → Analyst feedback/);
  });

  it("counts unpublished approvals and publishes per check", async () => {
    const calls = mockLearningApi({
      candidates: [],
      publishable: [
        {
          check_id: "data_monitoring",
          check_label: "Adequate provision for monitoring data to ensure subject safety",
          unpublished_approved: 2,
          active_version: "1",
          active_example_count: 3,
        },
      ],
    });
    renderWithProviders(<LearningTab />);
    await waitFor(() =>
      expect(screen.getByTestId("publish-data_monitoring")).toBeInTheDocument(),
    );
    expect(screen.getByText(/2 unpublished/)).toBeInTheDocument();
    expect(screen.getByTestId("publish-data_monitoring")).toHaveTextContent(
      /2 approved, not yet live/,
    );
    fireEvent.click(screen.getByRole("button", { name: /Publish 2 to this check/ }));
    await waitFor(() =>
      expect(
        calls.some(
          (c) =>
            c.method === "POST" &&
            c.url.endsWith("/learning/sets/data_monitoring/publish-approved"),
        ),
      ).toBe(true),
    );
  });
});
