/**
 * The persistent frame every screen sits in.
 *
 * Replaces five hand-rolled `<header>` blocks that had drifted into four
 * different `max-w` values and three different title treatments. One shell
 * means one answer to "where am I and what version of the law is this?".
 *
 * The corpus pin in the top bar is deliberate and permanent. It is this
 * product's thesis in eight characters: every citation resolves against a
 * pinned copy of the regulation, not a model's memory of it. An auditor should
 * be able to read it off a screenshot.
 */

import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";

import { cn } from "@/lib/utils";
import { ElevatedBanner } from "@/components/ElevatedBanner";
import { isAnyModuleAdmin, isSystemAdmin, type Module } from "@/api/admin";
import { MODULE_ROUTES, navItemsForModules } from "@/api/roles";
import { useActiveGrant, useCurrentUser } from "@/hooks/useAdmin";
import type { components } from "@/api/types.gen";

type AppInfo = components["schemas"]["AppInfo"];

export interface NavEntry {
  to: string;
  label: string;
  end: boolean;
}

/**
 * Nav, built from the caller's `module_roles` — never a fixed list the
 * frontend decided on its own. `navItemsForModules` supplies the
 * module-scoped entries (Studies, for whoever holds a role in
 * `irb_review`); "Documentation" is install-wide and shown to anyone
 * signed in; "Administration" is gated the same way the server gates the
 * panel's door (`isAnyModuleAdmin` — admin of something, or of the install),
 * because a module admin still has the Users screen and their own module's
 * tabs in there. Which tabs they then see is `AdminPage`'s `visibleTabs`.
 *
 * A system administrator holds no module role and reaches every module, so
 * `navItemsForModules` is told about the tier separately — otherwise the
 * person who runs the install would see a nav with no consoles in it.
 *
 * `routes` defaults to the real `MODULE_ROUTES` and exists so a test can
 * inject a synthetic map (one that also covers Consent, which has no
 * shipped frontend page yet) and prove the item set is genuinely driven by
 * `module_roles` — present when granted, absent when not — independent of
 * which modules currently have somewhere to send someone. See
 * `AppShell.test.tsx`.
 *
 * Returns `[]` while `/auth/me` hasn't resolved — an unauthenticated or
 * still-loading caller sees no destinations rather than a flash of ones
 * they may not have.
 */
export function useNav(routes: Partial<Record<Module, string>> = MODULE_ROUTES): NavEntry[] {
  const { data } = useCurrentUser();
  if (!data) return [];
  const items: NavEntry[] = navItemsForModules(
    data.module_roles,
    routes,
    isSystemAdmin(data),
  ).map((m) => ({
    to: m.to,
    label: m.label,
    end: true,
  }));
  items.push({ to: "/docs", label: "Documentation", end: false });
  if (isAnyModuleAdmin(data)) {
    items.push({ to: "/admin", label: "Administration", end: false });
  }
  return items;
}

export const THEME_KEY = "irb-explorer-theme";

export function readTheme(): "light" | "dark" {
  const stored = localStorage.getItem(THEME_KEY);
  if (stored === "dark" || stored === "light") return stored;
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches
    ? "dark"
    : "light";
}

/**
 * Theme state.
 *
 * Mounted at the ROOT, not inside AppShell. The landing page and sign-in
 * screen live outside the shell, and while the theme lived in the shell those
 * two routes silently ignored the user's choice — a dark-mode user hit a white
 * sign-in screen every morning. Caught by screenshotting sign-in in dark.
 */
export function useTheme() {
  const [theme, setTheme] = useState<"light" | "dark">(readTheme);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem(THEME_KEY, theme);
  }, [theme]);

  return { theme, toggle: () => setTheme((t) => (t === "dark" ? "light" : "dark")) };
}

function CorpusPin() {
  const info = useQuery({
    queryKey: ["app-info"],
    staleTime: Infinity,
    queryFn: async () => {
      const res = await fetch("/api/app-info");
      if (!res.ok) throw new Error(String(res.status));
      return (await res.json()) as AppInfo;
    },
  });

  if (!info.data) return null;
  return (
    <span
      className="hidden items-center gap-1.5 text-xs text-muted-foreground sm:inline-flex"
      title={
        "Regulatory text is pinned to this version. Citations resolve against " +
        "this copy, not against a model's memory of the regulation."
      }
    >
      <span className="h-1.5 w-1.5 rounded-full bg-success" aria-hidden="true" />
      <span>corpus</span>
      <code>{info.data.corpus_version}</code>
      {info.data.corpus_pinned_at && (
        <>
          <span aria-hidden="true">·</span>
          <span>pinned {info.data.corpus_pinned_at}</span>
        </>
      )}
    </span>
  );
}

export function AppShell() {
  const { theme, toggle } = useTheme();
  const location = useLocation();
  const activeGrant = useActiveGrant();
  const nav = useNav();

  return (
    <div className="min-h-screen bg-background">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-surface focus:px-3 focus:py-2 focus:text-sm"
      >
        Skip to content
      </a>

      {/* Vendor access must never be ambient — see ElevatedBanner. Mounted
          here, above the header, so it is the first thing on every screen
          inside the shell for as long as the elevation is live. */}
      <ElevatedBanner
        grantedBy={activeGrant?.grantedBy}
        expiresAt={activeGrant?.expiresAt}
      />

      <header className="sticky top-0 z-40 border-b border-border bg-surface/85 backdrop-blur">
        <div className="flex h-14 items-center gap-4 px-4 sm:px-6">
          <Link to="/" className="flex items-baseline gap-2">
            <span className="font-heading text-base font-semibold tracking-tight">
              IRB Explorer
            </span>
          </Link>

          {/* The menu bar. Duplicated in the sidebar at wide widths on
              purpose: the bar is for orientation, the sidebar for reach. */}
          <ul className="hidden items-center gap-1 md:flex">
            {nav.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    cn(
                      "rounded-md px-3 py-1.5 text-sm transition-colors",
                      isActive
                        ? "bg-muted font-medium text-foreground"
                        : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                    )
                  }
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>

          <div className="ml-auto flex items-center gap-3">
            <CorpusPin />
            {/* No text-size control. SME ask 7.6 Q4 (2026-08-15), asked
                whether it was worth having or clutter: "Clutter."
                Browser and OS zoom remain; see components/TypeScale.tsx,
                which is kept but unmounted. */}
            <button
              type="button"
              onClick={toggle}
              aria-label={
                theme === "dark" ? "Switch to light theme" : "Switch to dark theme"
              }
              title={theme === "dark" ? "Light theme" : "Dark theme"}
              className="rounded-md border border-border px-2 py-1 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
            >
              {theme === "dark" ? "Light" : "Dark"}
            </button>
          </div>
        </div>
      </header>

      <div className="flex">
        <nav
          aria-label="Sections"
          className="hidden w-52 shrink-0 border-r border-border xl:block"
        >
          <ul className="sticky top-14 space-y-0.5 p-3">
            {nav.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) =>
                    cn(
                      "block rounded-md px-3 py-2 text-sm transition-colors",
                      isActive
                        ? "bg-muted font-medium text-foreground"
                        : "text-muted-foreground hover:bg-muted/60 hover:text-foreground",
                    )
                  }
                >
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>

        {/* Narrow screens get the same destinations as a horizontal strip
            rather than a hidden menu: three items do not need a drawer. */}
        <nav
          aria-label="Sections"
          className="fixed inset-x-0 bottom-0 z-40 flex border-t border-border bg-surface md:hidden"
        >
          {nav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  "flex-1 py-3 text-center text-xs",
                  isActive ? "font-medium text-foreground" : "text-muted-foreground",
                )
              }
            >
              {item.label}
            </NavLink>
          ))}
        </nav>

        <main id="main" className="min-w-0 flex-1 pb-16 md:pb-0">
          {/* Keyed on pathname so each screen arrives rather than snapping in.
              One orchestrated moment; prefers-reduced-motion removes it. */}
          <div
            key={location.pathname}
            className="mx-auto max-w-5xl animate-fade-in-up p-6 sm:p-8"
          >
            <Outlet />
          </div>
        </main>
      </div>
    </div>
  );
}

/**
 * The one title per screen that earns the display face.
 *
 * Pages used to each render their own `<header>`; this is the shared shape, so
 * the type treatment cannot drift again.
 */
export function PageHeader({
  title,
  description,
  actions,
  back,
}: {
  title: string;
  description?: string;
  actions?: React.ReactNode;
  back?: { to: string; label: string };
}) {
  return (
    <header className="mb-6">
      {back && (
        <Link
          to={back.to}
          className="text-xs text-muted-foreground transition-colors hover:text-foreground"
        >
          ← {back.label}
        </Link>
      )}
      <div className="mt-1 flex flex-wrap items-baseline justify-between gap-3">
        <div className="min-w-0">
          <h1 className="font-heading text-display">{title}</h1>
          {description && (
            <p className="mt-1 text-sm text-muted-foreground">{description}</p>
          )}
        </div>
        {actions && <div className="flex items-center gap-2">{actions}</div>}
      </div>
    </header>
  );
}
