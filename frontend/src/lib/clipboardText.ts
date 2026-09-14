/** What an analyst gets when they press Copy.
 *
 *  The destination is an email or a Word document, never another markdown
 *  renderer, so everything here produces plain prose: no `**`, no `#`, and a
 *  citation written the way a letter would write it ("45 CFR 46.111(a)(4)"),
 *  not the corpus lookup key it is stored under ("45_CFR_46.111(a)(4)").
 *
 *  Pure functions, kept apart from the button so the composition can be
 *  asserted without a DOM.
 */

/** "45_CFR_46.111(a)(4)" → "45 CFR 46.111(a)(4)"; "21_CFR_50.25" → "21 CFR 50.25". */
export function citationText(sectionId: string | null | undefined): string | null {
  if (!sectionId) return null;
  return sectionId.replace(/_/g, " ");
}

/** Strip markdown syntax from a rendered letter, keeping its lines.
 *
 *  Numbered and dashed lists survive as they are — they read fine in an
 *  email. Underscore runs (`____`, a signature line) are left alone: the
 *  italic rule needs a non-underscore between its markers, and the escape
 *  rule only removes the backslash.
 */
export function plainText(markdown: string): string {
  return markdown
    .replace(/\r\n/g, "\n")
    .replace(/^```.*$/gm, "")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^\s*(-{3,}|\*{3,})\s*$/gm, "")
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\*\*(?=[^\s*])([\s\S]+?)(?<=[^\s*])\*\*/g, "$1")
    .replace(/(^|[^\w_\\])__(?=[^\s_])([^_\n]+?)(?<=[^\s_\\])__(?!\w)/g, "$1$2")
    .replace(/(^|[^\w*\\])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*\\])\*(?!\w)/g, "$1$2")
    .replace(/(^|[^\w_\\])_(?=[^\s_])([^_\n]+?)(?<=[^\s_\\])_(?!\w)/g, "$1$2")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/^>\s?/gm, "")
    .replace(/^(\s*)[*+]\s+/gm, "$1- ")
    .replace(/\\([\\`*_{}[\]()#+\-.!>])/g, "$1")
    .replace(/[ \t]+$/gm, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

export interface FindingForClipboard {
  finding_text: string;
  modified_text?: string | null;
  status?: string;
  severity?: string | null;
  evidence_excerpt?: string | null;
  citation_section_id?: string | null;
}

/** One finding as an analyst would paste it: the text (the analyst's edit
 *  when there is one), the evidence quoted, and the citation last. */
export function findingClipboardText(finding: FindingForClipboard): string {
  const text =
    finding.status === "modified" && finding.modified_text
      ? finding.modified_text
      : finding.finding_text;
  const lines = [
    finding.severity ? `Finding (${finding.severity}): ${text}` : `Finding: ${text}`,
  ];
  if (finding.evidence_excerpt) {
    lines.push(`Evidence: "${finding.evidence_excerpt.trim()}"`);
  }
  const citation = citationText(finding.citation_section_id);
  if (citation) lines.push(`Citation: ${citation}`);
  return lines.join("\n");
}

/** "1. Please add the risks of the blood draw. (45 CFR 46.111(a)(4))" */
export function stipulationClipboardText(
  seq: number,
  text: string,
  citationSectionId: string | null | undefined,
): string {
  const citation = citationText(citationSectionId);
  const body = text.trim();
  return citation ? `${seq}. ${body} (${citation})` : `${seq}. ${body}`;
}

/** The outcome line, with the recorded rationale under it when there is one. */
export function outcomeClipboardText(
  outcomeLabel: string,
  rationale: string | null | undefined,
): string {
  const head = `Determination: ${outcomeLabel}`;
  const why = rationale?.trim();
  return why ? `${head}\nRationale: ${why}` : head;
}
