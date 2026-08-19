import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { PageHeader } from "@/components/AppShell";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface DocSummary {
  slug: string;
  title: string;
}
interface DocContent {
  slug: string;
  title: string;
  markdown: string;
}

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status}: ${res.statusText}`);
  return res.json() as Promise<T>;
}

const MD_STYLES = `
.doc-md { font-size: 14px; line-height: 1.65; color: hsl(var(--foreground)); }
.doc-md h1 { font-size: 24px; font-weight: 700; margin: 4px 0 12px; }
.doc-md h2 { font-size: 19px; font-weight: 650; margin: 26px 0 10px; padding-bottom: 4px; border-bottom: 1px solid hsl(var(--border)); }
.doc-md h3 { font-size: 16px; font-weight: 650; margin: 20px 0 8px; }
.doc-md h4 { font-size: 14px; font-weight: 650; margin: 16px 0 6px; }
.doc-md p { margin: 10px 0; }
.doc-md ul, .doc-md ol { margin: 10px 0 10px 22px; }
.doc-md li { margin: 4px 0; }
.doc-md a { color: hsl(var(--primary)); text-decoration: underline; }
.doc-md code { font: 12.5px "SF Mono", ui-monospace, monospace; background: hsl(var(--muted)); padding: 1px 5px; border-radius: 4px; }
.doc-md pre { background: hsl(var(--muted)); padding: 12px 14px; border-radius: 8px; overflow-x: auto; margin: 12px 0; }
.doc-md pre code { background: none; padding: 0; }
.doc-md table { border-collapse: collapse; margin: 12px 0; display: block; overflow-x: auto; }
.doc-md th, .doc-md td { border: 1px solid hsl(var(--border)); padding: 6px 10px; text-align: left; font-size: 13px; }
.doc-md th { background: hsl(var(--muted)); font-weight: 600; }
.doc-md blockquote { border-left: 3px solid hsl(var(--border)); padding-left: 12px; margin: 12px 0; color: hsl(var(--muted-foreground)); }
.doc-md hr { border: 0; border-top: 1px solid hsl(var(--border)); margin: 20px 0; }
`;

export default function DocsPage() {
  const list = useQuery({
    queryKey: ["docs"],
    queryFn: async () => jsonOrThrow<DocSummary[]>(await fetch("/api/docs")),
  });
  // `?doc=<slug>` makes a page deep-linkable, so something elsewhere in the
  // app can point at the doc that answers its question rather than dropping
  // the reader on whichever doc happens to be first.
  const [params, setParams] = useSearchParams();
  const [slug, setSlug] = useState<string | null>(null);
  const active = slug ?? params.get("doc") ?? list.data?.[0]?.slug ?? null;

  function select(next: string) {
    setSlug(next);
    setParams({ doc: next }, { replace: true });
  }

  const doc = useQuery({
    queryKey: ["docs", active],
    enabled: !!active,
    queryFn: async () => jsonOrThrow<DocContent>(await fetch(`/api/docs/${active}`)),
  });

  return (
    <div>
      <style>{MD_STYLES}</style>
      <PageHeader
        title="Documentation"
        description="Design notes, conventions, and the regulatory scope this system covers."
      />

      <div className="flex flex-col gap-6 md:flex-row">
        <nav className="w-full shrink-0 space-y-1 md:w-56">
          {list.isLoading && (
            <p className="text-sm text-muted-foreground">Loading…</p>
          )}
          {(list.data ?? []).map((d) => (
            <button
              key={d.slug}
              onClick={() => select(d.slug)}
              className={cn(
                "block w-full rounded-md px-3 py-2 text-left text-sm",
                d.slug === active ? "bg-accent font-medium" : "hover:bg-accent",
              )}
            >
              {d.title}
            </button>
          ))}
        </nav>

        <article className="doc-md min-w-0 flex-1">
          {doc.isLoading && <p className="text-muted-foreground">Loading…</p>}
          {doc.error && (
            <p className="text-sm text-destructive">{String(doc.error)}</p>
          )}
          {doc.data && (
            <ReactMarkdown remarkPlugins={[remarkGfm]}>
              {doc.data.markdown}
            </ReactMarkdown>
          )}
        </article>
      </div>

      <div className="mt-8">
        <Button asChild variant="outline">
          <Link to="/">Back to dashboard</Link>
        </Button>
      </div>
    </div>
  );
}
