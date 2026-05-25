import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { postBrandExtract, getBrandExtractStatus, type ExtractStatus, type BrandKit } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { contrastRatio, HEX_RE } from "@/lib/contrast";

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

const TOKEN_BG_FOR: Record<string, "surface" | "surface_alt" | "primary" | "secondary"> = {
  primary_on_surface: "surface",
  white_on_primary: "primary",
  secondary_on_surface: "surface",
  accent_on_surface: "surface",
  text_on_surface: "surface",
  text_muted_on_surface: "surface",
  text_on_surface_alt: "surface_alt",
};

function ConfirmTokensPanel({
  extracted, applied, onApplied, onContinue,
}: {
  extracted: ExtractStatus;
  applied: BrandKit;
  onApplied: (k: BrandKit) => void;
  onContinue: () => void;
}) {
  const setToken = (key: keyof BrandKit, value: string) => onApplied({ ...applied, [key]: value as any });

  // Recompute pass/fail client-side so the analyst sees instant feedback when
  // they pick a custom hex. Server re-checks on confirm.
  const checks = extracted.contrast_report.tokens.map((t) => {
    const bgKey = TOKEN_BG_FOR[t.token];
    const bg = bgKey === "primary" ? applied.primary
      : bgKey === "secondary" ? applied.secondary
      : bgKey === "surface_alt" ? applied.surface_alt
      : applied.surface;
    // pick the foreground token whose name matches t.token's prefix
    const fgField = t.token.startsWith("white_on_") ? "surface"
      : t.token.startsWith("text_muted_") ? "text_muted"
      : t.token.startsWith("text_on_") ? "text"
      : t.token.startsWith("primary_") ? "primary"
      : t.token.startsWith("secondary_") ? "secondary"
      : "accent";
    const fg = (applied as any)[fgField] as string;
    const ratio = contrastRatio(fg, bg);
    return { ...t, fg, bg, ratio, passes_aa: ratio >= t.threshold };
  });
  const anyFail = checks.some((c) => !c.passes_aa);

  const TokenSwatch = ({ name, kitKey, candidates }: { name: string; kitKey: keyof BrandKit; candidates: string[] }) => {
    const [custom, setCustom] = useState("");
    const current = applied[kitKey] as string;
    return (
      <div className="border-b py-3">
        <div className="text-sm font-medium mb-2">{name}</div>
        <div className="flex flex-wrap gap-2 items-center">
          {candidates.map((c) => (
            <button
              type="button"
              key={c}
              onClick={() => setToken(kitKey, c)}
              className={`flex items-center gap-2 px-2 py-1 border rounded text-xs font-mono ${current === c ? "ring-2 ring-primary" : ""}`}
            >
              <span className="w-4 h-4 rounded" style={{ background: c }} />
              {c}
            </button>
          ))}
          <input
            value={custom}
            onChange={(e) => setCustom(e.target.value)}
            onBlur={() => HEX_RE.test(custom) && setToken(kitKey, custom)}
            placeholder="#custom"
            aria-label={`Custom hex for ${name}`}
            title={`Custom hex for ${name}`}
            className="px-2 py-1 border rounded text-xs font-mono w-24"
          />
        </div>
      </div>
    );
  };

  return (
    <Card className="p-4">
      <h2 className="font-medium mb-3">Confirm or substitute each token</h2>
      <p className="text-sm text-muted-foreground mb-3">
        Failing tokens must be replaced before continuing.
      </p>

      <TokenSwatch name="Primary" kitKey="primary" candidates={extracted.raw_kit.primary_candidates ?? [applied.primary]} />
      <TokenSwatch name="Secondary" kitKey="secondary" candidates={extracted.raw_kit.secondary_candidates ?? [applied.secondary]} />
      <TokenSwatch name="Accent" kitKey="accent" candidates={extracted.raw_kit.accent_candidates ?? [applied.accent]} />

      <div className="mt-4">
        <div className="text-sm font-medium mb-2">Contrast report</div>
        <ul className="text-xs space-y-1">
          {checks.map((c) => (
            <li key={c.token} className={c.passes_aa ? "text-green-700" : "text-destructive font-medium"}>
              {c.token}: {c.ratio}:1 ({c.passes_aa ? "passes" : `fails — needs ${c.threshold}`})
              {!c.passes_aa && c.suggested && (
                <button
                  type="button"
                  onClick={() => {
                    const fgField = c.token.startsWith("text_muted_") ? "text_muted"
                      : c.token.startsWith("text_") ? "text"
                      : c.token.startsWith("primary_") ? "primary"
                      : c.token.startsWith("secondary_") ? "secondary"
                      : "accent";
                    setToken(fgField as keyof BrandKit, c.suggested!);
                  }}
                  className="ml-2 underline"
                >
                  use {c.suggested}
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-4">
        <Button disabled={anyFail} onClick={onContinue}>
          {anyFail ? "Resolve failing tokens to continue" : "Continue to preview"}
        </Button>
      </div>
    </Card>
  );
}

// Placeholder implemented in next task.
function PreviewAndConfirmPanel(_props: { versionId: number; appliedKit: BrandKit }) {
  return <Card className="p-4"><p>Preview UI in Task 14.</p></Card>;
}
