"""Generate the IRB Explorer desktop-app test plan as a .docx.

    PYTHONPATH=src .venv/bin/python scripts/gen_test_plan_docx.py

Output: ~/Desktop/IRB_Explorer_Test_Plan.docx
"""

from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

OUT = Path.home() / "Desktop" / "IRB_Explorer_Test_Plan.docx"
DOCS = "~/Desktop/IRB_Test_Documents"


def h(doc, text, level):
    p = doc.add_heading(text, level=level)
    return p


def para(doc, text, bold=False, italic=False, size=10.5):
    p = doc.add_paragraph()
    r = p.add_run(text)
    r.bold = bold
    r.italic = italic
    r.font.size = Pt(size)
    return p


def bullets(doc, items):
    for it in items:
        p = doc.add_paragraph(style="List Bullet")
        r = p.add_run(it)
        r.font.size = Pt(10.5)


def steps_table(doc, rows):
    """rows: list of (step, action, expected)."""
    t = doc.add_table(rows=1, cols=3)
    t.style = "Light Grid Accent 1"
    hdr = t.rows[0].cells
    for i, label in enumerate(("#", "Action", "Expected result")):
        hdr[i].text = ""
        run = hdr[i].paragraphs[0].add_run(label)
        run.bold = True
        run.font.size = Pt(10)
    for step, action, expected in rows:
        c = t.add_row().cells
        for i, val in enumerate((step, action, expected)):
            c[i].text = ""
            r = c[i].paragraphs[0].add_run(val)
            r.font.size = Pt(9.5)
    doc.add_paragraph()
    return t


def case(doc, cid, title, objective, docset, rows):
    h(doc, f"{cid} — {title}", 2)
    para(doc, f"Objective: {objective}", italic=True)
    if docset:
        para(doc, f"Document set: {docset}")
    steps_table(doc, rows)


def main() -> None:
    doc = Document()

    # Title
    t = doc.add_heading("IRB Explorer — Desktop App Test Plan", 0)
    t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run("Validating the signed/notarized macOS app end-to-end with the synthetic IRB submission sets")
    r.italic = True
    r.font.size = Pt(11)
    r.font.color.rgb = RGBColor(0x55, 0x55, 0x55)

    # 1. Scope
    h(doc, "1. Scope & objectives", 1)
    para(doc, "This plan validates the packaged IRB Explorer desktop application "
              "(IRB Explorer.dmg) from install through the complete six-stage review "
              "workflow, using four synthetic IRB submissions. It exercises every built "
              "stage — Intake, Jurisdictional, Triage, Review, and Determination "
              "(including the Contingent PI-revision loop) — plus the admin surfaces "
              "(ML packs, Environment) and the in-app docs viewer.")
    bullets(doc, [
        "The system is advisory: every finding traces to document text + a regulatory section.",
        "Letters are drafts until an analyst confirms; the analyst owns every transition.",
        "All documents are synthetic. PHI (names, MRNs, DOBs, phones, emails) is fictional.",
    ])

    # 2. Environment
    h(doc, "2. Environment & preconditions", 1)
    steps_table(doc, [
        ("E1", "macOS (Apple Silicon), IRB Explorer.dmg", "Signed + notarized; opens with no Gatekeeper warning"),
        ("E2", "Anthropic API key", "Required for the LLM stages (jurisdictional, triage, review). Offline mode runs de-identification only."),
        ("E3", "Docling ML pack (docling-parser-pack.tar.gz)", "Installed via Admin → Components → Install from file. Required for document parsing / de-identification."),
        ("E4", f"Test documents at {DOCS}", "Four complete submission sets (see §3)"),
        ("E5", "Per-user data dir", "~/Library/Application Support/IRB Explorer/ — DB, keys, packs, caches"),
    ])

    # 3. Test data
    h(doc, "3. Test data", 1)
    steps_table(doc, [
        ("Set 1", "1_Exempt_-_Anonymous_Survey (application, research plan, survey, info-sheet consent, recruitment)",
         "Should triage to Exempt"),
        ("Set 2", "2_Expedited_-_Chart_Review (application, protocol, consent, HIPAA auth, recruitment)",
         "Should triage to an Expedited pathway"),
        ("Set 3", "3_Convened_-_Drug_Trial (application, protocol, consent, HIPAA auth, IB/drug label, recruitment)",
         "Should triage to Convened (greater than minimal risk, drug)"),
        ("Set 4", "4_Deficient_-_Findings_Demo (application, deficient protocol, deficient consent, coercive recruitment; HIPAA auth deliberately omitted)",
         "Should triage to Convened and produce multiple MAJOR findings + a missing-required-document flag"),
    ])

    # 4. Cases
    h(doc, "4. Test cases", 1)

    case(doc, "TC-00", "Install & first-run setup", "Verify Gatekeeper, the two-step setup, and the self-closing admin creation.", None, [
        ("0.1", "Open IRB Explorer.dmg; drag app to Applications; launch", "No Gatekeeper warning (Notarized Developer ID). App window opens."),
        ("0.2", "Setup step 1 — create admin username + password", "Nothing pre-filled; no default account ships. Account is created as admin."),
        ("0.3", "Setup step 2 — paste Anthropic key (or choose Offline)", "Accepted; key stored on this Mac only (0600). Invalid key format rejected."),
        ("0.4", "Land in the app", "Signed in as admin; Dashboard renders; Admin + Docs reachable."),
        ("0.5", "Attempt a second admin creation via /api/desktop/setup-admin", "409 — endpoint is self-closing once a user exists."),
    ])

    case(doc, "TC-01", "Admin → Components (ML packs)", "Verify both install paths and the supply-chain guard.", None, [
        ("1.1", "Open Admin → Components", "Catalog lists docling-parser and spacy-en-lg with size/version/status."),
        ("1.2", "Inspect the Download button on an unpinned pack", "Disabled, with a hint: URL install requires a pinned checksum."),
        ("1.3", "Install from file → docling-parser-pack.tar.gz", "Status becomes Installed."),
        ("1.4", "Quit and relaunch the app", "Pack activates at startup; document parsing now works."),
    ])

    case(doc, "TC-02", "In-app documentation", "Verify the usage docs are readable in the app.", None, [
        ("2.1", "Click Docs in the dashboard header", "Sidebar lists: Overview & Usage, Walkthrough, SME Review Packet, Roadmap, Open Asks, Architecture."),
        ("2.2", "Open Overview & Usage", "Markdown renders (headings, tables, code)."),
        ("2.3", "Request a non-whitelisted doc (e.g. CLAUDE.md)", "404 — only usage docs are exposed; no arbitrary file paths."),
    ])

    case(doc, "TC-03", "Exempt pathway (end-to-end)", "A minimal-risk anonymous survey flows to an Approved determination.", "Set 1 — Exempt", [
        ("3.1", "New Study → upload the 5 documents with their kinds", "Each document parses and de-identifies (parse: done, de-id: done)."),
        ("3.2", "Submit for review", "Intake completes; Jurisdictional stage becomes applicable."),
        ("3.3", "Run jurisdictional gates; accept each", "is_research = yes; human_subjects = yes; institution_engaged = yes. Triage activates."),
        ("3.4", "Run triage; accept", "Classified Exempt."),
        ("3.5", "Run review", "Exempt-eligibility check runs (not the eight §46.111 checks) + the deterministic required-docs check."),
        ("3.6", "Disposition any findings; open determination", "Suggested outcome = Approved."),
        ("3.7", "Confirm Approved → generate letter → confirm", "Approval letter renders; issued only after explicit confirm."),
    ])

    case(doc, "TC-04", "Expedited pathway (end-to-end)", "A minimal-risk chart review + interviews flows through the expedited route.", "Set 2 — Expedited", [
        ("4.1", "Upload the 5 documents; submit", "Parse + de-identify complete; PHI in the HIPAA authorization is redacted."),
        ("4.2", "Gates → accept; run triage", "Classified as an Expedited review type."),
        ("4.3", "Run review", "Expedited-eligibility check runs (not the eight §46.111 checks) + required-docs."),
        ("4.4", "Determination", "Outcome recorded; letter drafted and confirmed."),
    ])

    case(doc, "TC-05", "Convened drug trial (end-to-end)", "A greater-than-minimal-risk drug trial walks the full §46.111 criteria.", "Set 3 — Convened", [
        ("5.1", "Upload the 6 documents (incl. IB / drug label); submit", "Parse + de-identify complete."),
        ("5.2", "Gates → accept; run triage", "Classified Convened (drug)."),
        ("5.3", "Run review", "All eight §46.111 checks run, plus required-docs. Each result cites its regulatory section."),
        ("5.4", "Disposition findings; determination", "Outcome recorded; letter drafted + confirmed."),
    ])

    case(doc, "TC-06", "Deficient submission → PI letter → resubmit → approval  (headline)",
         "The bad protocol produces real findings, a Contingent PI letter, and a full revision cycle.",
         "Set 4 — Deficient", [
        ("6.1", "Upload the 4 documents (HIPAA authorization intentionally absent); submit", "Parse + de-identify complete."),
        ("6.2", "Run gates; accept", "is_research / human_subjects / institution_engaged all yes."),
        ("6.3", "Run triage", "Classified CONVENED — greater than minimal risk — even though the application requested 'Expedited'."),
        ("6.4", "Run review", "MAJOR findings expected on: risks minimized 46.111(a)(1); risks vs benefits (a)(2); equitable selection (a)(3); informed consent (a)(4); documentation of consent (a)(5); data monitoring (a)(6); privacy/confidentiality (a)(7); vulnerable populations (b). Required-docs flags the missing HIPAA authorization."),
        ("6.5", "Disposition every finding (accept)", "Review completes; the determination gate opens."),
        ("6.6", "Open determination", "Suggested outcome = CONTINGENT (driven by the kept major findings)."),
        ("6.7", "Add a stipulation per finding with its citation; confirm Contingent", "Outcome recorded; determination stays open for the revision loop."),
        ("6.8", "Generate the PI letter", "Contingent letter renders: numbered stipulations with citations, response due date, analyst rationale. confirmed_at is null → DRAFT."),
        ("6.9", "Confirm & issue the letter", "Letter becomes Issued (confirmed). No path issues an unconfirmed letter."),
        ("6.10", "Record the PI resubmission", "Revision cycle = 1; every stipulation's adequacy resets."),
        ("6.11", "Mark one stipulation inadequate, then attempt final approval", "REFUSED — all stipulations must be adequate before approval."),
        ("6.12", "Mark every stipulation adequate; issue final approval", "Determination transitions Contingent → APPROVED (the one sanctioned transition). Determination stage completes; Post-Approval activates."),
        ("6.13", "Generate + confirm the approval letter", "Approval letter renders and is issued."),
    ])

    case(doc, "TC-07", "De-identification", "PHI never reaches the LLM stages.", "Sets 2, 3, 4", [
        ("7.1", "Inspect the de-identified text for a document containing PHI", "Names, MRNs, DOBs, phone numbers, emails and addresses are redacted."),
        ("7.2", "Confirm review findings quote de-identified text", "Evidence excerpts contain no raw identifiers."),
    ])

    case(doc, "TC-08", "Audit trail", "Every transition and model call is recorded.", "Any set", [
        ("8.1", "Review the audit events for a submission", "parse/de-id start+done, submitted_for_review, stage transitions, gate decisions, triage, review checks, determination.outcome_chosen, letter_drafted, letter_confirmed, revision events."),
        ("8.2", "Review the LLM call log", "Each call records prompt id + version, provider, model, input/output SHA-256 hashes, token counts."),
    ])

    case(doc, "TC-09", "Guard rails (negative tests)", "The system refuses unsafe or out-of-order operations.", "Set 4", [
        ("9.1", "Open the determination before the review is complete", "409 — refused."),
        ("9.2", "Confirm a letter before an outcome is chosen", "409 — refused."),
        ("9.3", "Re-decide an already-decided outcome", "409 — outcomes are immutable (the revision loop is the only sanctioned change)."),
        ("9.4", "Install an ML pack from a URL with no pinned checksum", "409 — URL installs require a pinned SHA-256."),
    ])

    case(doc, "TC-10", "Branding (optional)", "Institution skin can be applied.", None, [
        ("10.1", "Admin → Branding setup → enter an institution URL → Extract", "Colors/typography/logo extracted; WCAG-AA contrast enforced."),
        ("10.2", "Confirm & activate", "The app re-themes with the confirmed kit."),
    ])

    # 5. Exit criteria
    h(doc, "5. Exit criteria", 1)
    bullets(doc, [
        "TC-00 through TC-06 pass — the full pipeline runs on all four sets.",
        "TC-06 (deficient) produces major findings, a confirmed Contingent PI letter, and a completed revision cycle ending in Approved.",
        "TC-09 guard rails all refuse as specified.",
        "No unconfirmed letter is ever issued; no determination is made without analyst confirmation.",
    ])

    h(doc, "6. Notes & known limitations", 1)
    bullets(doc, [
        "Document parsing requires the Docling ML pack (Admin → Components → Install from file), then a relaunch.",
        "Stipulation wording is placeholder pending SME ask E2 (stipulation language conventions).",
        "Post-Approval (Stage 6) is not built; it activates on approval but has no workflow yet.",
        "First launch takes ~15–20 s while the ML stack loads.",
    ])

    doc.save(OUT)
    print("wrote", OUT)


if __name__ == "__main__":
    main()
