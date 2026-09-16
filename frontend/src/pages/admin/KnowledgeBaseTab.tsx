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

import { useEffect, useState } from "react";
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
  useCheckKBConflicts,
  useDeleteKBDocument,
  useKBCapability,
  useKBDocuments,
  useImportKBBundle,
  useKBSearch,
  useReindexKB,
  useUploadKBDocument,
} from "@/hooks/useKB";
import { useKBSettings, usePutKBSettings } from "@/hooks/useAdmin";
import type { KBSettings } from "@/hooks/useAdmin";
import type { components } from "@/api/types.gen";
import {
  ConflictCheckStatus,
  KBConflictsPanel,
  conflictSummary,
} from "./KBConflictsPanel";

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
        attention && "bg-warning/10 text-warning",
        working && "bg-muted text-muted-foreground",
        !failed && !working && !attention && "bg-success/10 text-success",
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
          ? "border-success/30 bg-success/10"
          : "border-warning/30 bg-warning/10",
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

/**
 * Which stages may see this institution's own practice, and whether any may.
 *
 * Everything here defaults off, which is correct — one institution's habit
 * should not silently enter another's review. But the group shipped with no
 * endpoint behind it, so "off by default" was "off permanently": documents
 * ingested, chunked and embedded, and every check still received nothing.
 *
 * The two switches are separate on purpose. `enabled` is "this office keeps a
 * knowledge base"; `retrieval_enabled` is "and the model may read it". An
 * admin can load and inspect the library before letting it reach a prompt.
 */
const STAGES: { value: string; label: string; note: string }[] = [
  {
    value: "jurisdictional",
    label: "Stage 2 — Jurisdictional gates",
    note: "Is this research, are these human subjects, is this institution engaged.",
  },
  {
    value: "triage",
    label: "Stage 3 — Triage",
    note: "Which review pathway the submission takes.",
  },
  {
    value: "review",
    label: "Stage 4 — Review checks",
    note: "What this office considers a genuine deficiency. The usual place to start.",
  },
  {
    value: "determination",
    label: "Stage 5 — Determination and letters",
    note: "House conventions for stipulations and letter prose.",
  },
];

function RetrievalControls() {
  const q = useKBSettings();
  const mut = usePutKBSettings();
  const [form, setForm] = useState<KBSettings | null>(null);

  useEffect(() => {
    if (q.data) setForm(q.data);
  }, [q.data]);

  if (!form) {
    return (
      <Card>
        <CardContent className="py-6 text-sm text-muted-foreground">
          {q.error
            ? `Could not load retrieval settings: ${String(q.error)}`
            : "Loading retrieval settings…"}
        </CardContent>
      </Card>
    );
  }

  // The generated type makes every field optional (they all have server-side
  // defaults), so normalise once rather than guarding at each use.
  const stagesEnabled = form.stages_enabled ?? [];

  const toggleStage = (stage: string, on: boolean) =>
    setForm({
      ...form,
      stages_enabled: on
        ? [...stagesEnabled, stage]
        : stagesEnabled.filter((s) => s !== stage),
    });

  return (
    <Card>
      <CardHeader>
        <CardTitle>Retrieval</CardTitle>
        <CardDescription>
          Whether the model is shown passages from these documents, and at which
          stages.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-2">
          <label className="flex items-center gap-2 text-sm font-medium">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
            />
            Keep a knowledge base
          </label>
          <p className="text-xs text-muted-foreground">
            Off means documents are stored and searchable here, and nothing
            more.
          </p>
        </div>

        <div className="space-y-2">
          <label className="flex items-center gap-2 text-sm font-medium">
            <input
              type="checkbox"
              checked={form.retrieval_enabled}
              disabled={!form.enabled}
              onChange={(e) =>
                setForm({ ...form, retrieval_enabled: e.target.checked })
              }
            />
            Show passages to the model
          </label>
          <p className="text-xs text-muted-foreground">
            Retrieved passages are labelled as local practice and are never
            usable as a citation. Every call records which passages it saw.
          </p>
        </div>

        <fieldset className="space-y-3" disabled={!form.enabled || !form.retrieval_enabled}>
          <legend className="text-sm font-medium">Stages</legend>
          {STAGES.map((stage) => (
            <label key={stage.value} className="flex gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={stagesEnabled.includes(stage.value)}
                onChange={(e) => toggleStage(stage.value, e.target.checked)}
              />
              <span>
                {stage.label}
                <span className="block text-xs text-muted-foreground">
                  {stage.note}
                </span>
              </span>
            </label>
          ))}
        </fieldset>

        <div className="space-y-2">
          <Label htmlFor="kb-top-k">Passages per check</Label>
          <input
            id="kb-top-k"
            type="number"
            min={0}
            max={10}
            value={form.top_k}
            onChange={(e) => setForm({ ...form, top_k: Number(e.target.value) })}
            className="h-9 w-24 rounded-md border border-border bg-background px-2 text-sm"
          />
          <p className="text-xs text-muted-foreground">
            At most this many passages, and only those clearing the similarity
            floor. <b>0 shows none</b>, which is another way to switch
            retrieval off without losing the stage selection.
          </p>
        </div>

        <Button
          disabled={mut.isPending}
          onClick={() =>
            mut.mutate(form, {
              onSuccess: () => toast.success("Retrieval settings saved."),
              onError: (err) =>
                toast.error(err instanceof Error ? err.message : "Save failed"),
            })
          }
        >
          {mut.isPending ? "Saving…" : "Save"}
        </Button>
      </CardContent>
    </Card>
  );
}

function UploadForm() {
  const upload = useUploadKBDocument();
  const importBundle = useImportKBBundle();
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
            accept=".pdf,.docx,.md,.markdown,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/markdown"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm"
          />
          <p className="text-xs text-muted-foreground">
            PDF, Word (.docx) or Markdown (.md). To restore work already done
            elsewhere, use the box below instead.
          </p>
        </div>

        <Button
          disabled={!file || !title.trim() || upload.isPending}
          onClick={submit}
        >
          {upload.isPending ? "Uploading…" : "Upload"}
        </Button>

        <div className="space-y-2 border-t border-border pt-5">
          <Label htmlFor="kb-bundle">Restore an exported ingest</Label>
          <input
            id="kb-bundle"
            type="file"
            accept=".gz,.json,application/gzip,application/json"
            className="block text-sm"
            disabled={importBundle.isPending}
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (!f) return;
              importBundle.mutate(f, {
                onSuccess: (d) =>
                  toast.success(
                    `Restored "${d.title}" — ${d.chunk_count} passages, ${d.embedded_count} already indexed.`,
                  ),
                onError: (err) =>
                  toast.error(
                    err instanceof Error ? err.message : "Import failed",
                  ),
              });
              e.target.value = "";
            }}
          />
          <p className="text-xs text-muted-foreground">
            A <code>.kbbundle.json.gz</code> exported from another install.
            Restoring skips parsing, de-identification and indexing entirely —
            for a full policy manual that is several hundred model calls and a
            couple of hours saved. Bundles from a different search model are
            refused, because vectors from two models are not comparable.
          </p>
        </div>
      </CardContent>
    </Card>
  );
}

function DocumentRow({ doc }: { doc: KBDocumentOut }) {
  const remove = useDeleteKBDocument();
  const checkConflicts = useCheckKBConflicts();
  const [showConflicts, setShowConflicts] = useState(false);
  const summary = conflictSummary(doc);
  const decided = doc.confirmed_conflict_count + doc.dismissed_conflict_count;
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
          <p className="mt-1 text-xs text-warning">
            De-identification flagged this for review. It is not searchable
            until someone clears it.
          </p>
        )}
        {doc.parse_error && (
          <p className="mt-1 text-xs text-destructive">{doc.parse_error}</p>
        )}
        <ConflictCheckStatus
          status={doc.conflict_check_status}
          detail={doc.conflict_check_detail ?? null}
          running={checkConflicts.isPending}
          onRun={() => checkConflicts.mutate(doc.id)}
        />
        {/* Surfaced on the row itself, not behind a click: the SME asked for
            conflicts to be called out during onboarding, and a count nobody
            sees is not called out. */}
        {summary && (
          <p className="mt-1 text-xs text-warning">
            {summary} — this office's policy contradicts the regulation.
          </p>
        )}
      </div>
      <StatusPill status={doc.parse_status} />
      <StatusPill status={doc.deid_status} />
      {(summary || decided > 0) && (
        <button
          type="button"
          className={cn(
            "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium",
            doc.open_conflict_count > 0
              ? "border-warning/40 bg-warning/10 text-warning"
              : "border-border bg-muted text-muted-foreground",
          )}
          aria-expanded={showConflicts}
          onClick={() => setShowConflicts((v) => !v)}
        >
          {doc.open_conflict_count + doc.confirmed_conflict_count} conflict
          {doc.open_conflict_count + doc.confirmed_conflict_count === 1 ? "" : "s"}
          {doc.dismissed_conflict_count > 0 &&
            ` · ${doc.dismissed_conflict_count} dismissed`}
        </button>
      )}
      {/* Plain links, not fetch(): the browser handles Content-Disposition
          itself, so a 200 MB SOP never has to sit in a JS blob first. */}
      <a
        className="text-sm underline underline-offset-4 hover:no-underline"
        href={`/api/admin/kb/documents/${doc.id}/download`}
        download
      >
        Download
      </a>
      {doc.chunk_count > 0 && (
        <a
          className="text-sm underline underline-offset-4 hover:no-underline"
          href={`/api/admin/kb/documents/${doc.id}/bundle`}
          download
          title="The finished ingest — chunks, vectors and the source file — so another install can restore it without re-processing"
        >
          Export bundle
        </a>
      )}
      {/* Only once de-identification has actually written its output — the
          endpoint 404s before that, and a dead link is worse than no link. */}
      {["done", "needs_human_review"].includes(doc.deid_status) && (
        <a
          className="text-xs text-muted-foreground underline underline-offset-4 hover:no-underline"
          href={`/api/admin/kb/documents/${doc.id}/download?variant=deidentified`}
          download
          title="The scrubbed text that is actually eligible to reach a model"
        >
          de-identified text
        </a>
      )}
      <Button
        size="sm"
        variant="ghost"
        disabled={remove.isPending}
        onClick={() => remove.mutate(doc.id)}
      >
        Remove
      </Button>
      {showConflicts && (
        <div className="basis-full pt-2">
          <KBConflictsPanel documentId={doc.id} />
        </div>
      )}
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
          override the regulation. Retrieval is available at every stage you
          switch on below; widening where local context is visible does not
          widen what it is allowed to be.
        </p>
      </div>

      <CapabilityBanner />
      <RetrievalControls />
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
