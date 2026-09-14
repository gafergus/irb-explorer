/** The button has three things to get right: it copies, it says so briefly,
 *  and when the clipboard refuses it says that instead of nothing. */
import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { COPIED_STATE_MS, CopyButton } from "./CopyButton";

function installClipboard(writeText: (t: string) => Promise<void>) {
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText },
  });
}

afterEach(() => {
  vi.useRealTimers();
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: undefined });
});

describe("CopyButton", () => {
  it("writes the text to the clipboard", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    installClipboard(writeText);
    render(<CopyButton text="Finding: the consent form omits the blood draw." />);

    await userEvent.click(screen.getByRole("button", { name: "Copy" }));

    expect(writeText).toHaveBeenCalledWith("Finding: the consent form omits the blood draw.");
  });

  it("composes lazily when given a function", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    installClipboard(writeText);
    const compose = vi.fn(() => "late");
    render(<CopyButton text={compose} />);

    expect(compose).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button"));
    expect(writeText).toHaveBeenCalledWith("late");
  });

  it("shows Copied for two seconds, then reads Copy again", async () => {
    installClipboard(vi.fn().mockResolvedValue(undefined));
    vi.useFakeTimers();
    render(<CopyButton text="x" />);

    // fireEvent rather than userEvent: the latter waits on real timers.
    await act(async () => {
      fireEvent.click(screen.getByRole("button"));
    });
    expect(screen.getByText("Copied")).toBeInTheDocument();

    await act(async () => {
      vi.advanceTimersByTime(COPIED_STATE_MS - 1);
    });
    expect(screen.getByText("Copied")).toBeInTheDocument();

    await act(async () => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.getByText("Copy")).toBeInTheDocument();
    expect(screen.queryByText("Copied")).not.toBeInTheDocument();
  });

  it("shows a visible error when the clipboard rejects", async () => {
    installClipboard(vi.fn().mockRejectedValue(new Error("Write permission denied")));
    render(<CopyButton text="x" />);

    await userEvent.click(screen.getByRole("button"));

    expect(screen.getByText("Copy failed")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("Write permission denied");
  });

  it("says so when there is no clipboard API at all", async () => {
    // A plain-http deployment on a non-loopback host: not a secure context,
    // so navigator.clipboard is undefined. Silence would look like a broken
    // button; the message says what to do instead.
    render(<CopyButton text="x" />);

    await userEvent.click(screen.getByRole("button"));

    expect(screen.getByRole("alert")).toHaveTextContent(/not available/i);
  });

  it("uses the title as its accessible name so several on one page differ", () => {
    installClipboard(vi.fn());
    render(<CopyButton text="x" title="Copy finding" />);
    expect(screen.getByRole("button", { name: "Copy finding" })).toBeInTheDocument();
  });
});
