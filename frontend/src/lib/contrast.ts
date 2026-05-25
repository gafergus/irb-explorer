function _hexToRgb(hex: string): [number, number, number] {
  const h = hex.replace("#", "");
  return [parseInt(h.substr(0,2),16), parseInt(h.substr(2,2),16), parseInt(h.substr(4,2),16)];
}
function _linear(v: number) {
  const x = v / 255;
  return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
}
function _relLuminance(hex: string) {
  const [r,g,b] = _hexToRgb(hex);
  return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b);
}
export function contrastRatio(fg: string, bg: string): number {
  const l1 = _relLuminance(fg), l2 = _relLuminance(bg);
  const [hi, lo] = l1 > l2 ? [l1, l2] : [l2, l1];
  return Number(((hi + 0.05) / (lo + 0.05)).toFixed(1));
}
export const HEX_RE = /^#[0-9a-fA-F]{6}$/;
