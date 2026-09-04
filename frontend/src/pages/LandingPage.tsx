/**
 * The splash screen — the first thing anyone sees.
 *
 * Its job is to say what this product is in one screen, and to look like
 * something built for regulatory work rather than a generic dashboard.
 *
 * The thesis is stated as a number, not a claim: the pinned corpus version is
 * pulled live from the API and shown in the hero. "Every citation resolves
 * against a pinned copy of the regulation" is the whole argument, and it is
 * checkable on the front page.
 *
 * All imagery is generated (see Ornament.tsx) because the desktop build runs
 * offline.
 */

import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { AuroraField, Guilloche, RuledPaper } from "@/components/Ornament";
import { Button } from "@/components/ui/button";
import { ElevatedBanner } from "@/components/ElevatedBanner";
import { isInstallAdmin, type Module } from "@/api/admin";
import { useActiveGrant, useCurrentUser } from "@/hooks/useAdmin";
import { MODULE_LABELS } from "@/api/roles";
import type { components } from "@/api/types.gen";

type AppInfo = components["schemas"]["AppInfo"];

/** Where each module's console lives. Not a second "which modules exist"
 * list — that list is the caller's `module_roles`, read from the server on
 * every render; this only supplies the route for a module the server says
 * the caller has, and a module with no entry here (Consent, in this branch —
 * no frontend surface yet) is simply not linked rather than linked to a page
 * that doesn't exist. */
const MODULE_ROUTES: Partial<Record<Module, string>> = {
  irb_review: "/studies",
};

const STAGES = [
  { n: 1, name: "Intake", note: "Parse, de-identify, verify" },
  { n: 2, name: "Jurisdictional", note: "Is it research? Human subjects?" },
  { n: 3, name: "Triage", note: "Which of seven pathways" },
  { n: 4, name: "Review", note: "§46.111 criteria, one at a time" },
  { n: 5, name: "Determination", note: "Outcome and letter, drafted" },
  { n: 6, name: "Post-Approval", note: "Amendments, RNI, continuing review" },
];

const CLAIMS = [
  {
    title: "No hallucinated citations",
    body: "Every citation resolves against a pinned copy of 45 CFR 46 that ships with the application. Validated in CI; the model never supplies one.",
  },
  {
    title: "No finding without evidence",
    body: "Each proposed deficiency carries a verbatim quotation from the submission and the section it rests on. Enforced by schema, not by prompt.",
  },
  {
    title: "No automated determination",
    body: "Gates, triage, findings, outcome, and letters each stop at a person. The system proposes; an analyst decides and the record says so.",
  },
];

function useAppInfo() {
  return useQuery({
    queryKey: ["app-info"],
    staleTime: Infinity,
    queryFn: async () => {
      const res = await fetch("/api/app-info");
      if (!res.ok) throw new Error(String(res.status));
      return (await res.json()) as AppInfo;
    },
  });
}

/**
 * "Sign in" for a visitor with no session; for a signed-in one, a link per
 * module they actually hold a role in — never a fixed "IRB Review /
 * Consent" pair the frontend decided on its own. Hiding a tab is not a
 * security control (the server enforces access on every route regardless),
 * but a nav item for a module nobody granted this caller reads as an offer
 * the system cannot make good on.
 */
function ConsoleNav() {
  const me = useCurrentUser();

  if (!me.data) {
    return (
      <>
        <Button asChild variant="ghost" size="sm">
          <Link to="/signin">Sign in</Link>
        </Button>
        <Button asChild size="sm">
          <Link to="/studies">Open console</Link>
        </Button>
      </>
    );
  }

  const modules = Object.keys(me.data.module_roles ?? {}) as Module[];
  const consoles = modules
    .map((m) => ({ module: m, to: MODULE_ROUTES[m] }))
    .filter((c): c is { module: Module; to: string } => !!c.to);

  return (
    <>
      {consoles.map((c) => (
        <Button key={c.module} asChild variant="ghost" size="sm">
          <Link to={c.to}>{MODULE_LABELS[c.module]}</Link>
        </Button>
      ))}
      {isInstallAdmin(me.data) && (
        <Button asChild variant="ghost" size="sm">
          <Link to="/admin">Administration</Link>
        </Button>
      )}
      <Button asChild size="sm">
        <Link to={consoles[0]?.to ?? "/studies"}>Open console</Link>
      </Button>
    </>
  );
}

export default function LandingPage() {
  const info = useAppInfo();
  const activeGrant = useActiveGrant();
  const [mounted, setMounted] = useState(false);

  // A single orchestrated entrance rather than scattered scroll effects.
  // prefers-reduced-motion removes it entirely (index.css).
  useEffect(() => {
    const id = requestAnimationFrame(() => setMounted(true));
    return () => cancelAnimationFrame(id);
  }, []);

  const rise = (delay: number) =>
    ({
      transform: mounted ? "translateY(0)" : "translateY(12px)",
      opacity: mounted ? 1 : 0,
      transition: `transform 620ms cubic-bezier(.22,.61,.36,1) ${delay}ms, opacity 620ms ease ${delay}ms`,
    }) as React.CSSProperties;

  return (
    <div className="relative min-h-screen overflow-hidden bg-background">
      {/* Vendor access must never be ambient, on this page either — a
          signed-in vendor can land here (it's still "/"). */}
      <ElevatedBanner grantedBy={activeGrant?.grantedBy} expiresAt={activeGrant?.expiresAt} />

      {/* --- imagery ------------------------------------------------------ */}
      <AuroraField className="pointer-events-none absolute inset-0" />
      <RuledPaper className="pointer-events-none absolute inset-0" />
      <Guilloche
        className="pointer-events-none absolute -right-40 -top-52 h-[46rem] w-[46rem] text-primary"
        opacity={0.22}
        seed={2}
        animate
      />
      <Guilloche
        className="pointer-events-none absolute -bottom-72 -left-56 h-[40rem] w-[40rem] text-warning"
        opacity={0.12}
        seed={5}
      />

      {/* --- menu bar ----------------------------------------------------- */}
      <header className="relative z-20 border-b border-border/60 backdrop-blur-sm">
        <nav className="mx-auto flex h-16 max-w-6xl items-center gap-8 px-6">
          <span className="font-heading text-lg font-semibold tracking-tight">
            IRB Explorer
          </span>
          <ul className="hidden items-center gap-6 text-sm text-muted-foreground md:flex">
            <li><a className="transition-colors hover:text-foreground" href="#pipeline">The pipeline</a></li>
            <li><a className="transition-colors hover:text-foreground" href="#guarantees">Guarantees</a></li>
            <li><Link className="transition-colors hover:text-foreground" to="/docs">Documentation</Link></li>
          </ul>
          <div className="ml-auto flex items-center gap-3">
            <ConsoleNav />
          </div>
        </nav>
      </header>

      {/* --- hero --------------------------------------------------------- */}
      <main className="relative z-10 mx-auto max-w-6xl px-6">
        <section className="pb-20 pt-24 sm:pt-32">
          <p
            className="mb-6 inline-flex items-center gap-2 rounded-full border border-border bg-surface/70 px-3 py-1 text-xs text-muted-foreground backdrop-blur"
            style={rise(0)}
          >
            <span className="h-1.5 w-1.5 rounded-full bg-success" />
            45 CFR 46 · corpus{" "}
            <code className="text-foreground">
              {info.data?.corpus_version ?? "—"}
            </code>
            {info.data?.corpus_pinned_at && (
              <>· pinned {info.data.corpus_pinned_at}</>
            )}
          </p>

          <h1
            className="max-w-4xl font-heading text-5xl leading-[1.05] tracking-tight sm:text-6xl lg:text-7xl"
            style={rise(70)}
          >
            Every submission, against
            <br />
            <span className="italic text-primary">every criterion.</span>
          </h1>

          <p
            className="mt-7 max-w-2xl text-lg leading-relaxed text-muted-foreground"
            style={rise(150)}
          >
            Each submission is read against the approval criteria at
            45&nbsp;CFR&nbsp;46.111, one criterion at a time, against a pinned
            copy of the regulation. Every finding carries the passage it rests
            on and a citation that resolves. Every judgement is an analyst's.
          </p>

          <div className="mt-10 flex flex-wrap items-center gap-3" style={rise(230)}>
            <Button asChild size="lg">
              <Link to="/studies">Open the console</Link>
            </Button>
            <Button asChild variant="outline" size="lg">
              <Link to="/docs">Read the design notes</Link>
            </Button>
          </div>
        </section>

        {/* --- the six stages -------------------------------------------- */}
        <section id="pipeline" className="border-t border-border/60 py-20">
          <h2 className="font-heading text-title">Six stages, not a pipeline</h2>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            Stages are tagged by applicability, not run in sequence. A
            &ldquo;not research&rdquo; call at Stage&nbsp;2 short-circuits the
            rest, and the record says which stages were skipped and why.
          </p>

          {/* The rail. One moving element on the page: a signal travelling
              left to right, which is what a submission does. */}
          <div className="relative mt-10 h-px overflow-hidden bg-border">
            <div
              className="rail-pulse absolute top-0 h-px w-1/4"
              style={{
                background:
                  "linear-gradient(90deg, transparent, hsl(var(--primary)), transparent)",
              }}
            />
          </div>

          <ol className="mt-0 grid gap-px overflow-hidden rounded-b-lg border border-t-0 border-border bg-border sm:grid-cols-2 lg:grid-cols-3">
            {STAGES.map((stage, i) => (
              <li
                key={stage.n}
                className="group bg-surface p-6 transition-colors hover:bg-muted/50"
                style={rise(300 + i * 60)}
              >
                <span className="font-heading text-4xl text-primary/25 transition-colors group-hover:text-primary/50">
                  {String(stage.n).padStart(2, "0")}
                </span>
                <h3 className="mt-3 font-medium">{stage.name}</h3>
                <p className="mt-1 text-sm text-muted-foreground">{stage.note}</p>
              </li>
            ))}
          </ol>
        </section>

        {/* --- the three hard constraints -------------------------------- */}
        <section id="guarantees" className="border-t border-border/60 py-20">
          <h2 className="font-heading text-title">Three things it will not do</h2>
          <p className="mt-2 max-w-2xl text-sm text-muted-foreground">
            Wired into the code and tested on every push — not prompt
            discipline, and not a promise in a brochure.
          </p>

          <div className="mt-10 grid gap-6 md:grid-cols-3">
            {CLAIMS.map((claim, i) => (
              <article
                key={claim.title}
                className="relative overflow-hidden rounded-lg border border-border bg-surface/80 p-6 backdrop-blur transition-shadow hover:shadow-lg"
                style={rise(320 + i * 90)}
              >
                <div
                  aria-hidden="true"
                  className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-primary/60 to-transparent"
                />
                <h3 className="font-heading text-base font-semibold">
                  {claim.title}
                </h3>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  {claim.body}
                </p>
              </article>
            ))}
          </div>
        </section>
      </main>

      <footer className="relative z-10 border-t border-border/60">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-6 py-8 text-xs text-muted-foreground">
          <span>
            Advisory only. Every determination is made by a human reviewer.
          </span>
          <span>
            corpus <code>{info.data?.corpus_version ?? "—"}</code>
          </span>
        </div>
      </footer>
    </div>
  );
}
