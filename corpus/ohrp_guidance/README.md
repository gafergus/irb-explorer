# OHRP Guidance Documents

This directory holds OHRP guidance documents that supplement 45 CFR 46.
The SMEs approved the initial three-document set in answer packet **A2
(2026-06-10)**; the gate citations that reference them were signed off in
**A1**. A fourth document was approved on **2026-08-15** (final answer
packet, ask 1.1) but is **not yet pinned** — see below. Do not add documents
here without SME sign-off.

## Approved but not yet pinned

**`ohrp_limited_irb_review_faq.md`** (`OHRP_GUIDANCE_limited_irb_review_faq`)
— the SME named this URL directly in ask 1.1: *"OHRP has an excellent FAQ
that should be referenced"*, as the authority for **when** limited IRB review
is triggered. It is registered in `scripts/fetch_ohrp_guidance.py` and will
land on the next successful `make refresh-ohrp-guidance`; hhs.gov currently
returns 403 to non-browser clients from some networks, and no operator run has
succeeded since the ask was answered.

Nothing regulatory is missing in the meantime. The `limited_irb_review` check
works from the pinned CFR text — § 46.104 names every triggering category and
§ 46.111(a)(7)/(a)(8) state every determination. The FAQ adds OHRP's worked
examples. Add `OHRP_GUIDANCE_limited_irb_review_faq` to that check's
`citations` in `corpus/check_to_section.yaml` (and to `CITATION_IDS` in
`src/llm/prompts/check_limited_irb_review.py`) once the file exists.

## Documents

| File | section_id | Source |
| --- | --- | --- |
| `ohrp_engagement_of_institutions.md` | `OHRP_GUIDANCE_engagement` | [Engagement of Institutions in Human Subjects Research (2008)](https://www.hhs.gov/ohrp/regulations-and-policy/guidance/guidance-on-engagement-of-institutions/index.html) — the October 16, 2008 guidance anchoring the Stage 2 `institution_engaged` gate. |
| `ohrp_informed_consent_faq.md` | `OHRP_GUIDANCE_informed_consent_faq` | [Informed Consent FAQs](https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/informed-consent/index.html) — 35 OHRP FAQ entries on informed consent. |
| `ohrp_vulnerable_populations_faq.md` | `OHRP_GUIDANCE_vulnerable_populations_faq` | [Frequently Asked Questions (index)](https://www.hhs.gov/ohrp/regulations-and-policy/guidance/faq/index.html) — the SME-referenced URL for the vulnerable-populations FAQs was the FAQ index page; OHRP publishes the per-population FAQ sets (Children, Prisoner Research, …) as sub-pages linked from it. The index page is captured as referenced. |
| _(pending)_ `ohrp_limited_irb_review_faq.md` | `OHRP_GUIDANCE_limited_irb_review_faq` | [Draft Guidance: FAQs — Limited IRB Review and Related Exemptions](https://www.hhs.gov/ohrp/regulations-and-policy/requests-for-comments/draft-guidance-frequently-asked-questions-limited-institutional-review-board-review-related-exemptions/index.html) — approved in ask 1.1 (2026-08-15); not yet fetched. See "Approved but not yet pinned" above. |

## Conventions (same as `cfr_45_46/`)

- One markdown file per guidance document, file name keyed to the document slug
- Frontmatter: `section_id`, `citation`, `version` (`ohrp-<retrieved-date>`),
  `source_url`, `retrieved`
- Content under `## ` headings, body in markdown
- Bump `corpus/VERSION` after SME review of any content change
- Citations live in `corpus/check_to_section.yaml` where the guidance maps
  onto a check (e.g. `institution_engaged` → `OHRP_GUIDANCE_engagement`)

`OHRP_GUIDANCE_*` IDs resolve through [src/corpus/loader.py](../../src/corpus/loader.py)
by frontmatter `section_id` (guidance filenames are slugs, not derivable from
the ID the way `45_CFR_*` filenames are).

## Refreshing

The committed files are the **pinned corpus**. To re-pin when OHRP revises a
page, run the operator script (not run in CI):

```bash
PYTHONPATH=src .venv/bin/python scripts/fetch_ohrp_guidance.py
```

It refetches the three pages, regenerates the markdown (idempotent — files are
only rewritten when content changes), and re-runs the citation validator.
Content changes need SME review before committing, plus a `corpus/VERSION`
bump in the same commit.
