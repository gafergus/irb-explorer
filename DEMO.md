# Demo + SME Video Guide (v0.2)

Goal: a 6–8 minute screen recording you can send Michale Rossano and
Melissa Scotti that walks through the v0.2 rebuild — the 6-stage
pipeline foundation (R1+R2 shipped), the section-keyed corpus, the new
gate prompts and letter drafts they're being asked to validate, and the
audit trail.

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
make db-upgrade

# Health checks — both should pass.
PYTHONPATH=src .venv/bin/python -m corpus.check_mapping validate
# → OK — 22 citations across 13 checks all resolve.
make verify-mcp
# → OK — pin=2026-04-28, 46.111 …, 17 paragraphs.

# Warm Docling's model cache so the on-camera parse doesn't take 90s.
PYTHONPATH=src .venv/bin/pytest tests/parsing/test_docling_parser.py::test_parses_bio300_protocol -q

# Frontend deps.
cd frontend && npm install && cd ..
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
```

This makes Stage 1 de-id deterministic (Presidio + custom recognizers
only). Span counts still display, status still progresses, and you can
narrate "in production this is on under a BAA — and even when the LLM
errors out, we fall back to Presidio output and flag for human review."

For a fully-wired demo (real Anthropic calls), set
`ANTHROPIC_API_KEY=sk-…` in `.env` and leave the flag at default
`True`. **Watch for the stale-shell-export trap** — if your shell rc
exports `ANTHROPIC_API_KEY`, that wins over `.env` (pydantic-settings
prefers env vars). See §5 troubleshooting.

### Open four windows you'll switch between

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
- `corpus/check_to_section.yaml` — show the 13-check mapping (16 with R3
  gates added).
- `src/llm/prompts/jurisdictional_is_research.py` — show the v1-draft
  Gate A prompt the SMEs will validate.
- `src/letters/templates/not_research.md` — show one of the v1-draft
  letter templates.
- `IMG_6081.png` — the 6-stage workflow diagram.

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
shareable link with no encoding step. Free tier covers a 6–8 min clip.

---

## 3. The script (~7 minutes)

### (0:00–0:30) Open

> "This is IRB Explorer, version 0.2 — the in-progress rebuild around
> the canonical 6-stage IRB workflow. I'll walk through what's wired up
> today, what the SMEs are being asked to validate, and where the
> human-in-the-loop gates are. Every finding traces back to specific
> document text and a specific regulatory section. Letters are drafts
> until the analyst confirms — the analyst owns every transition."

Show `IMG_6081.png` briefly. Mention Stages 1–6 (Intake → Jurisdictional
→ Triage → Review → Determination → Post-Approval).

### (0:30–1:30) The corpus and the citation registry

In your editor, open `corpus/cfr_45_46/46_111.md`.

> "The regulatory corpus is committed to the repo as section-keyed
> markdown — § 46.111 here, the criteria for IRB approval. Frontmatter
> pins the version to the eCFR snapshot from April 28, 2026, and
> records the source URL. There's no vector retrieval, no LLM lookup at
> runtime — when the system needs the text of a section it reads the
> file by ID."

Open `corpus/check_to_section.yaml`.

> "This file is the actual product knowledge. Each enumerated review
> check maps to one or more regulatory sections, by hand, with the SME.
> Right now we have 13 v0.1 checks plus 3 new jurisdictional gates,
> covering § 46.111 approval criteria, exempt and expedited
> eligibility, Subpart B/C/D applicability, and the new is-research /
> human-subjects / institution-engaged gates."

Switch to terminal C (or any terminal):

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
> informational. If the eCFR snapshot has moved past our pin, the team
> runs `make refresh-corpus`, reviews the diff, and commits the
> updated corpus. The system at runtime never calls the MCP, so a
> network outage at the eCFR can't disrupt a review in progress."

### (2:15–4:00) End-to-end upload demo

Switch to the browser at **`http://127.0.0.1:5173`**.

> "This is the dashboard. It lists submissions, polls the backend every
> five seconds, and lets you upload a new one. Let me upload the BIO 300
> protocol — a real Phase 1 dose-escalation protocol from
> ClinicalTrials.gov."

Click *Choose File*, select
`tests/fixtures/protocols/NCT04650555_BIO300.pdf`. Submit.

The submission appears in the list with stage `intake`. Click into it.

> "The submission detail page shows the 6-stage stepper. Stage 1 —
> Intake — is the active stage; the other five are pending. Each stage
> carries an applicability state — pending, applicable, not-applicable,
> or skipped — so when a jurisdictional gate short-circuits the
> workflow, the audit trail distinguishes 'we evaluated and it doesn't
> apply' from 'we didn't get to it.'"

Point at the IntakePanel as parse + de-id progress.

> "Parsing happens in a background task — Docling, IBM's document-AI
> library — primary path with a vision fallback stubbed for low-confidence
> regions. The page polls every two seconds while parse and de-id are in
> flight."

After ~30s, parse pill turns green. De-id pill goes through `running`
to `done` (or `needs_human_review` if LLM verification is on and a
fallback fired).

> "Parse done. De-id ran two stages — Microsoft Presidio with custom
> MRN and study-site recognizers, then an LLM verification pass under a
> BAA. The Presidio pass found N spans on this protocol. If the LLM
> step ever errors out — bad API key, rate limit, network — the system
> falls back to Presidio output and flags `needs_human_review`. The
> document is still de-identified; nothing is lost."

When de-id finishes, point at the stage stepper:

> "Notice the intake stage now shows green-checked, and the current
> stage advanced to *jurisdictional*. The next phase of the build —
> phase R3 — wires up the three jurisdictional gates that run there."

### (4:00–5:00) Audit trail

Switch to terminal C (the open `sqlite3` session).

```sql
SELECT id, status, current_stage_etc FROM submissions ORDER BY created_at DESC LIMIT 1;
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
> done, de-id start, de-id done. If the IRB office ever asks 'what
> happened on submission X', the answer is one query away."

```sql
SELECT id, prompt_id, prompt_version, model, input_hash, output_hash,
       latency_ms, input_tokens, output_tokens, status
  FROM llm_calls;
```

> "And every LLM call records the prompt id and version, the model, the
> SHA-256 hashes of the input and output, and the token counts. The
> full input and output text persists to disk under
> `data/llm/{hash}.txt` — an investigator can reconstruct any call."

(With Presidio-only mode this table is empty; call that out:
*"With LLM verification toggled off, this table is empty for this
submission. When we flip it on, every call lands here."*)

### (5:00–6:15) What the SMEs are validating

> "Now the part for the SMEs. The repository has v1-draft prompts and
> letter templates that we need you to review before we wire them into
> a runtime."

In the editor, open `src/llm/prompts/jurisdictional_is_research.py`.

> "Gate A — Is the activity research? — anchored on 45 CFR 46.102(l).
> The prompt embeds an explicit how-to-decide rubric: what counts as
> research, the well-recognized non-research categories like quality
> improvement and surveillance, and the edge cases that should default
> to *needs_review* rather than guess. We need the SMEs to validate
> the language."

Open `src/letters/templates/not_research.md`.

> "Three jurisdictional letter templates and three determination
> letter templates — Approved, Contingent with stipulations, and
> Deferred/Disapproved. Each has frontmatter listing the token slots
> the generator fills at runtime. Tone, citations, sign-off
> conventions, distribution list — all SME territory."

Switch back to the browser briefly, on the SubmissionPage.

> "Once the SMEs sign off, R3 wires Gate A through C, the short-circuit
> rules light up the stage stepper, and the analyst can confirm or
> override each gate before any letter is exported. R6 then wires the
> determination letter generator the same way."

### (6:15–7:00) Hard constraints + asks

> "The constraints from the design that matter most:
>
> 1. Every regulatory citation must resolve to real text. The validator
>    you saw earlier guards this — delete any section file and CI fails
>    loudly. The eCFR MCP is for refresh only; it's never in the
>    runtime hot path.
> 2. No automated determination. Every transition is analyst-confirmed
>    — gate decisions, classification, finding dispositions, outcome,
>    letter issuance.
> 3. Every LLM call is audit-logged.
> 4. Vocabulary discipline — exempt, expedited, convened, minimal risk,
>    greater than minimal risk. Never 'no risk' or 'high risk',
>    anywhere. CI rejects banned phrases in any letter template.
>
> What we're asking from the SMEs in this v0.2 packet, in priority order:
>
> 1. Validate the three jurisdictional gate prompts in
>    `src/llm/prompts/jurisdictional_*.py` — these block R3.
> 2. Review the six letter templates in `src/letters/templates/` —
>    three jurisdictional, three determination outcomes. Tone,
>    citations, sign-off blocks.
> 3. Decide which OHRP guidance enters scope for Gate C — specifically
>    the engagement guidance.
> 4. Confirm the BAA path for LLM-backed PHI verification.
> 5. Severity rubric — when is a finding *major* vs *minor* vs
>    *informational*? — blocks R5.
> 6. Post-approval event taxonomy — Continuing Review vs Amendment vs
>    Adverse Event in your office's vocabulary — blocks R7.
>
> The full SME packet is `SME_REVIEW.md` v0.2 in the repo. Comments and
> edits back via the project channel or by editing the files directly."

### (7:00) Stop recording

⏹ in the menu bar or **Cmd+Ctrl+Esc**.

---

## 4. Polish + send

### Trim if you went long

Open the `.mov` in **QuickTime Player** → *Edit* → *Trim* (`Cmd+T`).
Drag the yellow handles, click *Trim*. Save (overwrites by default;
*Save As* keeps both).

### Compress before sending

QuickTime files are large. Two options:

**Option A — Loom** (preferred). Re-record there or upload the
QuickTime; share via private link, no manual encoding.

**Option B — `ffmpeg`** (`brew install ffmpeg` if you haven't):

```bash
ffmpeg -i ~/Desktop/demo.mov -vcodec libx264 -crf 28 -preset slow \
       -acodec aac -b:a 128k ~/Desktop/demo-compressed.mp4
```

A 7-minute 1080p screen recording typically goes from ~600 MB → ~50 MB.

### What to send the SMEs

Three things in one email/Slack:

1. **The video** (Loom link, compressed `.mp4` attachment, or Google
   Drive link).
2. **`SME_REVIEW.md` v0.2** — paste inline or link to the repo file.
   Specifically draw their eyes to §2.4 (jurisdictional gates), §2.5
   (determination outcomes), §2.6 (post-approval triggers), and §9
   (what changed in v0.2).
3. **The asks** — keep it terse. Lift directly from `SME_REVIEW.md` §5:
   1. Validate the 16 review checks and their citations (esp. §2.4
      jurisdictional gates).
   2. Decide which OHRP guidance enters scope (specifically blocks
      Gate C).
   3. Confirm whether the LLM-verification de-id path is acceptable to
      the privacy office.
   4. Flag any vocabulary terms to enforce or ban.
   5. Letter templates — six drafts in `src/letters/templates/`.
   6. Severity rubric.
   7. Post-approval event taxonomy.

Suggested subject line:
*"IRB Explorer v0.2 — gate prompts + letter drafts for review (~7 min walkthrough)"*

---

## 5. Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| `make install` fails on `presidio-analyzer` | spaCy model missing | `.venv/bin/python -m spacy download en_core_web_sm` |
| `make refresh-corpus` fails / hangs | `uvx ecfr-mcp` not installed | `.venv/bin/pip install ecfr-mcp`, or check `pip list \| grep ecfr` |
| Browser at `:5173` shows blank page | Vite not running or wrong URL | `cd frontend && npm run dev` — must be running in addition to `make dev` |
| Browser at `:8000` shows 404 (no React UI) | You're on the FastAPI port, not Vite | Use `:5173` for the UI; `:8000` is the JSON API only |
| Upload returns 500 | DB not migrated | `make db-upgrade` |
| Status stuck at `parsing` for >2 min on first upload | Docling downloading models | wait — only happens once per machine; subsequent parses are ~20s |
| `llm_calls` table empty after upload | LLM verification disabled | check `.env` — `PHI_LLM_VERIFICATION_ENABLED=False` is the demo default; set `True` for real calls |
| Anthropic 401 / `invalid x-api-key` despite a valid key in `.env` | **Stale shell export shadows `.env`** | `unset ANTHROPIC_API_KEY` in your terminal, OR comment out the export line in `~/.bashrc`/`~/.zshrc` and start a fresh shell. Pydantic-settings prefers env vars over the `.env` file by design. |
| De-id status shows `needs_human_review` | LLM verifier failed (auth, rate limit, malformed JSON ×2) | Expected fallback. Presidio output is preserved; analyst clicks through and confirms. Inspect `documents.deid_error` for the message. |
| `make test` fails on `test_parses_bio300_protocol` | Fixture missing or model cache cold | `make fixtures` then re-run; first run is slow |
| Frontend `npm run typecheck` fails after a backend Pydantic change | Stale `types.gen.ts` | `cd frontend && npm run gen:api` (requires `make dev` running on `:8000`) |

---

## 6. Re-record checklist

If you decide to re-record after SME feedback, run the prep block in §1
again — especially `rm -f irb_explorer.db && rm -rf data/` — so the
on-screen submission timestamps and IDs are fresh, and any stale
`needs_human_review` state from a prior LLM-stub run is cleared.
