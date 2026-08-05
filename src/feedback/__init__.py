"""Element-level analyst feedback, steer-and-rerun, and voice dictation.

Three things, in dependency order:

1. **Capture** (``service.record_feedback``) — checkbox reason codes plus
   optional free text on any AI-produced element. The prose is product content
   and stays local, exactly like ``findings.modified_text``; what crosses the
   institutional boundary is reason codes, enum values, and integer counts.

2. **Steer-and-rerun** (``service.rerun_with_steer``) — the analyst tells the
   model what it got wrong and the check runs again with that correction
   appended to the user prompt. The original survives in ``element_revisions``;
   the live stage row is updated in place so nothing downstream changes shape.

3. **Dictation** (``transcribe``) — local Whisper via an ML pack. Audio is
   never persisted.

The safety property this package must not break: hard constraint #3 says the
machine must not decide. Steer-rerun opens the *inverse* failure — an analyst
arguing with the model until it agrees, leaving an audit trail that credits the
model with a finding the analyst authored. Three things hold that line, and all
three are load-bearing: a hard round cap, ``element_revisions.revision`` making
the fact queryable, and the requirement that any revision > 0 is labelled as
analyst-steered wherever the finding appears.
"""
