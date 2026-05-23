# Application Fixtures

Binaries are gitignored. `make fixtures` re-downloads them from the URLs below
and verifies SHA-256 against `CHECKSUMS.txt`. See [design.md §9.2](../../../design.md).

These are *reference structures*, not the actual schema. The institutional
partner's form is the real schema; until it's in hand, these SJSU samples are
the substitute (design.md §10 Q1, blocks Phase 4).

## Files

| File | Role |
|------|------|
| `irb-mentor-sample-application.pdf` | Fictional but fully populated IRB application from SJSU's IRB Mentor smart-form export. Use as the "all required fields filled" baseline for the completeness check. |
| `irb-mentor-blank-application.pdf` | Same form, unpopulated. Use as the "all required fields empty" test. |

## Source URLs

- `irb-mentor-sample-application.pdf` — https://www.sjsu.edu/research/docs/irb-mentor-sample-application.pdf
- `irb-mentor-blank-application.pdf` — https://www.sjsu.edu/research/docs/irb-mentor-blank-application.pdf
