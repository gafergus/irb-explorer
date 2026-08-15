"""The consent clause an operator reads before signal export is permitted.

**This is an engineering draft and needs counsel sign-off before any real
export.** SME ask 8.5 (G7 / LL4) asked for this wording — "Draft the consent
wording shown in the administration screen" — and the answer was "1-4. I have
no idea what these questions are asking me." The ask cycle has closed, so the
wording below exists because a pilot cannot ship without one, not because
anyone with authority approved it. :data:`REQUIRES_COUNSEL_SIGNOFF` says so
in code, and the admin screen says so to the operator.

Nothing here weakens the export gate. The clause is what an operator reads;
the refusal-until-consent-is-recorded behaviour is unchanged, and the
content-free guarantee is enforced by schema and structural test rather than
by this text.

**Why the version number matters.** Consent is not consent to "signal data" in
the abstract — it is consent to a specific, inspectable set of fields.
``tests/telemetry/test_export.py`` pins the exact field set against
:data:`CLAUSE_VERSION`, so adding or removing a field fails a test until
someone bumps the version here and re-reads what the clause now describes.
That is how v3 came about: v2 described a typed-versus-dictated measure that
was dropped, so the clause could no longer stand.
"""

from __future__ import annotations

#: Bump whenever the exported field set changes. Pinned by
#: ``tests/telemetry/test_export.py::test_bundle_field_set_is_pinned_to_the_consent_clause``.
#:
#: v1 → v2 (2026-08-04): added the element-feedback aggregates.
#: v2 → v3 (2026-08-15): removed ``input_mode_counts`` (typed vs. dictated).
#:   It was a real quality measure and also, faintly, a measure of how
#:   analysts work; ask 8.5 Q2 put that question to the SME and got no
#:   answer, and an unanswered question about exporting a measure of how
#:   staff work is not consent to export it.
CLAUSE_VERSION = "v3"

#: Engineering drafted this. No lawyer and no SME has read it.
REQUIRES_COUNSEL_SIGNOFF = True

#: What the operator is shown. Written to be read by a person deciding whether
#: to permit an export, not to be defensible in the abstract — so it leads
#: with what never leaves, names every field that does, and says who to ask.
CLAUSE_TEXT = """\
## Sharing aggregate review statistics

If you turn this on, this installation can produce a report describing how
often the system made each kind of suggestion and how your analysts responded
to it. Nothing is sent automatically: someone has to request the export, and
it is refused unless this consent has been recorded.

### What never leaves this installation

Protocols, consent forms, and every other document you upload. Findings,
stipulations, determinations and letters. Anything an analyst wrote or
dictated. Names, of subjects, investigators or staff. Nothing in the report is
derived from the text of any submission.

This is enforced in the software, not promised in this paragraph: the report's
structure permits only counts, closed lists of codes, and identifiers that
refer to the system's own catalogue. There is no field a sentence could fit
in. Automated tests fail the build if one is added.

### What the report contains

For each kind of suggestion the system can make — identified by a catalogue
code such as `review.check.data_monitoring`, never by anything about your
studies:

- how many times it was raised;
- how many times each outcome was proposed (pass, fail, not applicable);
- how many times an analyst accepted, modified, rejected, or asked for
  clarification;
- which reason codes analysts chose, from a fixed list;
- how often analysts gave feedback on it;
- how often they asked the system to reconsider;
- how many rounds of reconsideration that took.

Plus, once per report: an opaque identifier for this installation, the version
of the regulatory corpus and the suggestion catalogue in use, and the month
the report covers.

### What it does not contain

Which studies were reviewed, or how many. Which analysts did the reviewing.
When any individual review happened. How your analysts prefer to work — an
earlier draft of this report counted how often feedback was typed rather than
dictated, and that was removed.

### Changing your mind

Consent applies to the field list above. If that list ever changes, this
clause changes with it and you will be asked again before the next export.
You can withdraw consent at any time; exports stop immediately.

---

**This wording is an engineering draft and has not been reviewed by counsel.**
It describes what the software actually does, and that part is testable — but
whether it is adequate as a consent is a question for your legal office. Do
not rely on it for a live data-sharing arrangement without that review.
"""


def clause() -> dict:
    """The clause, its version, and whether it has been signed off."""
    return {
        "version": CLAUSE_VERSION,
        "text": CLAUSE_TEXT,
        "requires_counsel_signoff": REQUIRES_COUNSEL_SIGNOFF,
        "signoff_note": (
            "Drafted by engineering; not reviewed by counsel or a "
            "subject-matter reviewer. Have your legal office read it before "
            "any live export."
        ),
    }


__all__ = ["CLAUSE_TEXT", "CLAUSE_VERSION", "REQUIRES_COUNSEL_SIGNOFF", "clause"]
