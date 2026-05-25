import { useBrand } from "@/hooks/useBrand";

export function OrgName() {
  const brand = useBrand();
  return <span>{brand?.source_url ? new URL(brand.source_url).hostname : "IRB Explorer"}</span>;
}
