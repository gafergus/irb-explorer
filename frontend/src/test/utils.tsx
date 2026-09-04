import type { ReactNode } from "react";
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

/** Render a component with the two providers most of the app needs: TanStack
 *  Query (server state) and a router (several screens read/write the URL, or
 *  simply need a `<Link>`/`<NavLink>` ancestor to render at all).
 *
 *  `route` seeds the initial URL — the general-purpose sibling of
 *  `renderAudit`'s same-shaped helper (`./renderAudit.tsx`), which stays in
 *  place for the audit-panel tests that already import it by name. */
export function renderWithProviders(ui: ReactNode, { route = "/" } = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}
