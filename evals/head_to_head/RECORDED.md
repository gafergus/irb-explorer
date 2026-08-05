# Recording log

**No comparison has been recorded yet.** `fixtures/calls/` is empty, the CI
gate skips with that reason, and no report in this repository contains a
measured number.

That is deliberate. Nothing here fabricates what a competitor model said. A
recording of "what ChatGPT answered" that nobody obtained from ChatGPT is not
evidence, and a report built on one would be worse than no report — a
confident number with nothing behind it, in a document intended for people
evaluating whether to trust the product.

## To record

Requires real API keys for the providers you want to include.

```bash
export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...        # only for raw_chatgpt

PYTHONPATH=src .venv/bin/python -m evals.head_to_head.run \
    --mode=record \
    --max-cost-usd=5 \
    --report=evals/head_to_head/report.md
```

Then commit `fixtures/calls/*.json`, the report, and a row in the table below.

Recordings are keyed by `input_hash` — the same hash `llm_calls` stores. **Any
prompt change invalidates them automatically**, which is the point: a stale
recording cannot silently score a prompt that no longer exists. Re-record after
a `PROMPT_VERSION` bump.

## What to write down

Model versions move. A comparison without pinned model ids is not reproducible
and, six months later, not defensible either.

| Date | Recorded by | irb_explorer model | raw_claude model | raw_chatgpt model | Cases | Est. cost | Notes |
|---|---|---|---|---|---|---|---|
| — | — | — | — | — | — | — | Nothing recorded yet |

## Fairness commitments

Kept here because a comparison the author controls has to be checkable.

- **The baseline prompt is not a straw man.** It names 45 CFR 46.111, asks for
  the same output shape, and demands citations and verbatim evidence — the same
  things we ask of ourselves. It cannot hand the model a pinned corpus or
  decompose the task per check, and that difference is the thing being
  measured. Read it in `systems.py:BASELINE_SYSTEM` and object if it is unfair.
- **Citation formats are normalised generously.** A baseline writing `§46.116`
  has cited the right section; marking it hallucinated for lacking an
  underscore would improve our numbers for no reason anyone should accept.
- **JSON parsing is generous.** Markdown fences are stripped before parsing, so
  a baseline is not scored zero for wrapping its answer in a code block.
- **Baselines get an audit trail.** They run through the same `llm.client`
  gateway, so they score 1 on the two auditability properties that come from
  the harness rather than from the system. Denying them those and then counting
  it against them would be dishonest.
- **The report shows losses.** If a baseline beats IRB Explorer on a metric,
  the table says so. Anyone evaluating this professionally will check.
