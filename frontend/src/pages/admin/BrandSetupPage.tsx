import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { postBrandExtract, getBrandExtractStatus, type ExtractStatus, type BrandKit } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

type Step = "url" | "extracting" | "confirm" | "preview";

export function BrandSetupPage() {
  const [step, setStep] = useState<Step>("url");
  const [url, setUrl] = useState("");
  const [guidelinesUrl, setGuidelinesUrl] = useState("");
  const [extracted, setExtracted] = useState<ExtractStatus | null>(null);
  const [applied, setApplied] = useState<BrandKit | null>(null);

  const extractMutation = useMutation({
    mutationFn: () => postBrandExtract(url, guidelinesUrl || undefined),
    onSuccess: async ({ version_id }) => {
      const status = await getBrandExtractStatus(version_id);
      setExtracted(status);
      setApplied(status.applied_kit);
      setStep("confirm");
    },
  });

  return (
    <div className="max-w-3xl mx-auto p-6">
      <h1 className="text-2xl font-heading mb-1">Institution branding setup</h1>
      <p className="text-sm text-muted-foreground mb-6">Step {step === "url" ? 1 : step === "extracting" ? 2 : step === "confirm" ? 3 : 4} of 4</p>

      {step === "url" && (
        <Card className="p-4">
          <label htmlFor="brand-url" className="block text-sm font-medium mb-1">Institution website URL</label>
          <input
            id="brand-url"
            type="url"
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            placeholder="https://www.example.edu"
            className="w-full border rounded px-3 py-2 text-sm font-mono mb-3"
          />
          <label htmlFor="brand-guidelines-url" className="block text-sm font-medium mb-1">Brand guidelines URL (optional)</label>
          <input
            id="brand-guidelines-url"
            type="url"
            value={guidelinesUrl}
            onChange={(e) => setGuidelinesUrl(e.target.value)}
            placeholder="https://www.example.edu/brand-guidelines.pdf"
            className="w-full border rounded px-3 py-2 text-sm font-mono mb-4"
          />
          <Button
            disabled={!url || extractMutation.isPending}
            onClick={() => { setStep("extracting"); extractMutation.mutate(); }}
          >
            Extract
          </Button>
        </Card>
      )}

      {step === "extracting" && (
        <Card className="p-4">
          <p className="font-medium mb-2">Extracting brand from {url}…</p>
          <div className="space-y-1 text-sm text-muted-foreground">
            <div>✓ Rendering page (Playwright)</div>
            <div>✓ Scraping meta + fonts</div>
            <div>✓ Sampling palette</div>
            <div>… Calling vision LLM (audit-logged)</div>
          </div>
          {extractMutation.isError && (
            <p className="text-destructive mt-3 text-sm">{String(extractMutation.error)}</p>
          )}
        </Card>
      )}

      {step === "confirm" && extracted && applied && (
        <ConfirmTokensPanel
          extracted={extracted}
          applied={applied}
          onApplied={setApplied}
          onContinue={() => setStep("preview")}
        />
      )}

      {step === "preview" && extracted && applied && (
        <PreviewAndConfirmPanel
          versionId={extracted.version_id}
          appliedKit={applied}
        />
      )}
    </div>
  );
}

// Placeholders implemented in next tasks.
function ConfirmTokensPanel(props: { extracted: ExtractStatus; applied: BrandKit; onApplied: (k: BrandKit) => void; onContinue: () => void }) {
  return <Card className="p-4"><p>Token confirmation UI in Task 13.</p><Button onClick={props.onContinue}>Continue (stub)</Button></Card>;
}
function PreviewAndConfirmPanel(_props: { versionId: number; appliedKit: BrandKit }) {
  return <Card className="p-4"><p>Preview UI in Task 14.</p></Card>;
}
