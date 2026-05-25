# Demo + SME Video Guide (post-v0.3.x bundle)

Goal: an 8–10 minute screen recording for Michael Rossano and Melissa
Scotti that walks through the system as it stands today — the 6-stage
pipeline foundation (R1+R2 shipped), the section-keyed corpus, the new
gate prompts and letter drafts they're being asked to validate, the
**adaptive institution branding** wizard (post-v0.3 feature), the
**auth + admin + retention** path (the early-shipped pieces of R8),
and the audit trail.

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
make db-upgrade          # applies migrations 0001 → 0011

# Health checks — both should pass.
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
# → OK — 22 citations across 13 checks all resolve.
make verify-mcp
# → OK — pin=2026-04-28, 46.111 …, 17 paragraphs.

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

For a fully-wired demo (real Anthropic calls for both de-id verification
AND the branding vision call), also set `ANTHROPIC_API_KEY=sk-…` in
`.env` and leave the LLM flag at default `True`. **Watch for the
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
- `corpus/document_requirements.yaml` — show the 7×12 review-type-by-
  document-kind matrix (v0.3).
- `src/llm/prompts/jurisdictional_is_research.py` — show the v1-draft
  Gate A prompt the SMEs will validate.
- `src/letters/templates/not_research.md` — show one of the v1-draft
  letter templates.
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

## 3. The script (~9 minutes)

### (0:00–0:30) Open

> "This is IRB Explorer, the in-progress system around the canonical
> 6-stage IRB workflow. I'll walk through what's wired up today, what
> the SMEs are being asked to validate, and where the human-in-the-loop
> gates are. Every finding traces back to specific document text and a
> specific regulatory section. Letters are drafts until the analyst
> confirms — the analyst owns every transition."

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
> of the seven v0.3 review types, which document kinds must be present
> before Stage 4 review can start. Both are SME-owned."

Switch to a terminal:

```bash
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
```

> "OK — 22 citations across 13 checks all resolve. The hard constraint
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

> "The admin panel is gated on the admin role. Five tabs: auth, storage,
> LLM, retention, users. All runtime config — no code deploys
> required to change the OIDC issuer, swap S3 buckets, or move from
> Anthropic direct to AWS Bedrock."

Walk through one of the tabs briefly — the LLM tab is most demonstrative.

> "On the LLM tab — the gateway supports five provider variants:
> anthropic_direct, anthropic_bedrock, anthropic_vertex, openai_direct,
> azure_openai. The institution can keep PHI verification on a
> BAA-approved Bedrock endpoint while letting non-PHI brand extraction
> hit anthropic_direct. The audit log captures the provider on every
> call."

Briefly show the **Retention** tab.

> "Retention sweeper. Configurable per-document-kind retention window.
> The sweeper writes tombstone timestamps on `documents` and
> `llm_calls` rows that age out, removes the blob files from
> STORAGE_DIR, and audit-logs each sweep. Nothing's hard-deleted
> without a trace — there's always a tombstone for the auditor."

### (4:30–6:00) End-to-end upload demo

Switch to the browser **Dashboard** at **`http://127.0.0.1:5173/`**.

> "This is the dashboard. It lists Studies, polls the backend every
> five seconds, and lets you create a new one."

Click **New Study**. Fill in: title, PI name, optional description.
Submit.

> "Stage 1 begins with a draft Study. Documents are attached as they
> arrive — protocol, consent, HIPAA authorization, recruitment
> material, and so on. Twelve document kinds tracked at v0.3."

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

> "That's the Stage 1 → Stage 2 transition. The submission appears
> with stage `intake` complete. The next phase of the build — R3 —
> wires the three jurisdictional gates to run here."

### (6:00–7:00) Audit trail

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
> Intake is `applicable` and complete; the rest are `pending`. When R3
> ships, a 'Not Research' decision at Stage 2 will auto-flip Stages
> 2B/2C/3/4/6 to `not_applicable` with a link back to the audit event
> that triggered the short-circuit."

```sql
SELECT timestamp, event_type, json_extract(payload, '$.document_id') AS doc
  FROM audit_events
  ORDER BY timestamp;
```

> "Every state transition writes an audit event. Parse start, parse
> done, de-id start, de-id done. And from earlier — brand.extract_started,
> brand.extract_completed, brand.kit_confirmed. If the IRB office ever
> asks 'what happened on submission X', the answer is one query away."

```sql
SELECT id, prompt_id, prompt_version, provider, model,
       input_hash, output_hash, latency_ms, input_tokens, output_tokens, status
  FROM llm_calls;
```

> "Every LLM call records the prompt id and version, the **provider**
> and model, the SHA-256 hashes of the input and output, and the token
> counts. The full input and output text persists to disk under
> `data/llm/{hash}.txt` — an investigator can reconstruct any call,
> including the vision call for branding."

(With Presidio-only mode this table will be empty for the de-id path
but will still have the branding vision call. Call that out.)

### (7:00–8:00) What the SMEs are validating

> "Now the part for the SMEs. The repository has v1-draft prompts and
> letter templates that we need you to review — and a set of new
> v0.4 governance topics that came along with the recent build."

In the editor, open `src/llm/prompts/jurisdictional_is_research.py`.

> "Gate A — Is the activity research? — anchored on 45 CFR 46.102(l).
> The prompt embeds an explicit how-to-decide rubric: what counts as
> research, the well-recognized non-research categories like quality
> improvement and surveillance, and the edge cases that should default
> to *needs_review* rather than guess. We need the SMEs to validate
> the language."

Open `src/letters/templates/not_research.md`.

> "Six letter templates — three jurisdictional, three determination.
> Each has frontmatter listing the token slots the generator fills.
> Tone, citations, sign-off conventions, distribution list — all SME
> territory."

> "Beyond the prompts and letters, the v0.4 governance topics from
> `SME_REVIEW.md` are: (1) branding extraction policy — is the public-
> website-vision pattern acceptable; (2) auth provisioning — who
> assigns admin role and on what basis; (3) retention windows — per
> document kind, with sign-off from the privacy office; (4) provider
> acceptance — which of the five LLM providers are BAA-eligible; (5)
> encrypted settings key custody."

### (8:00–9:00) Hard constraints + asks

> "The constraints from the design that matter most:
>
> 1. Every regulatory citation must resolve to real text. The validator
>    you saw earlier guards this. The eCFR MCP is for refresh only.
> 2. No automated determination. Every transition is analyst-confirmed.
> 3. Every LLM call is audit-logged — de-id, jurisdictional, vision.
> 4. Vocabulary discipline — exempt, expedited, convened, minimal risk,
>    greater than minimal risk, RNI. Never 'no risk', 'high risk', or
>    'Adverse Event'.
> 5. Letters are drafts until confirmed. Brand kits are drafts until
>    confirmed.
>
> What we're asking from the SMEs in this packet, in priority order:
>
> 1. Validate the three jurisdictional gate prompts in
>    `src/llm/prompts/jurisdictional_*.py` — these block R3.
> 2. Review the six letter templates in `src/letters/templates/`.
> 3. Decide which OHRP guidance enters scope for Gate C.
> 4. Validate `corpus/document_requirements.yaml` — the 7×12 matrix.
> 5. Confirm the BAA path and which LLM providers are acceptable.
> 6. Severity rubric.
> 7. **v0.4: branding extraction policy.**
> 8. **v0.4: retention windows per document kind.**
> 9. **v0.4: auth + admin-role provisioning model.**
>
> The full SME packet is `SME_REVIEW.md` in the repo. Comments and
> edits back via the project channel or by editing the files directly."

### (9:00) Stop recording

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

A 9-minute 1080p screen recording typically goes from ~700 MB → ~60 MB.

### What to send the SMEs

Three things in one email/Slack:

1. **The video** (Loom link, compressed `.mp4` attachment, or Google
   Drive link).
2. **`SME_REVIEW.md`** — paste inline or link to the repo file. Draw
   their eyes to §2.4 (jurisdictional gates), §2.5 (determination
   outcomes), §2.6 (post-approval triggers), §2.8 (review-type matrix),
   and the **v0.4 §11 — operational governance topics**
   (branding, auth, retention, multi-provider, encrypted settings).
3. **The asks** — keep it terse. Lift from `SME_REVIEW.md` §5 + §11.

Suggested subject line:
*"IRB Explorer — gate prompts + letter drafts + v0.4 governance topics for SME review"*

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
| Upload returns 500 | Dev DB not migrated | `make db-upgrade` |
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
