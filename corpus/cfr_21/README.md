# 21 CFR — FDA regulation (pinned)

FDA regulation came into scope on **2026-08-15**, in the SMEs' final answer
packet (MR edits 08.15.26), **ask 2.3**. The answer, verbatim:

> Yes, but these checks need to be done in tandem with the HHS regulations.
> They will apply any time an FDA regulated product is under study. The tool
> should be able to distinguish between drug-specific regulations (21 CFR 312)
> and device-specific regulations (21 CFR 812). It should know that the HHS
> approval criteria are mirrored at 21 CFR 56, and that 21 CFR 50 include the
> FDA's informed consent requirements.

That sentence is the whole scope. Four parts, no more:

| Part | Title | Why it is here |
| --- | --- | --- |
| 50 | Protection of Human Subjects | FDA's informed consent requirements (§ 50.20, § 50.25, § 50.27) |
| 56 | Institutional Review Boards | The HHS approval criteria, mirrored at § 56.111 |
| 312 | Investigational New Drug Application | The drug-specific framework |
| 812 | Investigational Device Exemptions | The device-specific framework |

## In tandem, never instead

FDA citations **supplement** 45 CFR 46; they never replace it. In
`corpus/check_to_section.yaml` they live under a separate `fda_citations:`
key, attached per framework (`drug` / `device`), and
`src/corpus/check_mapping.py::CheckMapping.citations_for` appends them to the
45 CFR 46 list rather than swapping it. A submission whose review type is
`_other` never sees this directory at all.

## Conventions (same as `cfr_45_46/`)

- One markdown file per section, filename derived from the section number
  (`56.111` → `56_111.md`)
- Frontmatter: `section_id`, `section_number`, `citation`, `subpart`,
  `subpart_title`, `version` (`ecfr-<pin-date>`), `source_url`, `retrieved`
- `_meta.yaml` carries the pin date and the part list
- Refresh with `make refresh-fda-corpus` — **never hand-edit**. Like
  `cfr_45_46/`, this is committed regulatory text and the SME owns content
  review.

## Part index files

`50.md`, `56.md`, `312.md` and `812.md` are **not regulation text**. They are
generated tables of contents, so that a citation to a part as a whole
(`21_CFR_312` — the form the SME's answer uses) resolves through
`src/corpus/loader.py`. Each says so in its own body. Anything a check asserts
must cite a specific section, every one of which is pinned in full here.

Concatenating a 60-section part into one file would also flood any prompt it
was injected into; the index is what keeps a part-level citation cheap.
