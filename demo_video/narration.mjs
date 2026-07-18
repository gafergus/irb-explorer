// Per-step narration for the IRB Explorer demo, voiced by OpenAI nova.
// Keys match driver.mjs step names; `intro` and `outro` are title-card steps.
// tts.mjs turns each into out/audio/<key>.wav; the driver holds each step at
// least as long as its clip; assemble.mjs lays the clip at the step's start.

export const NARRATION = {
  intro:
    "IRB Explorer. Automated I-R-B review, confirmed by a human at every step. " +
    "This is the working desktop application, walking one real submission through " +
    "all six review stages — from intake to a final determination — plus the " +
    "administrator console and the audit trail.",

  setup_gate:
    "On first launch, the analyst creates a local administrator account — nothing " +
    "is pre-filled, and no default account ships in the app. Then they connect a " +
    "language model with an Anthropic key, or run fully offline. Every document is " +
    "de-identified before it ever leaves this Mac.",

  dashboard:
    "This is the workspace. Studies live here, each carrying its submissions through " +
    "the six stages. Let's take a new submission through end to end.",

  new_study:
    "We open a study for a group-therapy protocol. This one is deliberately " +
    "deficient — built to fail several regulatory checks — so we can watch the " +
    "system find real problems.",

  upload_docs:
    "We attach the submission package: the application, the protocol, the consent " +
    "form, and a recruitment announcement. One required document, the HIPAA " +
    "authorization, is missing on purpose.",

  parse_deid:
    "Each document is parsed locally, then de-identified. Names, medical record " +
    "numbers, dates, and contact details are detected and redacted before any " +
    "language-model call. This is the privacy boundary, enforced in code.",

  submit_review:
    "With the package de-identified, we submit for review. The submission now " +
    "carries a record for each of the six stages, every one tracked explicitly.",

  jurisdictional:
    "Stage two asks the threshold questions: is this research, does it involve human " +
    "subjects, and is the institution engaged? The model proposes an answer for each " +
    "gate, grounded in the pinned regulatory text — and the analyst confirms every one.",

  triage:
    "Stage three classifies the review pathway. The application asked for expedited " +
    "review, but the protocol describes greater-than-minimal-risk procedures on a " +
    "vulnerable population. The system routes it to convened review, and the analyst " +
    "confirms.",

  review:
    "Stage four runs the convened review checks against 45 C-F-R 46.111. Each check " +
    "reads the de-identified text and returns a finding paired with a regulatory " +
    "citation and a supporting excerpt — no finding without evidence. It surfaces " +
    "eight major findings, from missing consent elements to inadequate protections " +
    "for a vulnerable population.",

  disposition_findings:
    "The analyst dispositions each finding — accept, modify, or reject. The system " +
    "only proposes; a human decides what stands.",

  determination:
    "Stage five assembles a determination. Because major findings remain, the " +
    "suggested outcome is Contingent — approvable once the investigator resolves each " +
    "stipulation. The stipulations are drawn from the confirmed findings.",

  pi_letter:
    "The system drafts a letter to the principal investigator, with every citation " +
    "resolved against the local corpus. It is only a draft — it carries no issued " +
    "status until the analyst reviews it and clicks confirm. No letter is ever sent " +
    "without that human confirmation.",

  revision_loop:
    "The investigator resubmits. The analyst marks each stipulation adequate, and only " +
    "then can the submission move from Contingent to Approved — the single sanctioned " +
    "transition, gated on every stipulation being satisfied.",

  approval_letter:
    "The final approval letter is drafted and confirmed the same way — draft first, " +
    "then a human issues it.",

  admin_tour:
    "The administrator console governs the workspace: local users, the language-model " +
    "provider, data-retention windows with automatic purging, the content-free " +
    "cross-institution signal export, and downloadable machine-learning components " +
    "that install on demand, outside the signed app.",

  branding:
    "The app can skin itself to the institution. The branding wizard reads a public " +
    "web page, extracts a color palette and logo, and enforces accessibility contrast " +
    "automatically — and, like everything else, the kit is a draft until the analyst " +
    "confirms it.",

  docs:
    "The usage documentation ships inside the app — the demo guide, the reviewer " +
    "packet, and the design reference — readable without leaving the workspace.",

  outro:
    "That's IRB Explorer: a complete six-stage review, grounded in pinned regulation, " +
    "with a human analyst confirming every determination — and a full audit trail " +
    "behind it. Thank you.",
};
