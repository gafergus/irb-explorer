import { useRef, useState } from "react";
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
import { useAttachDocument, useRemoveDocument } from "@/hooks/useStudies";
import { cn } from "@/lib/utils";

type StudyDetail = components["schemas"]["StudyDetail"];
type DocumentOut = components["schemas"]["DocumentOut"];

interface KindGroup {
  label: string;
  kinds: { value: string; label: string }[];
}

const KIND_GROUPS: KindGroup[] = [
  {
    label: "Core",
    kinds: [
      { value: "complete_application", label: "Complete Application" },
      { value: "protocol", label: "Protocol" },
      { value: "consent", label: "Consent" },
      { value: "hipaa_auth", label: "HIPAA Authorization" },
    ],
  },
  {
    label: "Drug",
    kinds: [
      { value: "ib_drug_label", label: "IB / Drug Label" },
      { value: "pharmacy_manual", label: "Pharmacy Manual" },
      { value: "fda_ind_ide_letter", label: "IND/IDE FDA Letter" },
    ],
  },
  {
    label: "Device",
    kinds: [
      { value: "ifu_user_manual", label: "IFU / User Manual" },
      { value: "fda_510k_pma_order", label: "510(k) / PMA Order" },
    ],
  },
  {
    label: "Study-specific",
    kinds: [
      { value: "lab_manual", label: "Lab Manual" },
      { value: "survey", label: "Survey" },
      { value: "recruitment_material", label: "Recruitment Material" },
    ],
  },
  { label: "Other", kinds: [{ value: "other", label: "Other" }] },
];

const TERMINAL_PARSE = new Set(["done", "failed"]);
const TERMINAL_DEID = new Set(["done", "failed", "needs_human_review"]);

interface Props {
  study: StudyDetail;
}

export function DocumentsPanel({ study }: Props) {
  const isDraft = study.status === "draft";
  const submission = study.submissions[0]; // initial; later: open submission
  const docs = submission?.documents ?? [];

  const attach = useAttachDocument(study.id);
  const remove = useRemoveDocument(study.id);
  const [kind, setKind] = useState("protocol");
  const fileRef = useRef<HTMLInputElement>(null);
  //: Which document is mid-confirmation. Removal changes what the model
  //: reads, so it asks first rather than acting on one click.
  const [confirming, setConfirming] = useState<string | null>(null);
  const [reason, setReason] = useState("");

  return (
    <Card>
      <CardHeader>
        <CardTitle>Documents</CardTitle>
        <CardDescription>
          {isDraft
            ? "Attach documents to this draft study. Each file parses + de-identifies in the background."
            : "The study is active — new documents require an amendment. Documents can still be removed."}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {isDraft && (
          <form
            className="flex flex-wrap items-end gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              const file = fileRef.current?.files?.[0];
              if (!file) {
                toast.error("Choose a file first.");
                return;
              }
              attach.mutate(
                { file, kind },
                {
                  onSuccess: () => {
                    toast.success(`Attached ${file.name}`);
                    if (fileRef.current) fileRef.current.value = "";
                  },
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Upload failed",
                    ),
                },
              );
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">File</span>
              <input
                ref={fileRef}
                type="file"
                accept=".pdf,.docx"
                className="text-sm"
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Kind</span>
              <select
                aria-label="Document kind"
                title="Document kind"
                value={kind}
                onChange={(e) => setKind(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
              >
                {KIND_GROUPS.map((g) => (
                  <optgroup key={g.label} label={g.label}>
                    {g.kinds.map((k) => (
                      <option key={k.value} value={k.value}>
                        {k.label}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </select>
            </label>
            <Button type="submit" disabled={attach.isPending}>
              {attach.isPending ? "Uploading…" : "Attach document"}
            </Button>
          </form>
        )}

        {docs.length === 0 ? (
          <p className="text-sm text-muted-foreground">No documents.</p>
        ) : (
          docs.map((d: DocumentOut) => {
            const parseDone = TERMINAL_PARSE.has(d.parse_status);
            const deidDone = TERMINAL_DEID.has(d.deid_status);
            return (
              <div
                key={d.id}
                className="rounded-md border border-border p-4 text-sm"
              >
                <div className="flex flex-wrap items-baseline justify-between gap-3">
                  <div>
                    <div className="font-medium">{d.filename}</div>
                    <div className="text-xs text-muted-foreground">
                      {d.kind} ·{" "}
                      {new Date(d.created_at).toLocaleTimeString()}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <Pill
                      label="parse"
                      value={d.parse_status}
                      done={parseDone}
                    />
                    <Pill label="de-id" value={d.deid_status} done={deidDone} />
                    {/* Plain links, not fetch(): the browser handles
                     *  Content-Disposition itself, so a large scan never has
                     *  to sit in a JS blob first. */}
                    <a
                      className="underline underline-offset-4 hover:no-underline"
                      href={`/api/studies/${study.id}/documents/${d.id}/download`}
                      download
                      title="The file exactly as uploaded"
                    >
                      Download
                    </a>
                    {deidDone && (
                      <a
                        className="text-muted-foreground underline underline-offset-4 hover:no-underline"
                        href={`/api/studies/${study.id}/documents/${d.id}/download?variant=deidentified`}
                        download
                        title="The scrubbed text the model was actually given"
                      >
                        de-identified text
                      </a>
                    )}
                    {confirming !== d.id && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7 px-2 text-xs text-muted-foreground hover:text-destructive"
                        title="Remove this document from the study"
                        onClick={() => {
                          setConfirming(d.id);
                          setReason("");
                        }}
                      >
                        Remove
                      </Button>
                    )}
                  </div>
                </div>

                {/* Confirmation. Removal takes the document out of the text
                 *  the model reads and out of the required-docs check, so it
                 *  is worth a sentence and a reason rather than one click. */}
                {confirming === d.id && (
                  <div className="mt-3 space-y-2 rounded-md border border-border bg-muted/40 p-3">
                    <p className="text-xs text-muted-foreground">
                      This takes the document off the study and out of the text
                      the review reads. It is not deleted — an admin can see it
                      in Admin → Documents and restore it.
                    </p>
                    <input
                      className="h-8 w-full rounded-md border border-border bg-background px-2 text-xs"
                      placeholder="Why is it being removed? (optional)"
                      aria-label="Reason for removing this document"
                      title="Reason for removing this document"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                    />
                    <div className="flex gap-2">
                      <Button
                        size="sm"
                        variant="destructive"
                        disabled={remove.isPending}
                        onClick={() =>
                          remove.mutate(
                            { documentId: d.id, reason: reason.trim() || undefined },
                            {
                              onSuccess: () => {
                                toast.success(`Removed ${d.filename}`);
                                setConfirming(null);
                              },
                              onError: (err) =>
                                toast.error(
                                  err instanceof Error
                                    ? err.message
                                    : "Remove failed",
                                ),
                            },
                          )
                        }
                      >
                        {remove.isPending ? "Removing…" : "Remove document"}
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setConfirming(null)}
                      >
                        Cancel
                      </Button>
                    </div>
                  </div>
                )}
                {(d.parse_error || d.deid_error) && (
                  <div className="mt-3 rounded-md bg-destructive/10 p-2 text-xs text-destructive">
                    {d.parse_error && (
                      <div>
                        <span className="font-medium">parse:</span>{" "}
                        {d.parse_error}
                      </div>
                    )}
                    {d.deid_error && (
                      <div>
                        <span className="font-medium">de-id:</span>{" "}
                        {d.deid_error}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })
        )}
      </CardContent>
    </Card>
  );
}

function Pill({
  label,
  value,
  done,
}: {
  label: string;
  value: string;
  done: boolean;
}) {
  const failed = value === "failed" || value === "needs_human_review";
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2 py-1 font-medium",
        failed && "bg-destructive/10 text-destructive",
        !failed && done && "bg-success/10 text-success",
        !failed && !done && "bg-muted text-muted-foreground",
      )}
    >
      <span className="font-normal text-muted-foreground">{label}</span>
      <span>{value.replace(/_/g, " ")}</span>
    </span>
  );
}
