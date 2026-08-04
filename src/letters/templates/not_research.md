---
template_id: not_research
version: v1-draft
title: "Determination — Not Human Subjects Research (Not Research)"
applies_to_outcome: not_research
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

# IRB Determination — Not Research

**Date:** {{ determination_date }}
**Submission ID:** {{ submission_id }}
**IRB Number:** {{ irb_number }}

**To:** {{ pi_name }}
{%- if pi_address %}
{{ pi_address }}
{%- endif %}

**Re:** {{ study_title }}

Dear {{ pi_name }},

The Institutional Review Board has reviewed the activity described in
the above-referenced submission. After careful review of the protocol
and supporting materials, the IRB has determined that the proposed
activity **does not meet the federal definition of *research*** under
45 CFR 46.102(l).

## Basis for the Determination

45 CFR 46.102(l) defines *research* as:

> A systematic investigation, including research development, testing,
> and evaluation, designed to develop or contribute to generalizable
> knowledge.

Both prongs — systematic investigation **and** intent to contribute to
generalizable knowledge — must be present for an activity to qualify as
research.

{{ rationale }}

## What This Means

Because this activity does not meet the definition of research, it is
**not subject to the requirements of 45 CFR 46** and does not require
IRB review or approval. You may proceed with the activity as planned.

If the scope of the activity changes — for example, if you decide later
to systematically collect data with the intent to publish or otherwise
contribute to generalizable knowledge — please contact the IRB office
**before** initiating the new activity. A change in intent or
methodology may shift the activity into the research category and
require IRB review.

## Important Reminders

- This determination addresses **only** the IRB / human-subjects
  research question. Other regulatory requirements (HIPAA, FERPA,
  institutional data-use policies, departmental approvals) may still
  apply to your activity. Consult the appropriate offices.
- Retain a copy of this letter for your records.

If you have questions, please contact the IRB office.

Sincerely,

{{ analyst_name }}
*on behalf of the Institutional Review Board*

---

*This determination letter was prepared by the IRB Explorer pre-review
system and confirmed by the named analyst. Submission `{{ submission_id }}`
was determined Not Research on {{ determination_date }}.*
