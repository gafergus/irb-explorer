# Evals

SME-reviewable test cases that exercise IRB Explorer behavior end-to-end.
Unlike unit tests under `tests/`, eval cases are YAML the SME can read
and amend without touching Python.

## Running

CI gate (same cases run as parametrized pytest):

    .venv/bin/pytest tests/evals/ -v

Human-readable report for SME review:

    .venv/bin/python -m evals.document_requirements.run

## Current eval suites

- **document_requirements** — exercises the v0.3 requirements matrix
  (`corpus/document_requirements.yaml`) against the eventual Stage 4
  required-documents check shape. Cases live in
  `evals/document_requirements/cases.yaml`.

## Adding a case

Append a new entry to the relevant `cases.yaml`. Each case is:

- `id` — short slug
- `description` — plain-English narrative the SME validates
- inputs (varies by suite)
- expected outputs

The pytest wrapper auto-parametrizes; no Python changes needed.

## Roadmap

As R3–R7 land, additional eval suites:

- `evals/jurisdictional/` — Gate A/B/C question wording + edge cases (R3)
- `evals/triage/` — 7-type classifier behavior (R4)
- `evals/findings/` — § 46.111 check outputs vs. SME ground truth (R5)
- `evals/letters/` — letter template rendering vs. golden files (R6)
