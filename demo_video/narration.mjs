// Per-step narration for the IRB Explorer demo, voiced by OpenAI nova.
// Keys match driver.mjs step names; `intro`/`outro` are title-card steps.
// tts.mjs turns each into out/audio/<key>.wav; the driver holds each step at
// least as long as its clip (and a shared minimum) while slowly scrolling the
// screen so content below the fold is revealed; assemble.mjs lays the clip at
// the step's start.

export const NARRATION = {
  intro:
    "IRB Explorer. Automated I-R-B review, confirmed by a human at every step. " +
    "In this walkthrough, the desktop application takes one real research " +
    "submission through all six review stages — from intake to a final " +
    "determination — and then tours the administrator console, downloadable " +
    "components, and institution branding. Everything you'll see runs locally, " +
    "on this Mac.",

  setup_gate:
    "On first launch, the analyst creates a local administrator account. Nothing " +
    "is pre-filled, and no default account ships inside the app — this account " +
    "owns the workspace. Then they connect a language model by pasting an " +
    "Anthropic key, or choose to run fully offline with de-identification only. " +
    "The key is stored on this Mac, and every document is de-identified before " +
    "it is ever sent anywhere.",

  dashboard:
    "This is the workspace. Studies live here, each carrying its submissions " +
    "through the six stages. Notice the application is already skinned to the " +
    "institution's colors — we'll see how that's set up later. Let's take a new " +
    "submission through, end to end.",

  new_study:
    "We open a study for a group-therapy protocol. This one is deliberately " +
    "deficient — it's built to fail several regulatory checks — so we can watch " +
    "the system find real, specific problems rather than rubber-stamp an " +
    "approval. We give it a title and the principal investigator's name.",

  upload_docs:
    "We attach the submission package: the complete application, the protocol, " +
    "the consent form, and a recruitment announcement. One required document — " +
    "the HIPAA authorization — is missing on purpose, and the system will catch " +
    "that too.",

  parse_deid:
    "Each document is parsed locally and then de-identified. Names, medical " +
    "record numbers, dates, phone numbers, and addresses are detected and " +
    "redacted before any language-model call. You can see each document move to " +
    "parse-done and de-id-done. This privacy boundary is enforced in code, not " +
    "by policy.",

  submit_review:
    "With the package de-identified, we submit it for review. The submission now " +
    "carries a record for each of the six stages — intake, jurisdictional, " +
    "triage, review, determination, and post-approval — and each is tracked " +
    "explicitly as applicable or not.",

  jurisdictional:
    "Stage two asks the threshold questions. Is this research? Does it involve " +
    "human subjects? Is the institution engaged? For each gate, the model " +
    "proposes an answer, grounded in the pinned regulatory text, and shows its " +
    "reasoning, its confidence, and the exact citation it relied on. But the " +
    "analyst confirms every one — nothing advances on its own.",

  triage:
    "Stage three classifies the review pathway. The application asked for " +
    "expedited review — but the protocol describes greater-than-minimal-risk " +
    "procedures on a vulnerable population. The system correctly routes it to " +
    "full convened review, and the analyst confirms the classification.",

  review:
    "Stage four is the heart of the review. The system runs the convened review " +
    "checks against 45 C-F-R 46.111, one criterion at a time — risks minimized, " +
    "risks reasonable in relation to benefits, equitable selection, informed " +
    "consent, documentation of consent, data monitoring, privacy, and " +
    "protections for vulnerable populations. Each check reads the de-identified " +
    "text on its own. Give it a moment to work through all eight.",

  review_findings:
    "Here are the results. Each finding is paired with a regulatory citation and " +
    "a supporting excerpt pulled straight from the submission — there is no " +
    "finding without evidence. On this deficient protocol it surfaces eight " +
    "major findings: consent elements missing, no documentation of consent, " +
    "risks not minimized, no data-monitoring plan, no privacy plan, and " +
    "inadequate protection for a vulnerable population.",

  disposition_findings:
    "The system only proposes. The analyst dispositions each finding — accept, " +
    "modify, or reject — and here the analyst accepts each one. A human decides " +
    "what stands before anything moves forward.",

  determination:
    "Stage five assembles the determination. Because major findings remain, the " +
    "suggested outcome is Contingent — approvable once the investigator resolves " +
    "each stipulation. The stipulations are drawn directly from the confirmed " +
    "findings, each with its own citation, and the analyst records the outcome.",

  pi_letter:
    "The system then drafts a letter to the principal investigator, with every " +
    "regulatory citation resolved against the local corpus. Critically, this is " +
    "only a draft. It carries no issued status until the analyst reviews it and " +
    "clicks confirm — there is no code path anywhere that sends a letter without " +
    "that human confirmation.",

  revision_loop:
    "The investigator resubmits with the fixes. The analyst marks each " +
    "stipulation adequate, one by one, and only when all of them are satisfied " +
    "does the button to issue final approval unlock. This move from Contingent " +
    "to Approved is the single sanctioned automatic transition in the whole " +
    "system, and it is gated on every stipulation being met.",

  approval_letter:
    "The final approval letter is drafted and confirmed the same way — draft " +
    "first, then a human issues it. The submission is now fully approved, with " +
    "every decision along the way on the record.",

  admin_users:
    "Now the administrator console. The Users tab manages who has access. In the " +
    "desktop build there is a single local administrator, but the same screen " +
    "governs multiple analysts when the app is deployed for a team, with roles " +
    "controlling who can reach the admin settings.",

  admin_llm:
    "The L-L-M Provider tab chooses the language model behind the review. It " +
    "supports Anthropic directly, plus Bedrock, Vertex, OpenAI, and Azure, and " +
    "lets you set a specific model for the review stage. Every one of these " +
    "calls goes through a single audited gateway.",

  admin_retention:
    "The Retention tab sets how long original documents and language-model " +
    "transcripts are kept before they're automatically purged. A scheduled " +
    "sweeper tombstones the data on that cadence, and an administrator can also " +
    "run a sweep on demand — the record of what was purged is itself kept in the " +
    "audit log.",

  admin_signal:
    "The Signal tab governs the content-free, cross-institution signal export. " +
    "It carries only catalog identifiers, enum codes, and counts — never any " +
    "protocol content — and it is doubly gated: export must be enabled, and a " +
    "data-rights consent must be recorded, before any bundle can leave.",

  admin_components:
    "This is the Components tab, and it's how the app stays small. The heavy " +
    "machine-learning parts are optional downloads. The Docling document parser " +
    "is installed here, and the large de-identification model is available to " +
    "add. An administrator can install a component from a verified download or " +
    "from a local file, and remove it just as easily — so each institution tunes " +
    "the app to the hardware it runs on.",

  admin_environment:
    "The Environment tab holds the runtime configuration — the Anthropic key, " +
    "the offline toggle, and feature flags like the branding wizard. The key is " +
    "stored encrypted on this Mac and can be rotated or cleared here at any time.",

  branding:
    "Finally, branding. The app skins itself to the institution — the colors " +
    "you've seen throughout the demo come from a brand kit. The wizard reads a " +
    "public web page, extracts the institution's palette and logo, enforces " +
    "accessibility contrast automatically, and — like every letter and every " +
    "determination — the kit stays a draft until the analyst confirms it. Past " +
    "kits are kept, so a brand can always be rolled back.",

  docs:
    "The usage documentation ships inside the app itself — the demo guide, the " +
    "reviewer packet, and the design reference — all readable without leaving " +
    "the workspace.",

  outro:
    "That's IRB Explorer: a complete six-stage review, grounded in pinned " +
    "regulation, with a human analyst confirming every determination — and a " +
    "full audit trail behind it. Thank you for watching.",
};
