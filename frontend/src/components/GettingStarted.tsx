/** What this install still needs, and where to go for each.
 *
 *  "No one is sure how to use the app" — 2026-08-19. First-run setup covered
 *  the admin account and the API key and then stopped, so everything after
 *  that was folklore. Nobody knew a document parser existed, or that the
 *  knowledge base returns nothing at all until an embedding pack is installed.
 *
 *  Deliberately a checklist, not a wizard. A wizard runs once in a fixed order
 *  and a step skipped at first launch is never offered again — which is how
 *  the ML packs became invisible in the first place. Every row here is derived
 *  from live state, so it stays true: install a pack in six months and the row
 *  ticks itself.
 *
 *  Dismissal is remembered per browser, and only hides it. Nothing here is
 *  state the server needs to track.
 */
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useState } from "react";

import type { components } from "@/api/types.gen";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type OnboardingStatus = components["schemas"]["OnboardingStatus"];
type OnboardingStep = components["schemas"]["OnboardingStep"];

export const DISMISS_KEY = "irb.gettingStarted.dismissed";

/** Bring the checklist back after it was dismissed or auto-closed.
 *
 *  Dismissal lives in localStorage, so it is per-browser and the server knows
 *  nothing about it. That is the right storage for a UI preference, but it
 *  used to be a one-way door: once hidden there was no way back, which is the
 *  same trap the checklist exists to avoid. The admin panel calls this.
 */
export function reopenGettingStarted() {
  try {
    localStorage.removeItem(DISMISS_KEY);
  } catch {
    /* private window / storage disabled — nothing to clear */
  }
}

export function GettingStarted() {
  const [dismissed, setDismissed] = useState(
    () => localStorage.getItem(DISMISS_KEY) === "1",
  );
  const q = useQuery({
    queryKey: ["onboarding", "status"],
    queryFn: async () => {
      const res = await fetch("/api/onboarding/status");
      if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
      return (await res.json()) as OnboardingStatus;
    },
  });

  const data = q.data;
  if (dismissed || !data) return null;
  // Everything done — the card has said all it has to say.
  if (data.complete) return null;

  const done = data.steps.filter((s) => s.done).length;

  return (
    <Card>
      <CardHeader>
        <div className="flex items-start justify-between gap-3">
          <div>
            <CardTitle>Getting started</CardTitle>
            <CardDescription>
              {data.required_remaining > 0
                ? "Some setup is still needed before a review can run."
                : "The essentials are done. The rest is optional and improves quality."}
            </CardDescription>
          </div>
          <div className="flex flex-shrink-0 items-center gap-3">
            <span className="text-xs tabular-nums text-muted-foreground">
              {done} of {data.steps.length}
            </span>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                localStorage.setItem(DISMISS_KEY, "1");
                setDismissed(true);
              }}
            >
              Dismiss
            </Button>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-2">
        {/* The single most common mistake on a new install: putting a policy
            document into the Components installer, which takes ML packs and
            rejects everything else. Two doors, said plainly, once. */}
        <div className="grid gap-2 sm:grid-cols-2">
          <div className="rounded-md border border-border bg-muted/30 p-3">
            <p className="text-sm font-medium">Study documents → a study</p>
            <p className="mt-1 text-xs text-muted-foreground">
              The application, protocol, consent form, and anything else this
              submission is made of. Attach them on the study screen. They are
              parsed, de-identified, and then read by the jurisdictional gates,
              triage, and every review check.
            </p>
          </div>
          <div className="rounded-md border border-border bg-muted/30 p-3">
            <p className="text-sm font-medium">
              Your SOPs → Admin → Content → Knowledge Base
            </p>
            <p className="mt-1 text-xs text-muted-foreground">
              This office's own policies and conventions. Not part of any
              submission — they are retrieved as <em>local practice</em>
              alongside the federal regulation, and can never be cited as one.
            </p>
          </div>
        </div>
        <p className="pb-1 text-xs text-muted-foreground">
          <strong>Components is neither.</strong> That tab installs optional ML
          components (parser, search model, dictation) and accepts only pack
          archives — a PDF put there fails with an error about a missing module.
          Every uploaded document can be downloaded again from the screen it
          was added on.
        </p>

        {data.steps.map((step: OnboardingStep) => (
          <div
            key={step.key}
            className={cn(
              "flex items-start justify-between gap-3 rounded-md border p-3 text-sm",
              step.done ? "border-border/60 opacity-70" : "border-border",
            )}
          >
            <div className="flex min-w-0 gap-3">
              <span
                aria-hidden="true"
                className={cn(
                  "mt-0.5 flex h-4 w-4 flex-shrink-0 items-center justify-center rounded-full text-[10px]",
                  step.done
                    ? "bg-success/15 text-success"
                    : "border border-border text-muted-foreground",
                )}
              >
                {step.done ? "✓" : ""}
              </span>
              <div className="min-w-0">
                <div className="font-medium">
                  {step.title}
                  {!step.required && !step.done && (
                    <span className="ml-2 rounded-full bg-muted px-1.5 py-0.5 text-[10px] font-normal text-muted-foreground">
                      optional
                    </span>
                  )}
                </div>
                <p className="text-xs text-muted-foreground">{step.detail}</p>
              </div>
            </div>
            {!step.done && step.action_href && (
              <Button asChild size="sm" variant="outline" className="flex-shrink-0">
                <Link to={step.action_href}>{step.action_label}</Link>
              </Button>
            )}
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
