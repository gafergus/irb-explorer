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

- **head_to_head** — the same synthetic submission through IRB Explorer,
  raw Claude, and raw ChatGPT, scored against SME ground truth. This is
  the answer to "why not just paste it into ChatGPT?", expressed as
  measurements rather than assertions.

      # replay recorded calls: free, offline, what CI runs
      PYTHONPATH=src .venv/bin/python -m evals.head_to_head.run

      # the real comparison (needs API keys)
      PYTHONPATH=src .venv/bin/python -m evals.head_to_head.run \
          --mode=record --max-cost-usd=5 --report=evals/head_to_head/report.md

  **No comparison has been recorded yet**, and nothing here fabricates
  what a competitor model said — see `head_to_head/RECORDED.md`. The CI
  gate skips with that reason; the *scoring* is fully tested on every
  push against hand-built runs, so a metrics bug fails immediately.

  Eight metrics. Two design decisions worth knowing:

  - **Precision and recall are never collapsed into F1.** A system that
    fires on every criterion scores well on recall and badly on
    precision, and that gap is the whole argument. One number hides it.
  - **Auditability is five checkable 0/1 properties, not a judgement**:
    evidence is a verbatim substring of the submission; citations
    resolve against the pinned corpus; an `llm_calls` row exists; a
    linked audit event exists; the run is reproducible. The baselines
    score 1 on the middle two *because this harness forces them through
    the same audit-logged gateway* — denying them that and then counting
    it against them would be dishonest. The separation is in the first
    two, and a more capable model does not acquire a pinned corpus.

  Ground truth lives in `head_to_head/cases.yaml` and is the SME-reviewable
  artifact. `forbidden_findings` is the false-positive set; promoted
  `false_positive` calibration candidates (Wave 4) export straight into it.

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
