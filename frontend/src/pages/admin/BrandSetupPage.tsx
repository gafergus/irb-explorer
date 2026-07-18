import { useState, useEffect, useMemo, useRef } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { postBrandExtract, getBrandExtractStatus, postBrandConfirm, type ExtractStatus, type BrandKit } from "@/api/client";
import { applyKitToRoot, loadFonts } from "@/lib/applyKit";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { contrastRatio, HEX_RE } from "@/lib/contrast";
import { RevertPanel } from "./RevertPanel";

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

      {step === "url" && <RevertPanel />}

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
            <div className="mt-3">
              <p className="text-destructive text-sm">
                {extractMutation.error instanceof Error
                  ? extractMutation.error.message
                  : "Extraction failed."}
              </p>
              <Button variant="outline" className="mt-3" onClick={() => setStep("url")}>
                Back
              </Button>
            </div>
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
              {!c.passes_aa && c.suggested && c.suggested_field && (
                <button
                  type="button"
                  onClick={() => setToken(c.suggested_field!, c.suggested!)}
                  className="ml-2 underline"
                >
                  use {c.suggested} for {c.suggested_field}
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

export function PreviewAndConfirmPanel({
  versionId, appliedKit,
}: { versionId: number; appliedKit: BrandKit }) {
  const queryClient = useQueryClient();

  const confirmedRef = useRef(false);
  const cssVars = useMemo(() => synthCssVars(appliedKit), [appliedKit]);

  useEffect(() => {
    const prior = document.getElementById("brand-vars")?.textContent ?? "";
    const fake: any = { kit: appliedKit, css_variables: cssVars, version_id: versionId, source_url: "", logo_url: null, favicon_url: null };
    applyKitToRoot(fake);
    loadFonts(fake);
    return () => {
      // Restore prior brand variables on unmount unless we already confirmed.
      // After confirm the ThemeProvider re-fetch owns #brand-vars; restoring the
      // stale pre-preview vars here would wipe the just-activated kit (so the
      // brand appeared to "not apply" once you navigated away).
      if (confirmedRef.current) return;
      const style = document.getElementById("brand-vars") as HTMLStyleElement | null;
      if (style) style.textContent = prior;
    };
  }, [cssVars, appliedKit, versionId]);

  const confirmMutation = useMutation({
    mutationFn: () => postBrandConfirm(versionId, appliedKit, []),
    onSuccess: async () => {
      confirmedRef.current = true;
      await queryClient.invalidateQueries({ queryKey: ["brand", "active"] });
    },
  });

  return (
    <Card className="p-4">
      <h2 className="font-medium mb-2">Live preview</h2>
      <p className="text-sm text-muted-foreground mb-3">
        Open any other tab in IRB Explorer to see the kit applied. Confirm
        when ready — the active brand kit flips atomically.
      </p>
      <Button onClick={() => confirmMutation.mutate()} disabled={confirmMutation.isPending}>
        {confirmMutation.isPending ? "Confirming…" : "Confirm & activate"}
      </Button>
      {confirmMutation.isSuccess && (
        <p className="text-green-700 mt-3 text-sm">
          Activated. Navigating to /admin/brand reloads the brand kit on next request.
        </p>
      )}
      {confirmMutation.isError && (
        <p className="text-destructive mt-3 text-sm">{String(confirmMutation.error)}</p>
      )}
    </Card>
  );
}

function rgbHex(hex: string) {
  const h = hex.replace("#", "");
  return [parseInt(h.substr(0,2),16), parseInt(h.substr(2,2),16), parseInt(h.substr(4,2),16)];
}
function hexToHsl(hex: string): string {
  const [R,G,B] = rgbHex(hex).map(v => v/255);
  const max = Math.max(R,G,B), min = Math.min(R,G,B), l = (max+min)/2;
  let h = 0, s = 0;
  if (max !== min) {
    const d = max - min;
    s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    if (max === R) h = (G - B) / d + (G < B ? 6 : 0);
    else if (max === G) h = (B - R) / d + 2;
    else h = (R - G) / d + 4;
    h /= 6;
  }
  return `${Math.round(h*360)} ${Math.round(s*100)}% ${Math.round(l*100)}%`;
}
function synthCssVars(kit: BrandKit): string {
  return `:root {
  --primary: ${hexToHsl(kit.primary)};
  --primary-foreground: ${hexToHsl(kit.surface)};
  --secondary: ${hexToHsl(kit.secondary)};
  --secondary-foreground: ${hexToHsl(kit.surface)};
  --accent: ${hexToHsl(kit.accent)};
  --accent-foreground: ${hexToHsl(kit.surface)};
  --background: ${hexToHsl(kit.surface)};
  --foreground: ${hexToHsl(kit.text)};
  --muted: ${hexToHsl(kit.surface_alt)};
  --muted-foreground: ${hexToHsl(kit.text_muted)};
  --surface: ${hexToHsl(kit.surface)};
  --surface-alt: ${hexToHsl(kit.surface_alt)};
  --radius: ${kit.radius_px}px;
  --font-body: "${kit.body_font.family}";
  --font-heading: "${kit.heading_font.family}";
}`;
}
