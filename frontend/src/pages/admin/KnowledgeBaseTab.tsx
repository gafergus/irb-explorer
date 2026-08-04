/**
 * Admin → Knowledge Base.
 *
 * Upload this institution's own SOPs and past decisions, see what has been
 * indexed, and — most importantly — preview exactly what a review check would
 * be given for a question.
 *
 * That preview is the point of the screen. "We have a knowledge base" is a
 * claim; "type a question and read the verbatim block a check receives" is
 * something an admin can check. Trust in retrieval comes from being able to
 * look at it.
 */

import { useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { cn } from "@/lib/utils";
import {
  useDeleteKBDocument,
  useKBCapability,
  useKBDocuments,
  useKBSearch,
  useReindexKB,
  useUploadKBDocument,
} from "@/hooks/useKB";
import type { components } from "@/api/types.gen";

type KBDocumentOut = components["schemas"]["KBDocumentOut"];

const KINDS: { value: string; label: string; note: string }[] = [
  { value: "sop", label: "SOP", note: "Standard operating procedure" },
  {
    value: "past_determination",
    label: "Past determination",
    note: "A completed determination letter or record",
  },
  {
    value: "precedent",
    label: "Precedent decision",
    note: "A decision this office treats as guiding",
  },
  {
    value: "board_convention",
    label: "Board convention",
    note: "How the convened board handles a recurring question",
  },
  { value: "other", label: "Other", note: "" },
];

function StatusPill({ status }: { status: string }) {
  const failed = status === "failed";
  const working = ["pending", "parsing", "running"].includes(status);
  const attention = status === "needs_human_review";
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
        failed && "bg-destructive/10 text-destructive",
        attention && "bg-amber-500/10 text-amber-700",
        working && "bg-muted text-muted-foreground",
        !failed && !working && !attention && "bg-emerald-500/10 text-emerald-700",
      )}
    >
      {status.replace(/_/g, " ")}
    </span>
  );
}

function CapabilityBanner() {
  const capability = useKBCapability();
  const reindex = useReindexKB();
  if (!capability.data) return null;
  const {
    retrieval_available,
    reason,
    total_chunks,
    embedded_chunks,
    awaiting_embedding,
  } = capability.data;

  return (
    <div
      className={cn(
        "rounded-md border p-4 text-sm",
        retrieval_available
          ? "border-emerald-500/30 bg-emerald-500/10"
          : "border-amber-500/30 bg-amber-500/10",
      )}
    >
      <p className="font-medium">
        {retrieval_available
          ? `Search is ready — ${embedded_chunks} of ${total_chunks} passages indexed.`
          : "Search is not available yet."}
      </p>
      {!retrieval_available && <p className="mt-1">{reason}</p>}
      {awaiting_embedding > 0 && (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <span>
            {awaiting_embedding} passage{awaiting_embedding === 1 ? "" : "s"}{" "}
            awaiting indexing. Documents are stored either way; they simply are
            not searchable until the model is installed.
          </span>
          {retrieval_available && (
            <Button
              size="sm"
              variant="outline"
              disabled={reindex.isPending}
              onClick={() => reindex.mutate()}
            >
              {reindex.isPending ? "Queued…" : "Index now"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function UploadForm() {
  const upload = useUploadKBDocument();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState("sop");
  const [effectiveDate, setEffectiveDate] = useState("");

  async function submit() {
    if (!file || !title.trim()) return;
    try {
      await upload.mutateAsync({
        file,
        title: title.trim(),
        kind,
        effectiveDate: effectiveDate || undefined,
      });
      toast.success("Uploaded. Parsing and de-identification are running.");
      setFile(null);
      setTitle("");
      setEffectiveDate("");
    } catch (err) {
      toast.error(String(err));
    }
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>Add a document</CardTitle>
        <CardDescription>
          Every document is de-identified before it is indexed, whatever its
          kind — the same pipeline submissions go through.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-col gap-1">
          <Label htmlFor="kb-title">Title</Label>
          <input
            id="kb-title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="IRB SOP 14 — Continuing review"
            className="h-9 rounded-md border border-border bg-background px-2 text-sm"
          />
        </div>

        <div className="flex flex-col gap-1">
          <Label htmlFor="kb-kind">Kind</Label>
          <select
            id="kb-kind"
            aria-label="Document kind"
            title="Document kind"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-2 text-sm"
          >
            {KINDS.map((k) => (
              <option key={k.value} value={k.value}>
                {k.label}
              </option>
            ))}
          </select>
          <p className="text-xs text-muted-foreground">
            {KINDS.find((k) => k.value === kind)?.note}
          </p>
        </div>

        <div className="flex flex-col gap-1">
          <Label htmlFor="kb-effective">Effective date (optional)</Label>
          <input
            id="kb-effective"
            type="date"
            value={effectiveDate}
            onChange={(e) => setEffectiveDate(e.target.value)}
            className="h-9 rounded-md border border-border bg-background px-2 text-sm"
          />
        </div>

        <div className="flex flex-col gap-1">
          <Label htmlFor="kb-file">File</Label>
          <input
            id="kb-file"
            type="file"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm"
          />
        </div>

        <Button
          disabled={!file || !title.trim() || upload.isPending}
          onClick={submit}
        >
          {upload.isPending ? "Uploading…" : "Upload"}
        </Button>
      </CardContent>
    </Card>
  );
}

function DocumentRow({ doc }: { doc: KBDocumentOut }) {
  const remove = useDeleteKBDocument();
  return (
    <li className="flex flex-wrap items-center gap-3 py-3">
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{doc.title}</p>
        <p className="text-xs text-muted-foreground">
          {doc.kind.replace(/_/g, " ")} · {doc.filename} · {doc.chunk_count}{" "}
          passage{doc.chunk_count === 1 ? "" : "s"}
          {doc.chunk_count > 0 &&
            ` (${doc.embedded_count} indexed)`}
        </p>
        {doc.deid_status === "needs_human_review" && (
          <p className="mt-1 text-xs text-amber-700">
            De-identification flagged this for review. It is not searchable
            until someone clears it.
          </p>
        )}
        {doc.parse_error && (
          <p className="mt-1 text-xs text-destructive">{doc.parse_error}</p>
        )}
      </div>
      <StatusPill status={doc.parse_status} />
      <StatusPill status={doc.deid_status} />
      <Button
        size="sm"
        variant="ghost"
        disabled={remove.isPending}
        onClick={() => remove.mutate(doc.id)}
      >
        Remove
      </Button>
    </li>
  );
}

function SearchPreview() {
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const search = useKBSearch(query, query.length > 0);

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle>What would a review check see?</CardTitle>
        <CardDescription>
          Type a question and read the exact block a check would be given. This
          is the whole of what retrieval contributes — nothing else is added.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex gap-2">
          <input
            aria-label="Search the knowledge base"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && setQuery(draft)}
            placeholder="How does this office handle continuing review for expedited studies?"
            className="h-9 flex-1 rounded-md border border-border bg-background px-2 text-sm"
          />
          <Button onClick={() => setQuery(draft)} disabled={!draft.trim()}>
            Preview
          </Button>
        </div>

        {search.isLoading && (
          <p className="text-sm text-muted-foreground">Searching…</p>
        )}

        {search.data && search.data.hits.length === 0 && (
          <p className="text-sm text-muted-foreground">
            Nothing matched. A check running this query would receive no
            institutional context at all — never a partial one.
          </p>
        )}

        {search.data && search.data.hits.length > 0 && (
          <>
            <ul className="space-y-2">
              {search.data.hits.map((hit) => (
                <li
                  key={hit.chunk_id}
                  className="rounded-md border border-border bg-muted/20 p-3"
                >
                  <p className="text-xs text-muted-foreground">
                    {hit.doc_title}
                    {hit.heading ? ` — ${hit.heading}` : ""}
                    {hit.page !== null ? ` (p. ${hit.page})` : ""} · similarity{" "}
                    {hit.score.toFixed(2)}
                  </p>
                  <p className="mt-1 text-sm">{hit.text}</p>
                </li>
              ))}
            </ul>
            <details>
              <summary className="cursor-pointer text-xs text-muted-foreground">
                Show the verbatim injected block
              </summary>
              <pre className="mt-2 max-h-80 overflow-auto whitespace-pre-wrap rounded-md border border-border bg-muted/40 p-3 text-xs">
                {search.data.injected_block}
              </pre>
            </details>
          </>
        )}
      </CardContent>
    </Card>
  );
}

export default function KnowledgeBaseTab() {
  const documents = useKBDocuments();

  return (
    <div className="space-y-4">
      <div className="rounded-md border border-border bg-muted/30 p-4 text-sm">
        <p className="font-medium">This is local practice, not regulation.</p>
        <p className="mt-1 text-muted-foreground">
          Passages from these documents are shown to the model alongside the
          pinned federal regulation, clearly labelled as this institution's own
          practice. They can never be cited as a CFR section, and they never
          override the regulation. Retrieval is available to review checks and
          drafting only — never to the jurisdictional gates, where the question
          is what federal law says rather than what this office usually does.
        </p>
      </div>

      <CapabilityBanner />
      <UploadForm />

      <Card>
        <CardHeader className="pb-3">
          <CardTitle>Documents</CardTitle>
        </CardHeader>
        <CardContent>
          {documents.isLoading && (
            <p className="text-sm text-muted-foreground">Loading documents…</p>
          )}
          {documents.data && documents.data.length === 0 && (
            <p className="text-sm text-muted-foreground">
              No documents yet. Add an SOP to begin.
            </p>
          )}
          {documents.data && documents.data.length > 0 && (
            <ul className="divide-y divide-border">
              {documents.data.map((doc) => (
                <DocumentRow key={doc.id} doc={doc} />
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <SearchPreview />
    </div>
  );
}
