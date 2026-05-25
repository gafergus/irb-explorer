import { createContext, useContext } from "react";
import type { BrandResponse } from "@/api/client";

export const BrandContext = createContext<BrandResponse | null>(null);

export function useBrand(): BrandResponse | null {
  return useContext(BrandContext);
}
