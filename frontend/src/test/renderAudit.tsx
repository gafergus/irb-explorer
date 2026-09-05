import type { ReactNode } from "react";

import { renderWithProviders } from "./utils";

/** Render an audit component with the two providers it needs: TanStack Query
 *  (server state) and a router (the panel's filter state lives in the URL).
 *
 *  `route` seeds the initial URL, which is how a "pasted link restores the
 *  filter" test states its premise.
 *
 *  A thin wrapper over the general-purpose `renderWithProviders` (added
 *  alongside it, not merged into it, so the existing audit tests that import
 *  this by name keep their `/admin` default route unchanged). */
export function renderAudit(ui: ReactNode, { route = "/admin" } = {}) {
  return renderWithProviders(ui, { route });
}
