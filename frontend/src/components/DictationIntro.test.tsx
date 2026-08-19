/** The one-time note analysts get when dictation becomes usable.
 *
 *  Dictation ships off and takes two deliberate admin acts to switch on. The
 *  analyst who ends up with a microphone button did neither and was told
 *  nothing — not that the transcript comes back editable, and not that the
 *  audio never leaves the machine. The second is the question anyone sensible
 *  asks before speaking into a regulatory tool.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

const mocks = vi.hoisted(() => ({ useDictationCapability: vi.fn() }));
vi.mock("@/hooks/useFeedback", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/hooks/useFeedback")>();
  return { ...actual, useDictationCapability: mocks.useDictationCapability };
});

import { DictationIntro } from "./DictationIntro";

function renderIntro(available: boolean) {
  mocks.useDictationCapability.mockReturnValue({
    data: { dictation_available: available, reason: available ? "Ready." : "Off." },
  });
  return render(
    <MemoryRouter>
      <DictationIntro />
    </MemoryRouter>,
  );
}

describe("DictationIntro", () => {
  beforeEach(() => {
    localStorage.clear();
    mocks.useDictationCapability.mockReset();
  });

  it("stays hidden until dictation actually works", () => {
    // Keyed on capability, not on the setting: an admin who enables dictation
    // without installing the model leaves the analyst with no button, and a
    // note about a button that is not there would be worse than silence.
    const { container } = renderIntro(false);
    expect(container).toBeEmptyDOMElement();
  });

  it("appears once the microphone is usable", () => {
    renderIntro(true);
    expect(screen.getByRole("note")).toBeInTheDocument();
  });

  it("says the transcript is editable", () => {
    // The thing that changes what the analyst does with the result.
    renderIntro(true);
    expect(screen.getByText(/editable/i)).toBeInTheDocument();
  });

  it("says where the audio goes", () => {
    renderIntro(true);
    expect(screen.getByText(/never uploaded/i)).toBeInTheDocument();
  });

  it("does not come back once dismissed", () => {
    localStorage.setItem("irb.dictationIntro.seen", "1");
    const { container } = renderIntro(true);
    expect(container).toBeEmptyDOMElement();
  });

  it("links to the full doc", () => {
    renderIntro(true);
    expect(screen.getByRole("link", { name: /more about dictation/i })).toHaveAttribute(
      "href",
      "/docs?doc=dictation",
    );
  });
});
