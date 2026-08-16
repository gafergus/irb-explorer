/** The whole point of this component is to be visible while work happens.
 *
 *  "There is nothing telling you something is happening" — a run endpoint
 *  returns immediately and the work happens in the background, so the screen
 *  after clicking Run looked exactly like the screen before it.
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RunProgress } from "./RunProgress";

describe("RunProgress", () => {
  it("renders nothing when no run is live", () => {
    const { container } = render(
      <RunProgress running={false} currentStep="Informed consent" done={3} total={11} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("names the step in flight", () => {
    render(
      <RunProgress running currentStep="Informed consent" done={3} total={11} />,
    );
    expect(screen.getByText(/Informed consent/)).toBeInTheDocument();
  });

  it("shows how far it has got", () => {
    render(<RunProgress running currentStep="Privacy" done={3} total={11} />);
    expect(screen.getByText("3 of 11 checks")).toBeInTheDocument();
  });

  it("says it is starting before the first step arrives", () => {
    render(<RunProgress running currentStep={null} done={0} total={11} />);
    expect(screen.getByText(/Starting/)).toBeInTheDocument();
  });

  it("goes indeterminate rather than showing a bogus denominator", () => {
    // `total` is 0 until the review type is known. "0 of 0" would be a lie
    // and a 0%-wide bar reads as stalled.
    render(<RunProgress running currentStep={null} done={0} total={0} />);
    expect(screen.queryByText(/of 0/)).not.toBeInTheDocument();
    expect(screen.getByRole("progressbar")).not.toHaveAttribute("aria-valuenow");
  });

  it("reports progress as a percentage of the expected steps", () => {
    render(<RunProgress running currentStep="Privacy" done={5} total={10} />);
    expect(screen.getByRole("progressbar")).toHaveAttribute("aria-valuenow", "50");
  });

  it("announces itself politely — it appears mid-task, and must not steal focus", () => {
    render(<RunProgress running currentStep="Privacy" done={1} total={3} />);
    expect(screen.getByRole("status")).toHaveAttribute("aria-live", "polite");
  });

  it("takes its unit from the caller — gates are not checks", () => {
    render(
      <RunProgress running currentStep="Is it research?" done={1} total={3} unit="gates" />,
    );
    expect(screen.getByText("1 of 3 gates")).toBeInTheDocument();
  });
});
