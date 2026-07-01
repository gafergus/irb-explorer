# Demo + SME Video Guide (post-R5 — Stages 1–4 built)

Goal: an 8–10 minute screen recording for Michael Rossano and Melissa
Scotti that walks through the system as it stands today. The big change
since the last cut: **Stages 2, 3, and 4 are now live and demoable** —
the recording can walk an actual submission through the three
jurisdictional gates (Stage 2 / R3), the triage classification (Stage 3
/ R4), and the §46.111 review checks (Stage 4 / R5), each with the
human-in-the-loop accept/override gate. Also shown: the section-keyed
corpus, the **adaptive institution branding** wizard, the **auth +
admin + retention + signal** path, and the audit trail.

Script and prep below assume macOS.

---

## 1. One-time prep (do this *before* you hit record)

Run these in a terminal in the repo root, **no narration needed yet:**

```bash
# Clean slate.
rm -f irb_explorer.db
rm -rf data/

# Install + verify everything.
make install
make fixtures
make refresh-corpus      # one-time; pulls 45 CFR 46 via the eCFR MCP
make db-upgrade          # applies migrations 0001 → 0014

# Health checks — all should pass.
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
# → OK — 25 citations across 16 checks all resolve.
PYTHONPATH=src .venv/bin/python -m telemetry.check_catalog validate
# → OK — suggestion catalog resolves.
make verify-mcp
# → OK — pin=2026-05-07, 46.111 …, 17 paragraphs.

# Warm Docling's model cache so the on-camera parse doesn't take 90s.
PYTHONPATH=src .venv/bin/pytest tests/parsing/test_docling_parser.py::test_parses_bio300_protocol -q

# Frontend deps + production-style build sanity (catches typecheck issues).
cd frontend && npm install && npm run typecheck && cd ..

# Optional: install Playwright Chromium if you plan to demo the branding wizard.
.venv/bin/playwright install chromium    # ~150 MB; one-time
```

After this:
- `make dev` starts FastAPI on `http://127.0.0.1:8000`.
- `cd frontend && npm run dev` starts Vite on `http://127.0.0.1:5173`.
- The browser-facing URL is **`:5173`** — Vite proxies `/api/*` to
  FastAPI.
- Uploading `tests/fixtures/protocols/NCT04650555_BIO300.pdf` parses in
  ~20–30s (warm).

### Decide: live LLM verification, or Presidio-only?

For the demo, **default to Presidio-only** so the recording is
reproducible and you don't burn quota. Set this in a `.env` at the repo
root before running `make dev`:

```bash
# .env
PHI_LLM_VERIFICATION_ENABLED=False
BRAND_ADMIN_ENABLED=true        # so the /admin/brand wizard is reachable
```

For a fully-wired demo (real Anthropic calls for de-id verification, the
branding vision call, AND the live Stage 2–4 gate / triage / review LLM
calls), also set `ANTHROPIC_API_KEY=sk-…` in `.env` and leave the LLM
flag at default `True`. **A live key is what makes the Stage 2–4
walkthrough run on camera** — without it the jurisdictional gates,
triage, and review checks have nothing to call. **Watch for the
stale-shell-export trap** — if your shell rc exports `ANTHROPIC_API_KEY`,
that wins over `.env` (pydantic-settings prefers env vars). See §6
troubleshooting.

### Open windows you'll switch between

1. **Browser** at `http://127.0.0.1:5173` — the React app.
2. **Terminal A** running `make dev` (FastAPI logs).
3. **Terminal B** running `cd frontend && npm run dev` (Vite logs).
4. **Terminal C** for SQLite inspection (have this ready):
   ```bash
   sqlite3 irb_explorer.db
   .mode column
   .headers on
   ```

### What to have ready in the editor

- `corpus/cfr_45_46/46_111.md` — show the section-keyed format.
- `corpus/check_to_section.yaml` — show the 16-check mapping.
- `corpus/document_requirements.yaml` — show the review-type-by-
  document-kind matrix.
- `src/llm/prompts/jurisdictional_is_research.py` — show the now-built,
  SME-approved (B1) Gate A prompt. Gates A/B are at v1, Gate C at v2.
- `src/llm/prompts/triage_classifier.py` — show the now-built Stage 3
  triage prompt (C2/C3/C4 policy encoded).
- `src/llm/prompts/check_informed_consent.py` — show one of the 10
  Stage 4 review-check prompts built from the D1 "where to look"
  guidance (8 §46.111 checks + exempt/expedited eligibility).
- `src/letters/templates/not_research.md` — show one of the six
  SME-approved (B2 + E1) letter templates. Note these are drafted at R6.
- `IMG_6081.png` and `docs/workflow_v0_3.png` — the 6-stage workflow
  diagrams.

---

## 2. Record the screen (macOS built-in)

**Cmd+Shift+5** opens the screen-capture toolbar.

- **Record Selected Portion** — best choice. Drag a frame around the
  browser plus one terminal.
- **Record Entire Screen** — fine if the menu bar should be visible.
- **Options ▸ Microphone ▸ MacBook Pro Microphone** — turn this **on**
  so your narration is captured.

Stop: small ⏹ in the menu bar, or **Cmd+Ctrl+Esc**. Output: a `.mov` in
`~/Desktop` (or wherever Options ▸ Save to is set).

**For polish (optional):** [Loom](https://www.loom.com/) gives you a
shareable link with no encoding step. Free tier covers a 10 min clip.

---

## 3. The script (~11 minutes)

The Stage 2–4 walkthrough (§ "End-to-end upload + the live Stage 2–4
walkthrough") is the longest beat and the new heart of the demo — budget
for it. If you need to trim back toward 9 minutes, compress the branding
and admin beats, not the live-stage walk.

### (0:00–0:30) Open

> "This is IRB Explorer, the in-progress system around the canonical
> 6-stage IRB workflow. The big news in this cut: Stages 1 through 4 are
> built — I'll walk an actual submission through the jurisdictional
> gates, triage, and the §46.111 review live. I'll show where the
> human-in-the-loop gates are, and what the SMEs still need to weigh in
> on. Every finding traces back to specific document text and a specific
> regulatory section. Letters are drafts until the analyst confirms —
> the analyst owns every transition."

Show `docs/workflow_v0_3.png` briefly. Mention Stages 1–6 (Intake →
Jurisdictional → Triage → Review → Determination → Post-Approval) and
the v0.3 deltas (Study layer, 7 review types, RNI).

### (0:30–1:30) The corpus and the citation registry

In your editor, open `corpus/cfr_45_46/46_111.md`.

> "The regulatory corpus is committed to the repo as section-keyed
> markdown — § 46.111 here, the criteria for IRB approval. Frontmatter
> pins the version to the eCFR snapshot from April 28, 2026, and
> records the source URL. There's no vector retrieval, no LLM lookup at
> runtime — when the system needs the text of a section it reads the
> file by ID."

Open `corpus/check_to_section.yaml` and `corpus/document_requirements.yaml`.

> "These two files are the actual product knowledge. The first maps
> every enumerated review check to its regulatory section, by hand,
> with the SME. The second is the required-documents matrix — for each
> of the seven review types, which document kinds must be present.
> Both are SME-owned. You'll see the matrix come alive in Stage 3
> (an advisory gap summary) and Stage 4 (the deterministic required-
> docs check)."

Switch to a terminal:

```bash
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
```

> "OK — 25 citations across 16 checks all resolve. The hard constraint
> from the design — *no hallucinated regulatory citations* — is
> enforced here at test time, not in prompt discipline."

### (1:30–2:15) The eCFR MCP refresh path

Briefly:

```bash
make verify-corpus-current
```

> "The corpus is refreshed via an eCFR MCP server — `uvx ecfr-mcp` —
> but only at refresh time, never at runtime. This drift check is
> informational. The system at runtime never calls the MCP, so a
> network outage at the eCFR can't disrupt a review in progress."

### (2:15–3:30) Adaptive institution branding (new since v0.3)

Switch to the browser at **`http://127.0.0.1:5173/admin/brand`**.

> "Before anything else, an institution can skin the system to their
> own brand. Enter a URL, and the system extracts colors, typography,
> and the logo from the institution's website."

Type a URL — `https://www.mit.edu` is a strong demo (distinctive red,
sans-serif chrome). Click **Extract**.

> "Step 2 — the extraction pipeline runs. Playwright headless renders
> the page, a deterministic scraper pulls candidate theme colors and
> Google Fonts links from the DOM, screenshot k-means produces a
> palette, and then Claude vision is given all of those plus the
> rendered screenshot to rank the best primary, secondary, and accent.
> Every step audit-logs. The vision call is the only LLM dependency
> here — if it fails, the wizard falls back to the scraped candidates."

After ~15s, the wizard advances to Step 3.

> "Step 3 — the analyst confirms each token. Notice the contrast
> report at the bottom: every applied token is checked against
> WCAG-AA — text needs 4.5:1, UI elements need 3:1. If any token
> fails, the Continue button is disabled until I substitute it."

(Optional: change the accent to a deliberately failing color like
`#d4a017` to show the AA refusal in action; then click the "use
#xxxxxx" suggestion to accept the auto-darkened substitute.)

Click **Continue to preview**. The whole UI re-themes in real time.

> "Step 4 — live preview. The actual app chrome is rendering with the
> draft kit. I can open any other tab — the Studies dashboard — and
> see it themed. When I click Confirm, the server re-runs the AA
> check defensively, flips the active kit, and re-fetches."

Click **Confirm & activate**.

> "Brand kits are versioned and rollback-able. Each extraction creates
> an immutable `brand_kit_versions` row; the singleton
> `institution_brand` table points to the active one."

### (3:30–4:30) Auth + admin

Click on **Admin** (or visit `/admin`).

> "The admin panel is gated on the admin role. Six tabs: auth, storage,
> LLM, retention, users, and signal. All runtime config — no code
> deploys required to change the OIDC issuer, swap S3 buckets, or move
> from Anthropic direct to AWS Bedrock."

Walk through one of the tabs briefly — the LLM tab is most demonstrative.

> "On the LLM tab — the gateway supports five provider variants:
> anthropic_direct, anthropic_bedrock, anthropic_vertex, openai_direct,
> azure_openai. The institution can keep PHI verification on a
> BAA-approved Bedrock endpoint while letting non-PHI brand extraction
> hit anthropic_direct. The audit log captures the provider on every
> call."

Briefly show the **Retention** tab.

> "Retention sweeper. Retention is anchored on study closure — open-
> study records never purge; the clock starts when the analyst closes
> the study, and the policy retains three years past closure per OHRP
> 45 CFR 46.115(b). The sweeper writes tombstone timestamps on
> `documents` and `llm_calls` rows that age out, removes the blob
> files from STORAGE_DIR, and audit-logs each sweep. Nothing's
> hard-deleted without a trace — there's always a tombstone for the
> auditor."

Briefly show the **Signal** tab (new in v0.5).

> "The signal tab is content-free cross-institutional telemetry. It's a
> consent toggle plus an operator-pull export. The signal stream
> carries catalog IDs, enum codes, integer counts, and hash references
> only — never any protocol content. That invariant is enforced
> structurally in the schema, not by prompt discipline. Off by default;
> nothing leaves the box until an admin both flips consent and runs the
> export."

### (4:30–8:00) End-to-end upload + the live Stage 2–4 walkthrough

Switch to the browser **Dashboard** at **`http://127.0.0.1:5173/`**.

> "This is the dashboard. It lists Studies, polls the backend every
> five seconds, and lets you create a new one."

Click **New Study**. Fill in: title, PI name, optional description.
Submit.

> "Stage 1 begins with a draft Study. Documents are attached as they
> arrive — protocol, consent, HIPAA authorization, recruitment
> material, and so on. Twelve document kinds tracked."

In the Study workspace, click **Add document**. Upload
`tests/fixtures/protocols/NCT04650555_BIO300.pdf`. Pick **Protocol**
as the kind.

> "Each document parses + de-identifies in the background as it's
> added. Docling, IBM's document-AI library, is the primary parser
> with a vision fallback stubbed for low-confidence regions. The
> page polls every two seconds."

After ~30s, parse pill turns green. De-id pill goes through `running`
to `done` (or `needs_human_review` if LLM verification is on and a
fallback fired).

Once the document is settled, click **Submit for Review**.

> "That's the Stage 1 → Stage 2 transition. The submission appears with
> stage `intake` complete and Stage 2, Jurisdictional, now active.
> This is where the recording gets interesting — Stages 2 through 4
> are now wired end-to-end."

#### Stage 2 — Jurisdictional (the three gates)

In the Study workspace, the **JurisdictionalPanel** is now present.
Click **Run jurisdictional gates**.

> "Stage 2 asks three questions, in order: Is this activity research?
> Are there human subjects? Is this institution engaged? Each gate is
> a single LLM call. The regulation text is injected into the prompt
> from the pinned corpus — Gate A on 45 CFR 46.102(l), Gate B on the
> human-subject definition, Gate C on engagement, which also pulls in
> the OHRP engagement guidance. Each gate comes back yes, no, or
> needs_review, and — this is the hard constraint — every answer is
> paired with an evidence excerpt from the documents and a regulatory
> citation. Nothing free-floating."

Walk one gate's result. Point at the evidence excerpt and the citation.

> "The analyst owns the decision. For each gate I can accept the
> proposed answer or override it — and a confirmed 'No' on any gate
> short-circuits the downstream stages. If this isn't research, Stages
> 3, 4, and 6 flip to not-applicable, and the determination outcome is
> pre-set; the jurisdictional letter itself gets drafted at Stage 5/6.
> The gate prompts here are SME-approved — Gates A and B at version 1,
> Gate C at version 2."

Accept all three gates as **yes** (so the demo proceeds to triage).
Confirming the gates activates Stage 3.

#### Stage 3 — Triage (the review-type classification)

The **TriagePanel** is now active. Click **Run triage**.

> "Stage 3 proposes the review pathway. One LLM call, with §46.104,
> §46.110, and the relevant subpart text injected from the corpus,
> proposes one of the seven review types — exempt, expedited, or
> convened variants — plus any Subpart B, C, or D flags for pregnant
> women, prisoners, or children. The analyst accepts or modifies; a
> confirmed triage is immutable."

Point at the document-requirements gap summary.

> "Underneath, the system shows a document-requirements gap summary —
> which required document kinds for the proposed review type aren't
> attached yet. That's advisory; it informs the analyst but doesn't
> block. Confirming triage activates Stage 4."

Accept the proposed review type (pick **convened** if you want to show
the full eight-check review in Stage 4).

#### Stage 4 — Review (the §46.111 checks)

The **ReviewPanel** is now active. Click **Run review**.

> "Stage 4 routes by the review type triage settled on. A convened
> review runs the eight §46.111 criteria — risks minimized, risks
> reasonable to benefits, equitable selection, informed consent,
> documentation of consent, data monitoring, privacy and
> confidentiality, vulnerable-population protections. An exempt or
> expedited submission runs the matching eligibility check instead.
> And every review type runs a deterministic required-docs check — no
> LLM, just the matrix. These check prompts were built from the SMEs'
> approved 'where to look' guidance."

Walk a finding. Point at the paired evidence + citation, and the
severity.

> "Each check produces evidence-paired findings — every finding has an
> excerpt and a citation, same constraint as the gates. The analyst
> dispositions each one: accept, modify, reject, or flag for PI
> clarification. Severity is two tiers, major or minor. And the review
> completes only when every expected check has run and every finding is
> resolved — a partial or failed run does not complete; it surfaces
> which checks are still missing. Completing the review activates Stage
> 5, Determination, which is the next phase of the build."

### (8:00–9:00) Audit trail

Switch to terminal C (the open `sqlite3` session).

```sql
SELECT id, title, pi_name, status FROM studies ORDER BY created_at DESC LIMIT 1;
SELECT id, study_id, status FROM submissions ORDER BY created_at DESC LIMIT 1;
SELECT stage_name, applicability, entered_at, completed_at
  FROM submission_stages
  WHERE submission_id = (SELECT id FROM submissions ORDER BY created_at DESC LIMIT 1)
  ORDER BY id;
```

> "Each submission has six rows in `submission_stages`, one per stage.
> Because we walked Stages 2, 3, and 4, you'll see Intake, Jurisdictional,
> Triage, and Review all `applicable` — Review just activated Stage 5,
> which is still `pending`. And this is live now, not aspirational: a
> confirmed 'No' at Stage 2 actually flips Stages 3, 4, and 6 to
> `not_applicable`, each with a link back to the audit event that
> triggered the short-circuit. Run a second submission and reject the
> first gate if you want to show that path on camera."

```sql
SELECT timestamp, event_type, json_extract(payload, '$.document_id') AS doc
  FROM audit_events
  ORDER BY timestamp;
```

> "Every state transition writes an audit event. Parse start, parse
> done, de-id start, de-id done. Then the Stage 2–4 trail we just
> created: juris.gate_ran and juris.gate_decided for each gate,
> triage.proposed and triage.classified, review.check_ran and
> review.finding_dispositioned per check, stage.applicability_activated
> as each stage turns on. And from earlier — brand.extract_started,
> brand.extract_completed, brand.kit_confirmed, plus signal.* events
> if telemetry is consented. study.closed lands when an analyst closes
> a study. If the IRB office ever asks 'what happened on submission X',
> the answer is one query away."

```sql
SELECT id, prompt_id, prompt_version, provider, model,
       input_hash, output_hash, latency_ms, input_tokens, output_tokens, status
  FROM llm_calls;
```

> "Every LLM call records the prompt id and version, the **provider**
> and model, the SHA-256 hashes of the input and output, and the token
> counts. The full input and output text persists to disk under
> `data/llm/{hash}.txt` — an investigator can reconstruct any call,
> including the vision call for branding, the three jurisdictional
> gates, the triage classification, and every Stage 4 review check.
> Note the Stage 4 checks default to an Opus-class model — the
> `review_provider` / `review_model` settings are separately
> configurable from the de-id path."

(With Presidio-only mode, the de-id verification rows will be absent,
but the table will still carry the branding vision call plus — if a
live `ANTHROPIC_API_KEY` was set — every gate, triage, and review-check
call from the Stage 2–4 walkthrough. If you ran the whole flow with a
live key, this table tells the full story. Call that out.)

### (9:00–10:00) What the SMEs already approved — and what's still open

> "Now the part for the SMEs. A lot of what was in the last cut as an
> open ask is now resolved and built — so this section is mostly a
> thank-you and a short list of what's still in your court."

In the editor, open `src/llm/prompts/jurisdictional_is_research.py` and
`src/llm/prompts/check_informed_consent.py`.

> "These prompts are no longer drafts pending your review — they're
> built on your sign-off. The jurisdictional gates went in under your
> B1 approval, Gates A and B at version 1 and Gate C at version 2. The
> ten Stage 4 review-check prompts were built from your D1 'where to
> look' guidance. The triage classifier encodes your C2 and C3 policy
> answers. The six letter templates are approved under B2 and E1 — they
> get wired into the generator at Stage 5/6. The OHRP guidance scope is
> settled under A2, with three documents ingested into the corpus. The
> severity rubric is your approved two-tier major/minor. The retention
> anchor — three years post study-closure — is your G4 answer."

Open `src/letters/templates/not_research.md` to show one approved
template, then move to the open asks.

> "What's still genuinely open, and where we need you:
>
> 1. **E2 — stipulation conventions.** This one blocks R6. When a
>    determination requires changes before approval, how should the
>    stipulations read — format, ordering, must-vs-should language? We
>    can't finalize the determination letters without it.
> 2. **D4 — the advisory required-docs gap.** New this cut. Stage 3 and
>    Stage 4 surface missing required documents as advisory — they
>    inform but don't block. We need you to confirm that posture, or
>    tell us where a missing document should hard-stop.
> 3. **B3 — override and finding reason codes.** When an analyst
>    overrides a gate or rejects a finding, should we capture a
>    structured reason code? Note we deliberately store no free-text
>    analyst notes on findings — the content-free posture — so this
>    would be a controlled enum you'd own.
> 4. **D3 — FDA citations in the checks.** Should the review checks
>    cite FDA regulations alongside 45 CFR 46 where applicable?
> 5. **D1 Q4 — review-check false positives.** As you watch the Stage 4
>    findings, flag any check that fires where it shouldn't — that's
>    direct prompt-iteration input.
> 6. **G7 — the signal consent clause.** The exact consent language for
>    the cross-institutional telemetry toggle."

### (10:00–11:00) Hard constraints + asks

> "The constraints from the design that matter most:
>
> 1. Every regulatory citation must resolve to real text. The validator
>    you saw earlier guards this. The eCFR MCP is for refresh only.
> 2. No automated determination. Every transition is analyst-confirmed —
>    now demonstrated at three live gates: the jurisdictional gates, the
>    triage classification, and every Stage 4 finding disposition.
> 3. Every LLM call is audit-logged — de-id, jurisdictional, triage,
>    every review check, and vision.
> 4. No finding without paired evidence — every Stage 4 finding carries
>    an excerpt and a citation, schema-enforced.
> 5. Vocabulary discipline — exempt, expedited, convened, minimal risk,
>    greater than minimal risk, RNI. Never 'no risk', 'high risk', or
>    'Adverse Event'.
> 6. Letters are drafts until confirmed. Brand kits are drafts until
>    confirmed.
> 7. The signal stream is content-free — IDs, codes, and counts only.
>
> What we're asking from the SMEs in this packet, in priority order:
>
> 1. **E2 — stipulation conventions.** Blocks R6 / the determination
>    letters.
> 2. **D4 — confirm the advisory required-docs-gap posture** (new this
>    cut).
> 3. **B3 — override / finding reason codes** (controlled enum, no
>    free text).
> 4. **D3 — whether the review checks should cite FDA regulations.**
> 5. **D1 Q4 — flag any Stage 4 review-check false positives** as
>    prompt-iteration input.
> 6. **G7 — the signal consent clause.**
>
> Already resolved and built, for the record: the jurisdictional gates
> (B1), all six letter templates (B2 + E1), the OHRP scope (A2), the
> per-check 'where to look' guidance (D1), the triage policy (C2/C3),
> the severity rubric (A5), and the retention anchor (G4).
>
> The full SME packet is `SME_REVIEW.md` in the repo. Comments and
> edits back via the project channel or by editing the files directly."

### (11:00) Stop recording

⏹ in the menu bar or **Cmd+Ctrl+Esc**.

---

## 4. Polish + send

### Trim if you went long

Open the `.mov` in **QuickTime Player** → *Edit* → *Trim* (`Cmd+T`).
Drag the yellow handles, click *Trim*.

### Compress before sending

**Option A — Loom** (preferred): re-record there or upload the
QuickTime; share via private link, no manual encoding.

**Option B — `ffmpeg`** (`brew install ffmpeg` if you haven't):

```bash
ffmpeg -i ~/Desktop/demo.mov -vcodec libx264 -crf 28 -preset slow \
       -acodec aac -b:a 128k ~/Desktop/demo-compressed.mp4
```

An ~11-minute 1080p screen recording typically goes from ~850 MB → ~75 MB.

### What to send the SMEs

Three things in one email/Slack:

1. **The video** (Loom link, compressed `.mp4` attachment, or Google
   Drive link).
2. **`SME_REVIEW.md`** — paste inline or link to the repo file. Most of
   the prior asks are resolved; draw their eyes to the **still-open**
   ones: E2 (stipulation conventions), D4 (advisory required-docs gap),
   B3 (override / finding reason codes), D3 (FDA citations), D1 Q4
   (review-check false positives), and G7 (signal consent clause).
3. **The asks** — keep it terse. Lead with E2 and D4. The §8 list above
   is the canonical short form.

Suggested subject line:
*"IRB Explorer — Stages 1–4 now live; open asks E2/D4/B3 for SME review"*

---

## 5. Demo gotchas — the things that bite you on tape

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `/api/brand/active` returns 500 with `no such table: institution_brand` | Dev DB out of date | `make db-upgrade` |
| `/admin/brand` redirects to sign-in / 404 | `BRAND_ADMIN_ENABLED` not set | `BRAND_ADMIN_ENABLED=true make dev` |
| Wizard hangs at Step 2 (extracting) | Playwright Chromium not installed | `.venv/bin/playwright install chromium` |
| Vision call returns a generic kit | Possibly hit `brand.extract_vision_failed` fallback — check `audit_events` | Confirm `ANTHROPIC_API_KEY` is set; check the `llm_calls` row |
| Frontend looks broken after kit change | Stale cached BrandResponse | Hard-reload (Cmd+Shift+R) |
| `make install` fails on `presidio-analyzer` | spaCy model missing | `.venv/bin/python -m spacy download en_core_web_sm` |
| `make refresh-corpus` fails / hangs | `uvx ecfr-mcp` not installed | `.venv/bin/pip install ecfr-mcp` |
| Browser at `:5173` shows blank page | Vite not running | `cd frontend && npm run dev` |
| Browser at `:8000` shows 404 | You're on the FastAPI port, not Vite | Use `:5173` |
| Upload returns 500 | Dev DB not migrated | `make db-upgrade` (now applies 0001 → 0014) |
| `500 no such table: jurisdictional_checks` / `triage_classifications` / `review_checks` | Dev DB predates R3/R4/R5 migrations | `make db-upgrade` |
| Stage 2/3/4 "Run …" button does nothing / gate panel stays empty | No live `ANTHROPIC_API_KEY` — the gates, triage, and review checks are real LLM calls | Set `ANTHROPIC_API_KEY` in `.env` (and clear any stale shell export — see below) |
| Stage 4 review won't complete | A check failed or a finding is still undispositioned — a partial run does not complete | Check the panel's `checks_missing`; disposition all findings |
| Anthropic 401 / `invalid x-api-key` despite a valid key in `.env` | **Stale shell export shadows `.env`** | `unset ANTHROPIC_API_KEY`, OR comment out the export in `~/.bashrc`/`~/.zshrc` and start a fresh shell. Pydantic-settings prefers env vars over the `.env` file by design. |
| `make test` fails on `test_parses_bio300_protocol` | Fixture missing or model cache cold | `make fixtures` then re-run |
| Frontend `npm run typecheck` fails after backend Pydantic change | Stale `types.gen.ts` | `cd frontend && npm run gen:api` (requires `make dev` on `:8000`) |

---

## 6. Re-record checklist

If you re-record after SME feedback, run the prep block in §1 again —
especially `rm -f irb_explorer.db && rm -rf data/` plus `make
db-upgrade` — so the on-screen submission timestamps and IDs are
fresh, the brand kit starts unconfigured, and any stale
`needs_human_review` state from a prior LLM-stub run is cleared.
