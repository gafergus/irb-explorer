import { useEffect, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { fetchBrandActive } from "@/api/client";
import { applyKitToRoot, loadFonts } from "@/lib/applyKit";
import { BrandContext } from "@/hooks/useBrand";

export function ThemeProvider({ children }: { children: ReactNode }) {
  const { data } = useQuery({
    queryKey: ["brand", "active"],
    queryFn: fetchBrandActive,
    staleTime: Infinity,
    retry: false,
  });

  useEffect(() => {
    if (!data) return;
    applyKitToRoot(data);
    loadFonts(data);
  }, [data]);

  return <BrandContext.Provider value={data ?? null}>{children}</BrandContext.Provider>;
}
