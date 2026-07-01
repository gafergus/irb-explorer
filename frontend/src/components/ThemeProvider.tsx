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
    if (data === undefined) return; // still loading — leave the current paint alone
    if (data === null) {
      // No active brand: drop the injected vars so index.css defaults (the
      // white/near-black theme) take over without needing a reload.
      document.getElementById("brand-vars")?.remove();
      return;
    }
    applyKitToRoot(data);
    loadFonts(data);
  }, [data]);

  return <BrandContext.Provider value={data ?? null}>{children}</BrandContext.Provider>;
}
