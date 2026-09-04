/** Where removed documents go.
 *
 *  Analysts remove documents from a study; nothing is destroyed. A document
 *  that was in front of the model when a finding was made is part of why that
 *  finding says what it says, and an audit trail whose evidence can be made to
 *  disappear is not one. "Removed by mistake" is also routine, and must not be
 *  permanent — hence Restore.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import type { components } from "@/api/types.gen";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Button } from "@/components/ui/button";

type RemovedDocumentOut = components["schemas"]["RemovedDocumentOut"];

const BASE = "/api/admin/documents";

async function jsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.text();
    throw new Error(body || `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

function useRemovedDocuments() {
  return useQuery({
    queryKey: ["admin", "removed-documents"],
    queryFn: async () =>
      jsonOrThrow<RemovedDocumentOut[]>(await fetch(`${BASE}/removed`)),
  });
}

function useRestoreDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (documentId: string) =>
      jsonOrThrow<RemovedDocumentOut>(
        await fetch(`${BASE}/${documentId}/restore`, { method: "POST" }),
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["admin", "removed-documents"] });
      // The document reappears on its study, so that view is stale too.
      qc.invalidateQueries({ queryKey: ["studies"] });
    },
  });
}

export function RemovedDocumentsPanel() {
  const q = useRemovedDocuments();
  const restore = useRestoreDocument();

  return (
    <Card>
      <CardHeader>
        <CardTitle>Removed documents</CardTitle>
        <CardDescription>
          Documents analysts have taken off a study. Nothing here is deleted —
          the record and the file both remain, and restoring one puts it back
          on its study and back into the text the review reads.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {q.isLoading && (
          <p className="text-sm text-muted-foreground">Loading…</p>
        )}
        {q.error && (
          <p className="text-sm text-destructive">
            {q.error instanceof Error ? q.error.message : "Failed to load"}
          </p>
        )}
        {q.data?.length === 0 && (
          <p className="text-sm text-muted-foreground">
            No documents have been removed.
          </p>
        )}

        {q.data?.map((d) => (
          <div
            key={d.id}
            className="flex flex-wrap items-start justify-between gap-3 rounded-md border border-border p-4 text-sm"
          >
            <div className="min-w-0">
              <div className="font-medium">{d.filename}</div>
              <div className="text-xs text-muted-foreground">
                {d.kind.replace(/_/g, " ")} · {d.study_title}
              </div>
              <div className="mt-1 text-xs text-muted-foreground">
                Removed {new Date(d.removed_at).toLocaleString()}
                {/* The snapshot first: the id is what the row joins on, but
                 *  "by 9f3c..." names nobody, and the account may be gone. */}
                {d.removed_by_name || d.removed_by_user_id
                  ? ` by ${d.removed_by_name ?? d.removed_by_user_id}`
                  : ""}
              </div>
              {d.removed_reason && (
                <p className="mt-1 text-xs italic text-muted-foreground">
                  &ldquo;{d.removed_reason}&rdquo;
                </p>
              )}
              {/* Retention is a separate matter and keeps running: a removed
               *  document's blobs are still purged on schedule. Restoring one
               *  then restores the record, not the file — say so rather than
               *  implying the bytes come back. */}
              {d.retention_purged_at && (
                <p className="mt-1 text-xs text-warning">
                  File purged by retention on{" "}
                  {new Date(d.retention_purged_at).toLocaleDateString()} —
                  restoring returns the record, not the file.
                </p>
              )}
            </div>
            <Button
              size="sm"
              variant="outline"
              disabled={restore.isPending}
              title="Put this document back on its study"
              onClick={() =>
                restore.mutate(d.id, {
                  onSuccess: () => toast.success(`Restored ${d.filename}`),
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Restore failed",
                    ),
                })
              }
            >
              Restore
            </Button>
          </div>
        ))}
      </CardContent>
    </Card>
  );
}
