import { useBrand } from "@/hooks/useBrand";

export function BrandLogo({ className = "h-6" }: { className?: string }) {
  const brand = useBrand();
  if (!brand?.logo_url) {
    return <span className={`font-semibold ${className}`}>IRB Explorer</span>;
  }
  return (
    <img
      src={brand.logo_url}
      alt="Institution logo"
      className={className}
    />
  );
}
