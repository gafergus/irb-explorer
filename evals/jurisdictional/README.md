# evals/jurisdictional — BLOCKED on SME ask C1

This suite is scaffolded and empty on purpose.

It needs **ground truth**: real, de-identified submissions with an SME's
recorded answer for what the correct result is. That is SME ask **C1** (one
validation case per review type), and it is the actual critical path for three
of the four remaining eval suites.

Without it there are two options and both are worse than an empty directory:

1. **Invent cases.** Then the suite measures whether the system agrees with
   engineering's guess about IRB practice — which is the thing the suite was
   supposed to check.
2. **Score against current behaviour.** Then the suite locks in today's output
   as correct and can never detect that it was wrong.

So: empty, with the blocker named.

## What lands here when C1 arrives

Follow `evals/document_requirements/` and `evals/head_to_head/`:

- `cases.yaml` — SME-readable, one case per review type
- `evaluator.py` — delegates to the real product code, never a reimplementation
- `run.py` — human-readable report
- a pytest gate under `tests/evals/`

The head-to-head harness already has the scoring machinery
(`evals/head_to_head/metrics.py`); these suites will reuse it rather than
growing a second set of metrics that can disagree with the first.
