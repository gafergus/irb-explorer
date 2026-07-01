import { useBrand } from "@/hooks/useBrand";

/**
 * Renders the active institution's logo (served from /api/brand/assets/…).
 * Renders nothing when no brand kit is active or the kit has no logo, so it is
 * safe to drop into any page header.
 */
export function BrandLogo({ className = "h-9 w-auto" }: { className?: string }) {
  const brand = useBrand();
  if (!brand?.logo_url) return null;

  let host = "";
  try {
    host = brand.source_url ? new URL(brand.source_url).hostname : "";
  } catch {
    host = "";
  }
  const alt = host ? `${host} logo` : "Institution logo";

  return <img src={brand.logo_url} alt={alt} className={className} />;
}
