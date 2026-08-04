---
template_id: nhsr
version: v1-draft
title: "Determination — Not Human Subjects Research (NHSR)"
applies_to_outcome: nhsr
required_tokens:
  - submission_id
  - pi_name
  - study_title
  - determination_date
  - analyst_name
  - rationale
optional_tokens:
  - irb_number
  - pi_email
  - pi_address
  - sponsor_name
sme_review_status: draft_pending_review
---

# IRB Determination — Not Human Subjects Research (NHSR)

**Date:** {{ determination_date }}
**Submission ID:** {{ submission_id }}
**IRB Number:** {{ irb_number }}

**To:** {{ pi_name }}
{%- if pi_address %}
{{ pi_address }}
{%- endif %}

**Re:** {{ study_title }}

Dear {{ pi_name }},

The Institutional Review Board has reviewed the above-referenced
submission. While the activity meets the federal definition of
*research* under 45 CFR 46.102(l), the IRB has determined that it
**does not involve *human subjects*** as defined in 45 CFR 46.102(e).
This determination is commonly abbreviated **NHSR** (*Not Human Subjects
Research*).

## Basis for the Determination

45 CFR 46.102(e) defines a *human subject* as:

> A living individual about whom an investigator (whether professional
> or student) conducting research:
> (i) Obtains information or biospecimens through intervention or
>     interaction with the individual, and uses, studies, or analyzes
>     the information or biospecimens; or
> (ii) Obtains, uses, studies, analyzes, or generates identifiable
>      private information or identifiable biospecimens.

{{ rationale }}

## What This Means

Because the activity does not involve human subjects, it is **not
subject to the requirements of 45 CFR 46** and does not require IRB
review or continuing oversight.

This determination is **specific to the protocol as described in the
current submission.** If any of the following changes occur, the
activity may move into the human-subjects category and require IRB
review **before** the change is implemented:

- Investigator-side access to a coding key or any means of re-identifying
  the data.
- Addition of identifiable biospecimens or records.
- Direct interaction or intervention with living individuals.
- Linkage of currently de-identified data with identifiable sources.

## Important Reminders

- HIPAA, FERPA, institutional data-use agreements, and other regulatory
  regimes may still apply. Consult the appropriate offices.
- Retain a copy of this letter for your records and for any sponsor or
  publisher who requires documentation of IRB status.

If you have questions, please contact the IRB office.

Sincerely,

{{ analyst_name }}
*on behalf of the Institutional Review Board*

---

*This determination letter was prepared by the IRB Explorer pre-review
system and confirmed by the named analyst. Submission `{{ submission_id }}`
was determined Not Human Subjects Research on {{ determination_date }}.*
