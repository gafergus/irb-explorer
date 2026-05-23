# Protocol Fixtures

Binaries are gitignored. `make fixtures` re-downloads them from the URLs below
and verifies SHA-256 against `CHECKSUMS.txt`. See [design.md §9.1](../../../design.md).

## Files

### Sponsor-authored (ClinicalTrials.gov)

| File | NCT | Role |
|------|-----|------|
| `NCT04650555_BIO300.pdf` | NCT04650555 | Clean Phase 1 dose escalation in healthy volunteers. NIH/FDA Phase 1 template format, numbered Schedule of Activities, modest amendment surface. **Parser baseline — must work perfectly.** |
| `NCT04965181_iQuitMindfully.pdf` | NCT04965181 | Multi-arm behavioral RCT (~485 participants), COVID-era amendments, biospecimen sub-component, virtual-vs-in-person procedural changes. **Stress-tests consistency checks** because behavioral language drifts between sections. |
| `NCT02561156_TAK653.pdf` | NCT02561156 | Long protocol with full amendment history table, redacted CCI sections (parser must handle redaction artifacts), complex Schedule of Assessments spanning multiple study parts (SRD/MRD), embedded toxicology tables. **Parser stress test.** |

### Institution-authored (Phase 2+)

The HRP-503 templates from UC Davis are not yet committed. Add them to
`scripts/fetch_fixtures.py` once Phase 2 needs institution-authored protocol
structure coverage.

## Source URLs

- `NCT04650555_BIO300.pdf` — https://cdn.clinicaltrials.gov/large-docs/55/NCT04650555/Prot_SAP_000.pdf
- `NCT04965181_iQuitMindfully.pdf` — https://cdn.clinicaltrials.gov/large-docs/81/NCT04965181/Prot_SAP_000.pdf
- `NCT02561156_TAK653.pdf` — https://cdn.clinicaltrials.gov/large-docs/56/NCT02561156/Prot_000.pdf
