import type { ReactNode } from "react";
import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";

/** Render an audit component with the two providers it needs: TanStack Query
 *  (server state) and a router (the panel's filter state lives in the URL).
 *
 *  `route` seeds the initial URL, which is how a "pasted link restores the
 *  filter" test states its premise. */
export function renderAudit(ui: ReactNode, { route = "/admin" } = {}) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}
