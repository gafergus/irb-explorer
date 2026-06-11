"""Stage 2 jurisdictional gate runner (R3).

Runs the three SME-defined gates (is_research, human_subjects,
institution_engaged) against a submission's de-identified text and
records advisory LLM results in `jurisdictional_checks`. The analyst's
HITL decision layer is separate (R3 Task 4) — nothing here decides
anything.
"""
