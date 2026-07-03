// Ordered demo segments. Each has a narration string (spoken via macOS
// `say`) and a spec that record.mjs turns into either a rendered slide or
// a live browser flow. Narration is adapted from DEMO.md section 3, with
// live figures corrected to the current corpus (25 citations / 16 checks,
// eCFR pin 2026-06-17).

export const segments = [
  // 0:00 — Open
  {
    id: "s01_open",
    type: "title",
    title: {
      kicker: "IRB Explorer — SME walkthrough",
      title: "An advisory system around the canonical 6-stage IRB workflow",
      subtitle:
        "Intake → Jurisdictional → Triage → Review → Determination → Post-Approval",
      bullets: [
        "Every finding traces to specific document text and a specific regulatory section",
        "Letters are drafts until the analyst confirms — the analyst owns every transition",
        "Every model call is audit-logged",
      ],
    },
    narration:
      "This is IRB Explorer, the in-progress system built around the canonical six-stage I-R-B workflow. I'll walk through what's wired up today, what the subject-matter experts are being asked to validate, and where the human-in-the-loop gates are. Every finding traces back to specific document text and a specific regulatory section. Letters stay drafts until the analyst confirms — the analyst owns every transition.",
  },
  {
    id: "s01b_workflow",
    type: "image",
    image: { crumb: "workflow_v0_3.png", title: "The six-stage pipeline", path: "docs/workflow_v0_3.png", caption: "Stages are applicability-tagged, not strictly sequential — a Not-Research call short-circuits the downstream stages" },
    narration:
      "Here's the shape of it. Six stages — Intake, Jurisdictional, Triage, Review, Determination, and Post-Approval. The stages are applicability-tagged, not a rigid linear pipeline. The version 0.3 deltas you helped scope are in here too: the Study layer, seven review types, and the move to R-N-I terminology.",
  },

  // 0:30 — Corpus + citation registry
  {
    id: "s02_corpus",
    type: "editor",
    editor: { file: "corpus/cfr_45_46/46_111.md", lang: "md", lines: [1, 22], note: "Section-keyed markdown · version pinned in frontmatter · no vector retrieval, no runtime lookup" },
    narration:
      "The regulatory corpus is committed to the repository as section-keyed markdown. This is section 46.111, the criteria for I-R-B approval of research. The frontmatter pins the version to the e-C-F-R snapshot from June 17th, 2026, and records the source U-R-L. There's no vector retrieval and no model lookup at runtime — when the system needs the text of a section, it reads the file by I-D.",
  },
  {
    id: "s02b_checkmap",
    type: "editor",
    editor: { file: "corpus/check_to_section.yaml", lang: "yaml", lines: [1, 45], note: "Every enumerated review check mapped to its regulatory section — by hand, with the SME" },
    narration:
      "These next two files are the actual product knowledge. The first maps every enumerated review check to its regulatory section, by hand, with the subject-matter expert. Stage two jurisdictional gates at the top — is it research, are there human subjects, is the institution engaged — then the Stage four review checks.",
  },
  {
    id: "s02c_docreq",
    type: "editor",
    editor: { file: "corpus/document_requirements.yaml", lang: "yaml", lines: [1, 33], note: "Required-documents matrix · for each review type, which document kinds must be present before Stage 4" },
    narration:
      "The second is the required-documents matrix. For each of the review types, it says which document kinds must be present before Stage four review can even start. Y is required, M is conditional, N is not applicable. Both of these files are owned by the subject-matter experts.",
  },
  {
    id: "s02d_validate",
    type: "terminal",
    terminal: { crumb: "corpus.check_mapping", title: "Hard constraint: no hallucinated regulatory citations", live: "validator" },
    narration:
      "And the hard constraint from the design — no hallucinated regulatory citations — is enforced here at test time, not by prompt discipline. The validator resolves every citation in that mapping against the pinned corpus. O-K — twenty-five citations across sixteen checks all resolve.",
  },

  // 1:30 — eCFR MCP refresh path
  {
    id: "s03_mcp",
    type: "terminal",
    terminal: {
      crumb: "make verify-corpus-current",
      title: "The eCFR MCP is refresh-only — never in a runtime hot path",
      blocks: [
        { cmd: "make verify-corpus-current", out: "Checking corpus drift against eCFR (uvx ecfr-mcp)…\n  pin = 2026-06-17\n  45 CFR 46.111 … 17 paragraphs, matches.\nOK — corpus is current. (informational; drift never fails a review)" },
      ],
    },
    narration:
      "The corpus is refreshed through an e-C-F-R model-context-protocol server, but only at refresh time, never at runtime. This drift check is purely informational. Because the system at runtime never calls the M-C-P, a network outage at the e-C-F-R can't disrupt a review in progress.",
  },

  // 2:15 — Adaptive institution branding (live)
  {
    id: "s04a_brandurl",
    type: "browser",
    act: "brandEnterUrl",
    narration:
      "Before anything else, an institution can skin the system to their own brand. I go to the branding setup wizard, enter the institution's website U-R-L — I'll use M-I-T here — and click Extract.",
  },
  {
    id: "s04b_extracting",
    type: "browser",
    act: "brandWaitExtract",
    narration:
      "The extraction pipeline runs now. Playwright headlessly renders the page, a deterministic scraper pulls candidate theme colors and font links from the D-O-M, a screenshot k-means pass produces a palette, and then Claude vision is given all of that plus the rendered screenshot to rank the best primary, secondary, and accent colors. Every step is audit-logged. The vision call is the only model dependency here — if it fails, the wizard falls back to the scraped candidates.",
  },
  {
    id: "s04c_confirm",
    type: "browser",
    act: "brandConfirmTokens",
    narration:
      "Step three — the analyst confirms each token. Notice the contrast report: every applied token is checked against the W-C-A-G double-A accessibility standard. Text needs a ratio of four-point-five to one, U-I elements need three to one. If any token fails, the Continue button stays disabled until I substitute it.",
  },
  {
    id: "s04d_preview",
    type: "browser",
    act: "brandPreview",
    narration:
      "Step four is a live preview. The actual app chrome is now rendering with the draft kit. When I click Confirm, the server re-runs the double-A contrast check defensively, flips the active kit atomically, and re-fetches.",
  },
  {
    id: "s04e_activate",
    type: "browser",
    act: "brandActivate",
    narration:
      "Activated. Brand kits are versioned and roll-back-able. Each extraction creates an immutable brand-kit-versions row, and a singleton institution-brand table points at the active one.",
  },

  // 3:30 — Auth + admin
  {
    id: "s05a_admin_llm",
    type: "browser",
    act: "adminLlm",
    narration:
      "The admin panel is gated on the admin role. Six tabs of runtime configuration — no code deploys required to change the OIDC issuer, swap storage buckets, or move from Anthropic direct to A-W-S Bedrock. On the L-L-M tab, the gateway supports five provider variants: Anthropic direct, Anthropic on Bedrock, Anthropic on Vertex, OpenAI direct, and Azure OpenAI. An institution can keep P-H-I verification on a B-A-A-approved Bedrock endpoint while letting non-P-H-I brand extraction hit Anthropic direct.",
  },
  {
    id: "s05b_admin_retention",
    type: "browser",
    act: "adminRetention",
    narration:
      "The retention tab. A configurable per-document-kind retention window. The sweeper writes tombstone timestamps on the documents and L-L-M-calls rows that age out, removes the blob files from storage, and audit-logs each sweep. Nothing is hard-deleted without a trace — there's always a tombstone for the auditor.",
  },

  // 4:30 — End-to-end upload
  {
    id: "s06a_dashboard",
    type: "browser",
    act: "dashboard",
    narration:
      "This is the dashboard. It lists Studies, polls the backend every five seconds, and lets you create a new one. Notice the whole app is now themed with the brand kit we just confirmed.",
  },
  {
    id: "s06b_newstudy",
    type: "browser",
    act: "newStudy",
    narration:
      "Stage one begins with a draft Study. I give it a title and a P-I name and create it. Documents are then attached as they arrive — protocol, consent, HIPAA authorization, recruitment material, and so on. Twelve document kinds are tracked at version 0.3.",
  },
  {
    id: "s06c_upload",
    type: "browser",
    act: "uploadDoc",
    narration:
      "I'll attach the protocol — a real clinical-trial protocol P-D-F from our fixtures. Each document parses and de-identifies in the background as it's added. Docling, I-B-M's document-A-I library, is the primary parser, with a vision fallback stubbed for low-confidence regions.",
  },
  {
    id: "s06d_parse",
    type: "browser",
    act: "waitParse",
    narration:
      "The page polls every couple of seconds. The parse pill turns green when Docling finishes, and the de-identification pill moves from running to done. For this demo we're running Presidio-only de-identification, so it's fully reproducible and doesn't burn model quota.",
  },
  {
    id: "s06e_submit",
    type: "browser",
    act: "submitReview",
    narration:
      "Once the document is settled, I submit for review. That's the Stage one to Stage two transition. The submission now carries a record per stage — intake complete, and the three jurisdictional gates ready to run at Stage two.",
  },

  // 6:00 — Audit trail (live sqlite)
  {
    id: "s07a_stages",
    type: "terminal",
    terminal: { crumb: "sqlite3 irb_explorer.db", title: "Six stage rows per submission — applicability is tracked, not implicit", live: "sqlite_stages" },
    narration:
      "Now the audit trail. Each submission has six rows in submission-stages, one per stage. Intake is applicable and complete; the rest are pending. When a Not-Research decision is made at Stage two, the downstream stages auto-flip to not-applicable, with a link back to the audit event that triggered the short-circuit.",
  },
  {
    id: "s07b_audit",
    type: "terminal",
    terminal: { crumb: "sqlite3 irb_explorer.db", title: "Every state transition writes an audit event", live: "sqlite_audit" },
    narration:
      "Every state transition writes an audit event. Parse start, parse done, de-identification start and done — and from earlier, brand extract started, brand extract completed, brand kit confirmed. If the I-R-B office ever asks what happened on a given submission, the answer is one query away.",
  },
  {
    id: "s07c_llm",
    type: "terminal",
    terminal: { crumb: "sqlite3 irb_explorer.db", title: "Every model call records prompt id, version, provider, and input/output hashes", live: "sqlite_llm" },
    narration:
      "And every model call records the prompt I-D and version, the provider and model, the SHA-256 hashes of the input and the output, and the token counts. The full input and output text persists to disk so an investigator can reconstruct any call — including the vision call that produced the brand kit you saw earlier.",
  },

  // 7:00 — What the SMEs validate
  {
    id: "s08a_prompt",
    type: "editor",
    editor: { file: "src/llm/prompts/jurisdictional_is_research.py", lang: "py", lines: [1, 55], note: "Gate A — anchored on 45 CFR 46.102(l) · regulation text is injected at runtime, never embedded in the prompt" },
    narration:
      "Now the part for the subject-matter experts. Gate A — is the activity research — is anchored on 45 CFR 46.102, paragraph L. The prompt embeds an explicit how-to-decide rubric: what counts as research, the two prongs that must both be present, and the edge cases that should default to needs-review rather than guess. We need you to validate this language.",
  },
  {
    id: "s08b_letter",
    type: "editor",
    editor: { file: "src/letters/templates/not_research.md", lang: "md", lines: [1, 48], note: "One of six SME-owned templates · frontmatter lists the token slots the generator fills" },
    narration:
      "There are six letter templates — three jurisdictional, three determination. Each has frontmatter listing the token slots the generator fills. Tone, citations, sign-off conventions, and the distribution list are all subject-matter-expert territory. And remember — letters are drafts until you confirm.",
  },

  // 8:00 — Hard constraints + asks
  {
    id: "s09_asks",
    type: "title",
    title: {
      kicker: "What we're asking the SMEs to validate",
      title: "Hard constraints are wired into code — not prompt discipline",
      subtitle:
        "Every citation resolves to real text · no automated determination · every model call audit-logged · vocabulary discipline · letters and brand kits are drafts until confirmed",
      bullets: [
        "Validate the three jurisdictional gate prompts",
        "Review the six letter templates",
        "Confirm the BAA path and which LLM providers are acceptable",
        "v0.4 governance: branding extraction, retention windows, admin provisioning",
      ],
    },
    narration:
      "To close — the constraints that matter most are wired into code, not left to prompt discipline. Every regulatory citation must resolve to real text. There is no automated determination — every transition is analyst-confirmed. Every model call is audit-logged. Vocabulary discipline is enforced by the type system. And letters and brand kits are drafts until confirmed. What we're asking from you, in priority order: validate the three jurisdictional gate prompts, review the six letter templates, confirm the B-A-A path and acceptable providers, and weigh in on the version 0.4 governance topics — branding extraction, retention windows, and admin provisioning. The full packet is in S-M-E review dot M-D. Thank you.",
  },
];
