# OHRP Guidance Documents

This directory holds OHRP guidance documents that supplement 45 CFR 46.
**Empty as of corpus version 0.1.0** — see [design.md §10 Q6](../../design.md):
the SME picks which guidance documents are in scope before any are added.

When guidance lands here, follow the same conventions as `cfr_45_46/`:

- One markdown file per guidance document, file name keyed to the document slug
- Frontmatter: `section_id`, `citation`, `version`, `source_url`, `retrieved`
- Content under `## ` headings, body in markdown
- Bump `corpus/VERSION` after SME review
- Add citations to `corpus/check_to_section.yaml` where the guidance maps onto an existing review check

The loader at [src/corpus/loader.py](../../src/corpus/loader.py) already walks
this directory; no code change is required when guidance is added.
