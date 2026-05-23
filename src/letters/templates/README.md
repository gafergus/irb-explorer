# Letter Templates

DRAFT — pending SME (Michale Rossano, Melissa Scotti) review.

## Status

These six templates are the v0.2 draft set. None are wired into a
generator yet — `src/letters/generator.py` lands in R6. The drafts are
here so the SMEs have something concrete to review while R3 builds the
jurisdictional gates.

| Template | Source stage | When drafted |
|----------|--------------|--------------|
| [`not_research.md`](not_research.md) | Stage 2 Gate A "No" | After analyst confirms gate decision |
| [`nhsr.md`](nhsr.md) | Stage 2 Gate B "No" | After analyst confirms gate decision |
| [`not_engaged.md`](not_engaged.md) | Stage 2 Gate C "No" | After analyst confirms gate decision |
| [`approved.md`](approved.md) | Stage 5 outcome `approved` | After analyst chooses outcome |
| [`contingent.md`](contingent.md) | Stage 5 outcome `contingent` | After analyst chooses outcome + drafts stipulations |
| [`deferred_disapproved.md`](deferred_disapproved.md) | Stage 5 outcomes `deferred` / `disapproved` | After analyst chooses outcome |

## How to review (SMEs)

Edit the prose directly. Each template uses `{{ TOKEN }}` markers for
slots the generator fills at runtime. Leave those alone; everything
else is yours to revise. Issues to flag while you read:

1. **Tone.** Is this the voice your office uses? Too formal? Too casual?
2. **Citations.** Are the regulatory references sufficient? Do you
   typically cite additional OHRP guidance or institutional policy?
3. **Required fields.** What's missing from the header? IRB number,
   institutional reference, federalwide assurance number, sponsor name?
4. **Sign-off.** Who signs these in your office? Single signatory or
   committee chair + analyst countersign?
5. **Distribution list.** Beyond the PI — sponsor, dean, department
   chair, biosafety, conflict-of-interest office?

Once you sign off, R6 wires the generator and these become the
canonical letter library.

## Token spec

The frontmatter at the top of each template lists `required_tokens` and
`optional_tokens`. The generator (R6) substitutes them at runtime:

| Token | Source | Example |
|-------|--------|---------|
| `{{ submission_id }}` | `submissions.id` | `605e5ee0-…` |
| `{{ pi_name }}` | extracted from protocol (R3+) | `Dr. Marcus Hawthorne` |
| `{{ study_title }}` | extracted from protocol | `BIO 300 Phase 1 Dose Escalation` |
| `{{ determination_date }}` | analyst confirmation timestamp | `April 30, 2026` |
| `{{ analyst_name }}` | session user | `Michale Rossano` |
| `{{ irb_number }}` | institution-assigned | `STU00012345` |
| `{{ rationale }}` | analyst-edited (LLM-smoothed prose, never citations) | one paragraph |
| `{{ citation_text }}` | from `corpus.loader.load_section(...)` | the regulatory section text |
| `{{ citation_label }}` | from corpus | `45 CFR 46.102(l)` |
| `{{ stipulations }}` | analyst stipulation list (Contingent only) | numbered list |
| `{{ pi_email }}`, `{{ pi_address }}` | extracted | for letter mailing block |

Tokens not listed in a template's `required_tokens` are silently
omitted at render time (the generator fails fast if a *required* token
is missing).

## Hard rules (CLAUDE.md, design.md §13)

- **Letters are drafts until the analyst confirms.** No generator path
  ever exports a confirmed letter without an explicit confirmation
  event in `audit_events`.
- **Citations come from `corpus.loader`, never from the LLM.** The
  generator's only LLM call is for prose smoothing of the `rationale`
  paragraph — never for regulatory text.
- **Vocabulary discipline.** Use *exempt / expedited / convened /
  minimal risk / greater than minimal risk*. Never *no risk* or
  *high risk* in any letter.

## Versioning

Each template's frontmatter has a `version` field. Bump it on any
substantive content change so the audit log captures which version
generated which letter. The generator records `template_id` and
`template_version` on every `determination_letters` row.
