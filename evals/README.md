# Evals

SME-reviewable test cases that exercise IRB Explorer behavior end-to-end.
Unlike unit tests under `tests/`, eval cases are YAML the SME can read
and amend without touching Python.

## Running

CI gate (same cases run as parametrized pytest):

    .venv/bin/pytest tests/evals/ -v

Human-readable report for SME review:

    PYTHONPATH=src .venv/bin/python -m evals.document_requirements.run
    PYTHONPATH=src .venv/bin/python -m evals.letters.run

## Current eval suites

- **document_requirements** — exercises the v0.3 requirements matrix
  (`corpus/document_requirements.yaml`) against the eventual Stage 4
  required-documents check shape. Cases live in
  `evals/document_requirements/cases.yaml`.

- **letters** — renders each determination outcome through the real
  generator (`src/letters/generator.py`) and compares byte-for-byte
  against `evals/letters/golden/*.md`. **No LLM in the path**: letters
  are Jinja renders over deterministic tokens plus analyst-authored
  prose, so this is pure golden-file testing.

  The golden files are the SME-reviewable artifact — read
  `evals/letters/golden/`, not `cases.yaml`. Each file is what a PI
  would actually receive.

      # after editing an SME-owned template, regenerate and read the diff
      PYTHONPATH=src .venv/bin/python -m evals.letters.run --update-golden
      PYTHONPATH=src .venv/bin/python -m evals.letters.run --show deferred

  Determinism comes from two things: `as_of` in `cases.yaml` pins every
  date token (`build_tokens(..., now=)`), and record ids are derived
  with `uuid5` from the case id so `submission_id` / `irb_number` are
  stable. A golden diff you did not expect is the point of the suite.

  Rendered letters are also linted against the controlled vocabulary
  (`src/style/`). Known violations inherited from SME-owned templates
  are recorded per case in `expected_lint_errors`; anything else fails.

## Adding a case

Append a new entry to the relevant `cases.yaml`. Each case is:

- `id` — short slug
- `description` — plain-English narrative the SME validates
- inputs (varies by suite)
- expected outputs

The pytest wrapper auto-parametrizes; no Python changes needed.

## Roadmap

Remaining suites. All three are **blocked on SME ask C1** — one real
de-identified submission per review type to serve as ground truth:

- `evals/jurisdictional/` — Gate A/B/C question wording + edge cases
- `evals/triage/` — 7-type classifier behavior
- `evals/findings/` — § 46.111 check outputs vs. SME ground truth

And, independent of C1:

- `evals/head_to_head/` — IRB Explorer vs. raw Claude vs. raw ChatGPT on
  the same protocol, scored on hallucinated-citation rate, finding
  precision/recall, register conformance, and auditability. Replay-based
  so CI costs nothing; `--mode=record` for the real comparison.
