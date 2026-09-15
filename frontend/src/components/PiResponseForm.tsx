/** Record the PI's response to a contingent determination.
 *
 *  SME round two, item 3 (2026-09-14): once the letter is issued the analyst
 *  can "push through a response from a PI". The response arrives as the PI's
 *  own documents — a revised protocol, a revised consent form — each with a
 *  kind, so the required-documents check can see a missing form arrive and
 *  the model can tell a revised consent form from the one it revises. Every
 *  file goes through parse and de-identification before anything reads it.
 *
 *  A summary with no files is still a revision (the original R6 loop, where
 *  the analyst summarised the response in text); it just cannot be reviewed
 *  by the model, since there is nothing de-identified to read.
 */
import { useState } from "react";

import { Button } from "@/components/ui/button";

/** Document kinds a PI response may carry. Same vocabulary as intake
 *  (`db.models.DocumentKind`); "other" first because a cover letter is the
 *  common case. */
const RESPONSE_KINDS: { value: string; label: string }[] = [
  { value: "other", label: "Other / cover letter" },
  { value: "protocol", label: "Protocol (revised)" },
  { value: "consent", label: "Consent form (revised)" },
  { value: "complete_application", label: "IRB application (revised)" },
  { value: "hipaa_auth", label: "HIPAA authorization" },
  { value: "recruitment_material", label: "Recruitment material" },
  { value: "survey", label: "Survey" },
  { value: "ib_drug_label", label: "IB / drug label" },
  { value: "ifu_user_manual", label: "IFU / user manual" },
  { value: "fda_510k_pma_order", label: "510(k) / PMA order" },
  { value: "fda_ind_ide_letter", label: "IND / IDE letter" },
  { value: "pharmacy_manual", label: "Pharmacy manual" },
  { value: "lab_manual", label: "Lab manual" },
];

interface Row {
  file: File;
  kind: string;
}

interface Props {
  /** Files + parallel kinds + summary. */
  onSubmitDocuments: (args: { files: File[]; kinds: string[]; summary: string }) => Promise<unknown>;
  /** Summary only — the text-only resubmission. */
  onSubmitSummary: (summary: string) => Promise<unknown>;
  pending: boolean;
  onDone?: () => void;
}

export function PiResponseForm({ onSubmitDocuments, onSubmitSummary, pending, onDone }: Props) {
  const [rows, setRows] = useState<Row[]>([]);
  const [summary, setSummary] = useState("");

  const addFiles = (list: FileList | null) => {
    if (!list) return;
    const added = Array.from(list).map((file) => ({ file, kind: "other" }));
    setRows((r) => [...r, ...added]);
  };
  const canSubmit = rows.length > 0 || summary.trim().length > 0;

  async function submit() {
    if (rows.length > 0) {
      await onSubmitDocuments({
        files: rows.map((r) => r.file),
        kinds: rows.map((r) => r.kind),
        summary: summary.trim(),
      });
    } else {
      await onSubmitSummary(summary.trim());
    }
    setRows([]);
    setSummary("");
    onDone?.();
  }

  return (
    <div className="space-y-3 rounded-md border border-border p-3">
      <div className="text-sm font-medium">Record PI response</div>
      <p className="text-xs text-muted-foreground">
        Attach the PI's response documents. Each is parsed and de-identified before
        VIA reads it; then you can ask VIA to review the response against the
        stipulations.
      </p>
      <label className="flex flex-col gap-1 text-sm">
        <span className="font-medium">Response documents</span>
        <input
          type="file"
          multiple
          aria-label="PI response documents"
          title="PI response documents"
          accept=".pdf,.docx,.md,.markdown"
          onChange={(e) => {
            addFiles(e.target.files);
            e.target.value = "";
          }}
          className="text-sm"
        />
      </label>
      {rows.length > 0 && (
        <ul className="space-y-1">
          {rows.map((row, i) => (
            <li key={`${row.file.name}-${i}`} className="flex flex-wrap items-center gap-2 text-sm">
              <span className="flex-1 truncate">{row.file.name}</span>
              <select
                aria-label={`Kind of ${row.file.name}`}
                title={`Kind of ${row.file.name}`}
                value={row.kind}
                onChange={(e) =>
                  setRows((rs) =>
                    rs.map((r, idx) => (idx === i ? { ...r, kind: e.target.value } : r)),
                  )
                }
                className="h-8 rounded-md border border-border bg-background px-2 text-xs"
              >
                {RESPONSE_KINDS.map((k) => (
                  <option key={k.value} value={k.value}>
                    {k.label}
                  </option>
                ))}
              </select>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => setRows((rs) => rs.filter((_, idx) => idx !== i))}
              >
                ✕
              </Button>
            </li>
          ))}
        </ul>
      )}
      <textarea
        value={summary}
        onChange={(e) => setSummary(e.target.value)}
        placeholder="Optional summary of the PI's response…"
        aria-label="PI response summary"
        className="min-h-[60px] w-full rounded-md border border-border bg-background px-2 py-1.5 text-sm"
      />
      <div className="flex items-center gap-3">
        <Button disabled={pending || !canSubmit} onClick={submit}>
          {pending ? "Recording…" : "Record PI response"}
        </Button>
        {rows.length === 0 && summary.trim() && (
          <span className="text-xs text-muted-foreground">
            No documents attached — VIA will not be able to review this response.
          </span>
        )}
      </div>
    </div>
  );
}
