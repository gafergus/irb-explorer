import type { BrandResponse } from "@/api/client";

const FONT_LINK_ATTR = "data-brand-font";

export function applyKitToRoot(brand: BrandResponse) {
  let style = document.getElementById("brand-vars") as HTMLStyleElement | null;
  if (!style) {
    style = document.createElement("style");
    style.id = "brand-vars";
    document.head.appendChild(style);
  }
  style.textContent = brand.css_variables;
}

export function loadFonts(brand: BrandResponse) {
  const families = [brand.kit.heading_font, brand.kit.body_font].filter(
    (f) => f.source === "google",
  );
  // Remove stale brand-font links not in the current set.
  document.querySelectorAll(`link[${FONT_LINK_ATTR}]`).forEach((el) => {
    const family = el.getAttribute(FONT_LINK_ATTR);
    if (!families.some((f) => f.family === family)) el.remove();
  });
  for (const f of families) {
    if (document.querySelector(`link[${FONT_LINK_ATTR}="${f.family}"]`)) continue;
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.setAttribute(FONT_LINK_ATTR, f.family);
    link.href = `https://fonts.googleapis.com/css2?family=${encodeURIComponent(f.family)}:wght@${f.weight}&display=swap`;
    document.head.appendChild(link);
  }
}
