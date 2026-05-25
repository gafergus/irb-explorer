# Application Fixtures

Binaries are gitignored. `make fixtures` re-downloads them from the URLs below
and verifies SHA-256 against `CHECKSUMS.txt`. See [design.md §9.2](../../../design.md).

The **partner form** (`Example of an IRB application - OMH.pdf`) is the
canonical schema for Phase R3+ field extraction. It is an export from the
**OneAegis** enterprise IRB platform used by the NYSPI/NKI/OMH IRB
ecosystem (Columbia / New York State Office of Mental Health). This drop
resolves [design.md §10 Q1 + Q2](../../../design.md) and SME_REVIEW.md §8
deps #1 and #2 (partner IRB application form + eIRB export format).

The SJSU and SIU forms are kept as **comparators** — smaller
research-university shapes that exercise the same extractor against a
different vocabulary and section layout.

## Files

| File | Role |
|------|------|
| `Example of an IRB application - OMH.pdf` | **Partner form (canonical).** Fully populated NYSPI IRB Protocol Form, exported from OneAegis. 42 pages, 93 sections. Drives Phase R3+ field extraction. |
| `irb-application1.pdf` | **Comparator: SIU Carbondale.** Academic-style A/B/C/D form, 13 pages, 38 sections. Used to verify the extractor isn't OneAegis-shape-locked. |
| `irb-mentor-sample-application.pdf` | **Comparator: SJSU IRB Mentor (filled).** Fictional but fully populated. Use as the "all required fields filled" baseline for the completeness check. |
| `irb-mentor-blank-application.pdf` | **Comparator: SJSU IRB Mentor (blank).** Same form, unpopulated. Use as the "all required fields empty" test. |

## Source URLs

- `Example of an IRB application - OMH.pdf` — provided by SME (Michael Rossano, NYSPI/NKI/OMH IRB) on 2026-05-25.
- `irb-application1.pdf` — provided by SME on 2026-05-25. Southern Illinois University Carbondale, public template.
- `irb-mentor-sample-application.pdf` — https://www.sjsu.edu/research/docs/irb-mentor-sample-application.pdf
- `irb-mentor-blank-application.pdf` — https://www.sjsu.edu/research/docs/irb-mentor-blank-application.pdf

## Re-downloadability note

The two SME-provided PDFs are not on a public URL. `make fixtures` will
fail their checksum step if the local copies are missing. Re-request from
the SME or restore from backup; do not check the binaries into git.
