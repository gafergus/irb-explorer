import { BrandLogo } from "@/components/BrandLogo";
import { useBrand } from "@/hooks/useBrand";

function institutionName(sourceUrl: string | undefined): string {
  if (!sourceUrl) return "";
  try {
    return new URL(sourceUrl).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/**
 * Full-width brand band painted in the institution's secondary color — the
 * signature hue (e.g. a university's maroon) that primary alone doesn't carry.
 * Renders globally above every page; shows nothing until a brand kit is active.
 */
export function BrandBand() {
  const brand = useBrand();
  if (!brand) return null;
  const name = institutionName(brand.source_url);

  return (
    <div
      className="w-full bg-secondary text-secondary-foreground"
      aria-label={name ? `${name} branding` : "Institution branding"}
    >
      <div className="mx-auto flex max-w-5xl items-center gap-3 px-8 py-2.5">
        <BrandLogo className="h-6 w-auto" />
        {name && <span className="text-sm font-medium tracking-wide">{name}</span>}
      </div>
    </div>
  );
}
