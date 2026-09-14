/** The clarification letter is an email to the PI in all but delivery, so it
 *  has to leave this screen as one: a Copy button beside Read, and plain
 *  prose on the clipboard. */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({ useClarificationLetter: vi.fn() }));
vi.mock("@/hooks/useReview", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/useReview")>();
  const noop = () => ({ mutate: vi.fn(), isPending: false });
  return {
    ...actual,
    useClarificationLetter: mocks.useClarificationLetter,
    useDraftClarificationLetter: noop,
    useConfirmClarificationLetter: noop,
  };
});

import { ClarificationLetterCard } from "./ClarificationLetterCard";

const LETTER = {
  id: "cl-1",
  submission_id: "sub-1",
  template_id: "pi_clarification",
  rendered_markdown:
    "# Request for Clarification\n\n**Date:** 2026-09-14\n\n1. Which staff will obtain consent?",
  finding_ids: ["f-1"],
  confirmed_at: null,
  created_at: "2026-09-14T00:00:00Z",
};

function renderCard(letter: typeof LETTER | null, open = 1) {
  mocks.useClarificationLetter.mockReturnValue({
    data: { submission_id: "sub-1", open_question_count: open, letter },
    isLoading: false,
    error: null,
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ClarificationLetterCard submissionId="sub-1" />
    </QueryClientProvider>,
  );
}

describe("ClarificationLetterCard — copy", () => {
  let writeText: ReturnType<typeof vi.fn>;
  beforeEach(() => {
    writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });
  });
  afterEach(() => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
  });

  it("copies the letter body as plain text without opening it first", async () => {
    renderCard(LETTER);
    await userEvent.click(screen.getByRole("button", { name: "Copy letter" }));
    expect(writeText).toHaveBeenCalledWith(
      "Request for Clarification\n\nDate: 2026-09-14\n\n1. Which staff will obtain consent?",
    );
  });

  it("offers nothing to copy before a letter exists", () => {
    renderCard(null);
    expect(screen.queryByRole("button", { name: "Copy letter" })).not.toBeInTheDocument();
  });
});
